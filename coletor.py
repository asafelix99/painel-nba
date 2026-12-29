"""Coleta incremental: API pública da ESPN -> SQLite.

Só jogos encerrados entram no banco. Cada jogo é gravado em uma transação,
então uma falha no meio nunca deixa um box score pela metade.
"""
import json
import logging
import re
import sqlite3
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone

BASE = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/"
# 2 = temporada regular, 3 = playoffs, 5 = play-in. Pré-temporada (1) fica fora.
TIPOS_VALIDOS = {2, 3, 5}
# Jogos recentes são baixados de novo para pegar correções oficiais de estatística.
DIAS_REVISAO = 2
DIAS_FICHAS = 3  # altura, número etc. mudam pouco
# tpm/tpa = bolas de 3 convertidas/tentadas; tov = turnovers
STATS = ("min", "pts", "ast", "reb", "stl", "blk", "tpm", "tpa", "tov", "pf")
VERSAO_BANCO = 2

log = logging.getLogger("nba")

ESQUEMA = """
CREATE TABLE IF NOT EXISTS times (
  id INTEGER PRIMARY KEY, sigla TEXT NOT NULL, nome TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS jogos (
  id INTEGER PRIMARY KEY, temporada INTEGER NOT NULL, inicio_utc TEXT NOT NULL,
  data TEXT NOT NULL, casa_id INTEGER NOT NULL, fora_id INTEGER NOT NULL,
  pts_casa INTEGER NOT NULL, pts_fora INTEGER NOT NULL, periodos INTEGER NOT NULL,
  copa INTEGER NOT NULL DEFAULT 0);  -- 1 = final da NBA Cup, fora da estatística oficial
CREATE TABLE IF NOT EXISTS jogador_jogo (
  jogo_id INTEGER NOT NULL REFERENCES jogos(id), jogador_id INTEGER NOT NULL,
  nome TEXT NOT NULL, posicao TEXT, time_id INTEGER NOT NULL, titular INTEGER NOT NULL,
  min INTEGER, pts INTEGER, ast INTEGER, reb INTEGER, stl INTEGER, blk INTEGER,
  tpm INTEGER, tpa INTEGER, tov INTEGER, pf INTEGER,
  PRIMARY KEY (jogo_id, jogador_id));
CREATE TABLE IF NOT EXISTS time_jogo (
  jogo_id INTEGER NOT NULL REFERENCES jogos(id), time_id INTEGER NOT NULL,
  min INTEGER, pts INTEGER, ast INTEGER, reb INTEGER, stl INTEGER, blk INTEGER,
  tpm INTEGER, tpa INTEGER, tov INTEGER, pf INTEGER,
  PRIMARY KEY (jogo_id, time_id));
CREATE TABLE IF NOT EXISTS fichas (
  jogador_id INTEGER PRIMARY KEY, dados TEXT NOT NULL, atualizado TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ix_jogador ON jogador_jogo(jogador_id);
"""


def conectar(caminho):
    con = sqlite3.connect(caminho)
    if con.execute("PRAGMA user_version").fetchone()[0] != VERSAO_BANCO:
        # Colunas mudaram: recria as tabelas, e a coleta baixa a temporada de novo.
        con.executescript("DROP TABLE IF EXISTS jogador_jogo; DROP TABLE IF EXISTS time_jogo;"
                          f"DROP TABLE IF EXISTS jogos; PRAGMA user_version = {VERSAO_BANCO};")
    con.executescript(ESQUEMA)
    if "copa" not in [c[1] for c in con.execute("PRAGMA table_info(jogos)")]:
        con.execute("ALTER TABLE jogos ADD COLUMN copa INTEGER NOT NULL DEFAULT 0")
    return con


