"""Janela móvel dos últimos N jogos: média, mínimo, total e valores individuais."""
from collections import defaultdict
from statistics import fmean

JANELA = 10
BASICAS = ("pts", "ast", "reb", "stl", "blk", "tpm", "tpa", "tov", "pf", "min")
COMBOS = {"pra": ("pts", "reb", "ast"), "pr": ("pts", "reb"),
          "pa": ("pts", "ast"), "ra": ("reb", "ast")}


def resumir(jogos):
    """jogos: do mais recente para o mais antigo, já cortados na janela."""
    chaves = [k for k, v in jogos[0].items() if k not in ("data", "adv", "casa", "tit")]
    return {k: {"media": round(fmean(j[k] for j in jogos), 2),
                "minimo": min(j[k] for j in jogos), "total": sum(j[k] for j in jogos)} for k in chaves}


def _consultar(con, sql, args):
    cur = con.execute(sql, args)
    nomes = [c[0] for c in cur.description]
    return [dict(zip(nomes, r)) for r in cur]


def calcular_times(con, temporada):
    linhas = _consultar(con, """
        SELECT tj.*, j.data, j.casa_id, j.fora_id, op.pts AS sofridos
        FROM time_jogo tj JOIN jogos j ON j.id = tj.jogo_id
        JOIN time_jogo op ON op.jogo_id = tj.jogo_id AND op.time_id <> tj.time_id
        WHERE j.temporada = ? ORDER BY j.inicio_utc DESC, j.id DESC""", (temporada,))
    por_time = defaultdict(list)
    for r in linhas:
        em_casa = r["casa_id"] == r["time_id"]
        por_time[r["time_id"]].append({
            "data": r["data"], "adv": r["fora_id"] if em_casa else r["casa_id"],
            "casa": int(em_casa), **{s: r[s] for s in BASICAS},
            "sofridos": r["sofridos"], "total": r["pts"] + r["sofridos"],
            "saldo": r["pts"] - r["sofridos"]})
    return [{"id": t, "jogos": js[:JANELA], "resumo": resumir(js[:JANELA])}
            for t, js in por_time.items()]


def calcular_jogadores(con, temporada):
    """Conta só jogos em que o atleta atuou, inclusive por um time anterior."""
    datas_time = defaultdict(list)
    for t, d in con.execute("""SELECT tj.time_id, j.inicio_utc FROM time_jogo tj
                               JOIN jogos j ON j.id = tj.jogo_id WHERE j.temporada = ?""",
                            (temporada,)):
        datas_time[t].append(d)
    linhas = _consultar(con, """
        SELECT jj.*, j.data, j.inicio_utc, j.casa_id, j.fora_id
        FROM jogador_jogo jj JOIN jogos j ON j.id = jj.jogo_id
        WHERE j.temporada = ? ORDER BY j.inicio_utc DESC, j.id DESC""", (temporada,))
    por_jogador = defaultdict(list)
    for r in linhas:
        por_jogador[r["jogador_id"]].append(r)

    saida = []
    for jid, rs in por_jogador.items():
        ultimo = rs[0]
        jogos = []
        for r in rs[:JANELA]:
            em_casa = r["casa_id"] == r["time_id"]
            jogos.append({
                "data": r["data"], "adv": r["fora_id"] if em_casa else r["casa_id"],
                "casa": int(em_casa), "tit": r["titular"], **{s: r[s] for s in BASICAS},
                **{c: sum(r[p] for p in partes) for c, partes in COMBOS.items()}})
        saida.append({
            "id": jid, "nome": ultimo["nome"], "pos": ultimo["posicao"], "time": ultimo["time_id"],
            # jogos do time atual depois da última vez que o atleta entrou em quadra
            "ausencias": sum(d > ultimo["inicio_utc"] for d in datas_time[ultimo["time_id"]]),
            "jogos": jogos, "resumo": resumir(jogos)})
    return saida
