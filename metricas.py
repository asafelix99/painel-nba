"""Todos os jogos da temporada por jogador e por time, do mais recente ao mais antigo.

O painel calcula média, mínimo e total no período escolhido (temporada, 10 ou 5 jogos).
Cada jogo é uma lista na ordem de CAMPOS_*, para a página ficar leve.
"""
from collections import defaultdict

BASICAS = ("pts", "ast", "reb", "stl", "blk", "tpm", "tpa", "tov", "pf", "min")
CAMPOS_JOGADOR = ("data", "adv", "casa", "copa", "tit", *BASICAS)
CAMPOS_TIME = ("data", "adv", "casa", "copa", *BASICAS, "sofridos")


def _consultar(con, sql, args):
    cur = con.execute(sql, args)
    nomes = [c[0] for c in cur.description]
    return [dict(zip(nomes, r)) for r in cur]


def _linha(r, campos):
    em_casa = r["casa_id"] == r["time_id"]
    r = {**r, "casa": int(em_casa), "adv": r["fora_id"] if em_casa else r["casa_id"]}
    return [r[c] for c in campos]


def calcular_times(con, temporada):
    por_time = defaultdict(list)
    for r in _consultar(con, """
            SELECT tj.*, j.data, j.casa_id, j.fora_id, j.copa, op.pts AS sofridos
            FROM time_jogo tj JOIN jogos j ON j.id = tj.jogo_id
            JOIN time_jogo op ON op.jogo_id = tj.jogo_id AND op.time_id <> tj.time_id
            WHERE j.temporada = ? ORDER BY j.inicio_utc DESC, j.id DESC""", (temporada,)):
        por_time[r["time_id"]].append(_linha(r, CAMPOS_TIME))
    return [{"id": t, "jogos": js} for t, js in por_time.items()]


def calcular_jogadores(con, temporada):
    """Conta só jogos em que o atleta atuou, inclusive por um time anterior."""
    datas_time = defaultdict(list)
    for t, d in con.execute("""SELECT tj.time_id, j.inicio_utc FROM time_jogo tj
                               JOIN jogos j ON j.id = tj.jogo_id WHERE j.temporada = ?""",
                            (temporada,)):
        datas_time[t].append(d)
    por_jogador = defaultdict(list)
    for r in _consultar(con, """
            SELECT jj.*, jj.titular AS tit, j.data, j.inicio_utc, j.casa_id, j.fora_id, j.copa
            FROM jogador_jogo jj JOIN jogos j ON j.id = jj.jogo_id
            WHERE j.temporada = ? ORDER BY j.inicio_utc DESC, j.id DESC""", (temporada,)):
        por_jogador[r["jogador_id"]].append(r)

    saida = []
    for jid, rs in por_jogador.items():
        ultimo = rs[0]
        saida.append({
            "id": jid, "nome": ultimo["nome"], "pos": ultimo["posicao"], "time": ultimo["time_id"],
            # jogos do time atual depois da última vez que o atleta entrou em quadra
            "ausencias": sum(d > ultimo["inicio_utc"] for d in datas_time[ultimo["time_id"]]),
            "jogos": [_linha(r, CAMPOS_JOGADOR) for r in rs]})
    return saida