def baixar(caminho, tentativas=4):
    for i in range(tentativas):
        try:
            with urllib.request.urlopen(BASE + caminho, timeout=30) as r:
                return json.load(r)
        except (OSError, ValueError) as e:
            definitivo = isinstance(e, urllib.error.HTTPError) and e.code in (400, 404)
            if definitivo or i == tentativas - 1:
                raise
            time.sleep(3 * 2 ** i)  # 3, 6 e 12 s: a ESPN responde 403 quando há pedidos demais


def ler_utc(texto):
    return datetime.fromisoformat(texto.replace("Z", "+00:00"))


def data_rodada(inicio):
    """Dia da rodada nos EUA. Jogos de madrugada em UTC pertencem ao dia anterior."""
    return (inicio - timedelta(hours=8)).date()


def meses(inicio, fim):
    ano, mes = inicio.year, inicio.month
    while (ano, mes) <= (fim.year, fim.month):
        yield f"{ano}{mes:02d}"
        ano, mes = (ano + 1, 1) if mes == 12 else (ano, mes + 1)


def resumir_evento(e):
    comp = e["competitions"][0]
    lados = {c["homeAway"]: c for c in comp["competitors"]}
    inicio = ler_utc(e["date"])
    status = e["status"]
    return {
        "id": int(e["id"]),
        "temporada": e["season"]["year"],
        "tipo": e["season"]["type"],
        "inicio": inicio,
        "data": data_rodada(inicio),
        "encerrado": bool(status["type"]["completed"])
        and status["type"]["name"].startswith("STATUS_FINAL"),
        "estado": status["type"]["state"],
        "status": status["type"]["name"],
        "periodos": status.get("period") or 4,
        "casa": int(lados["home"]["team"]["id"]),
        "fora": int(lados["away"]["team"]["id"]),
        "pts_casa": int(lados["home"].get("score") or 0),
        "pts_fora": int(lados["away"].get("score") or 0),
        "copa": int((comp.get("type") or {}).get("abbreviation") == "CC"),
        "odds": (comp.get("odds") or [None])[0],
    }


def extrair_box(resumo):
    """Converte o box score em (linhas de jogadores, linhas de times)."""
    box = resumo["boxscore"]
    times, jogadores = {}, []
    nomes = {"assists": "ast", "totalRebounds": "reb", "steals": "stl",
             "blocks": "blk", "fouls": "pf", "totalTurnovers": "tov"}
    tres = "threePointFieldGoalsMade-threePointFieldGoalsAttempted"
    for t in box["teams"]:
        times[int(t["team"]["id"])] = {
            nomes[s["name"]]: int(s["displayValue"])
            for s in t["statistics"] if s["name"] in nomes}
        for s in t["statistics"]:
            if s["name"] == tres:
                times[int(t["team"]["id"])].update(
                    zip(("tpm", "tpa"), map(int, s["displayValue"].split("-"))))
    for grupo in box["players"]:
        time_id = int(grupo["team"]["id"])
        for tabela in grupo["statistics"]:
            colunas = [n.lower() for n in tabela["names"]]
            for a in tabela["athletes"]:
                if a.get("didNotPlay") or not a.get("stats"):
                    continue
                v = dict(zip(colunas, a["stats"]))
                if not v["min"].isdigit():  # "--" = não entrou em quadra
                    continue
                # A ESPN lista como "atuou" alguns reservas que não jogaram: 0 min e tudo
                # zerado. O histórico oficial do atleta ignora esses jogos; aqui também.
                if not any(re.search("[1-9]", x) for c, x in v.items() if c != "+/-"):
                    continue
                v["tpm"], v["tpa"] = v["3pt"].split("-")
                v["tov"] = v["to"]
                at = a["athlete"]
                jogadores.append({
                    "jogador_id": int(at["id"]), "nome": at["displayName"],
                    "posicao": (at.get("position") or {}).get("abbreviation"),
                    "time_id": time_id, "titular": int(bool(a.get("starter"))),
                    **{s: int(v[s]) for s in STATS}})
    return jogadores, times


def validar(jogo, jogadores, times):
    """Recusa box scores incompletos em vez de gravar números errados."""
    for time_id, pts in ((jogo["casa"], jogo["pts_casa"]), (jogo["fora"], jogo["pts_fora"])):
        faltando = set(STATS) - {"min", "pts"} - set(times.get(time_id, {}))
        if faltando:
            raise ValueError(f"time {time_id} sem {sorted(faltando)}")
        soma = sum(j["pts"] for j in jogadores if j["time_id"] == time_id)
        if soma != pts:
            raise ValueError(f"time {time_id}: jogadores somam {soma} pts, placar {pts}")


def gravar(con, jogo, jogadores, times):
    minutos = 240 + 25 * max(0, jogo["periodos"] - 4)
    valores = ",".join(f":{s}" for s in STATS)  # mesma ordem das colunas no ESQUEMA
    with con:
        for tabela in ("jogador_jogo", "time_jogo"):
            con.execute(f"DELETE FROM {tabela} WHERE jogo_id=?", (jogo["id"],))
        con.execute("INSERT OR REPLACE INTO jogos VALUES (?,?,?,?,?,?,?,?,?,?)", (
            jogo["id"], jogo["temporada"], jogo["inicio"].isoformat(), jogo["data"].isoformat(),
            jogo["casa"], jogo["fora"], jogo["pts_casa"], jogo["pts_fora"], jogo["periodos"], jogo.get("copa", 0)))
        con.executemany(
            "INSERT INTO jogador_jogo VALUES (:jogo_id,:jogador_id,:nome,:posicao,:time_id,"
            f":titular,{valores})",
            [{"jogo_id": jogo["id"], **j} for j in jogadores])
        con.executemany(
            f"INSERT INTO time_jogo VALUES (:jogo_id,:time_id,{valores})",
            [{"jogo_id": jogo["id"], "time_id": t, "min": minutos, "pts": p, **times[t]}
             for t, p in ((jogo["casa"], jogo["pts_casa"]), (jogo["fora"], jogo["pts_fora"]))])


def coletar(con, agora=None):
    """Atualiza o banco. Devolve (temporada, próxima rodada, lesões, nº de falhas)."""
    agora = agora or datetime.now(timezone.utc)
    lista = baixar("teams?limit=50")["sports"][0]["leagues"][0]["teams"]
    with con:
        con.executemany("INSERT OR REPLACE INTO times VALUES (?,?,?)", [
            (int(t["team"]["id"]), t["team"]["abbreviation"], t["team"]["displayName"])
            for t in lista])
    ids_times = {int(t["team"]["id"]) for t in lista}

    temporada = baixar("scoreboard")["leagues"][0]["season"]
    ano = temporada["year"]
    eventos = {}
    for mes in meses(ler_utc(temporada["startDate"]), agora + timedelta(days=7)):
        for e in baixar(f"scoreboard?dates={mes}&limit=500")["events"]:
            if e["season"]["type"] not in TIPOS_VALIDOS or e["season"]["year"] != ano:
                continue
            j = resumir_evento(e)
            if {j["casa"], j["fora"]} <= ids_times:  # exclui All-Star
                eventos[j["id"]] = j

    coletar_fichas(con, sorted(ids_times), agora)

    with con:  # bancos criados antes da coluna "copa" também recebem a marca
        con.executemany("UPDATE jogos SET copa=1 WHERE id=?",
                        [(j["id"],) for j in eventos.values() if j["copa"]])

    existentes = {r[0] for r in con.execute("SELECT id FROM jogos")}
    corte = data_rodada(agora) - timedelta(days=DIAS_REVISAO)
    pendentes = [j for j in eventos.values()
                 if j["encerrado"] and (j["id"] not in existentes or j["data"] >= corte)]
    log.info("%d jogos encerrados na temporada; %d para baixar",
             sum(j["encerrado"] for j in eventos.values()), len(pendentes))

    falhas = 0
    with ThreadPoolExecutor(3) as pool:
        futuros = {pool.submit(baixar, f"summary?event={j['id']}"): j for j in pendentes}
        for n, f in enumerate(as_completed(futuros), 1):
            jogo = futuros[f]
            try:
                jogadores, times = extrair_box(f.result())
                validar(jogo, jogadores, times)
                gravar(con, jogo, jogadores, times)
            except Exception as e:  # um jogo ruim não derruba os outros; tenta de novo amanhã
                falhas += 1
                log.warning("jogo %s (%s) não gravado: %s", jogo["id"], jogo["data"], e)
            if n % 100 == 0:
                log.info("%d/%d", n, len(pendentes))

    return ano, proxima_rodada(eventos.values(), agora), coletar_lesoes(), falhas


def proxima_rodada(eventos, agora):
    """Jogos do próximo dia com partidas por encerrar, com as linhas disponíveis."""
    abertos = [j for j in eventos
               if j["estado"] in ("pre", "in") and j["status"] != "STATUS_POSTPONED"
               and j["data"] >= data_rodada(agora)]
    if not abertos:
        return []
    dia = min(j["data"] for j in abertos)
    try:  # o placar do dia traz odds mais completas que o do mês
        odds = {int(e["id"]): (e["competitions"][0].get("odds") or [None])[0]
                for e in baixar(f"scoreboard?dates={dia:%Y%m%d}")["events"]}
    except Exception as e:
        log.warning("odds indisponíveis: %s", e)
        odds = {}
    saida = []
    for j in sorted((j for j in abertos if j["data"] == dia), key=lambda j: j["inicio"]):
        o = odds.get(j["id"]) or j["odds"] or {}
        saida.append({"data": dia.isoformat(), "inicio": j["inicio"].isoformat(),
                      "casa": j["casa"], "fora": j["fora"],
                      "spread_casa": o.get("spread"), "total": o.get("overUnder"),
                      "fonte": (o.get("provider") or {}).get("name")})
    return saida


def coletar_fichas(con, ids_times, agora):
    """Dados cadastrais dos atletas. Se falhar, ficam os já guardados."""
    ultima = con.execute("SELECT MAX(atualizado) FROM fichas").fetchone()[0]
    if ultima and agora - datetime.fromisoformat(ultima) < timedelta(days=DIAS_FICHAS):
        return
    linhas = []
    try:
        with ThreadPoolExecutor(2) as pool:
            for elenco in pool.map(lambda t: baixar(f"teams/{t}/roster"), ids_times):
                for a in elenco["athletes"]:
                    ficha = {
                        "num": a.get("jersey"),
                        "cm": round(a["height"] * 2.54) if a.get("height") else None,
                        "kg": round(a["weight"] * 0.45359237) if a.get("weight") else None,
                        "nasc": (a.get("dateOfBirth") or "")[:10] or None,
                        "facul": (a.get("college") or {}).get("name"),
                        "pais": (a.get("birthPlace") or {}).get("country"),
                        "estreia": a.get("debutYear")}
                    linhas.append((int(a["id"]), json.dumps(ficha, ensure_ascii=False),
                                   agora.isoformat()))
    except Exception as e:
        log.warning("fichas não atualizadas: %s", e)
        return
    with con:
        con.executemany("INSERT OR REPLACE INTO fichas VALUES (?,?,?)", linhas)
    log.info("%d fichas de atletas atualizadas", len(linhas))


def coletar_lesoes():
    try:
        dados = baixar("injuries")["injuries"]
    except Exception as e:
        log.warning("lesões indisponíveis: %s", e)
        return None
    saida = {}
    for t in dados:
        for i in t["injuries"]:
            for link in i["athlete"].get("links", []):
                m = re.search(r"/id/(\d+)", link.get("href", ""))
                if m:
                    saida[int(m[1])] = {"status": i.get("status"), "nota": i.get("shortComment")}
                    break
    return saida
