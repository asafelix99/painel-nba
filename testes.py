"""Testes sem rede.   Uso: python testes.py"""
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import coletor
import metricas

NOMES = ["MIN", "PTS", "FG", "3PT", "FT", "REB", "AST", "TO", "STL", "BLK", "OREB", "DREB", "PF", "+/-"]


def banco(pontos, time_do_jogador=lambda i: 1):
    """Um jogo por dia entre os times 1 e 2; pontos[i] é None quando o atleta não atuou."""
    con = coletor.conectar(":memory:")
    base = datetime(2026, 11, 1, 0, tzinfo=timezone.utc)
    zero = dict.fromkeys(("ast", "reb", "stl", "blk", "tpm", "tpa", "tov", "pf"), 0)
    for i, p in enumerate(pontos):
        ini = base + timedelta(days=i)
        jogo = {"id": i, "temporada": 2027, "inicio": ini, "data": ini.date(), "casa": 1, "fora": 2,
                "pts_casa": 100 + i, "pts_fora": 90, "periodos": 4}
        js = [] if p is None else [{"jogador_id": 7, "nome": "A", "posicao": "G", "titular": 1,
                                    "time_id": time_do_jogador(i), "min": 30, "pts": p, **zero, "reb": 2}]
        coletor.gravar(con, jogo, js, {1: zero, 2: zero})
    return con


def ler(jogos, campos, chave):
    return [j[campos.index(chave)] for j in jogos]


class Metricas(unittest.TestCase):
    def test_temporada_inteira_do_mais_recente_ao_mais_antigo(self):
        j, = metricas.calcular_jogadores(banco(list(range(12))), 2027)
        self.assertEqual(ler(j["jogos"], metricas.CAMPOS_JOGADOR, "pts"), list(range(11, -1, -1)))
        self.assertEqual(ler(j["jogos"], metricas.CAMPOS_JOGADOR, "adv")[0], 2)

    def test_ausencia_nao_conta_como_zero(self):
        j, = metricas.calcular_jogadores(banco([10, None, 20, None, None]), 2027)
        self.assertEqual(ler(j["jogos"], metricas.CAMPOS_JOGADOR, "pts"), [20, 10])
        self.assertEqual(j["ausencias"], 2)

    def test_troca_de_time_mantem_historico(self):
        j, = metricas.calcular_jogadores(banco([10, 20], lambda i: i + 1), 2027)
        self.assertEqual((j["time"], len(j["jogos"])), (2, 2))

    def test_time(self):
        t = {t["id"]: t["jogos"] for t in metricas.calcular_times(banco([1] * 12), 2027)}
        self.assertEqual(len(t[1]), 12)
        self.assertEqual((ler(t[1], metricas.CAMPOS_TIME, "pts")[0],
                          ler(t[1], metricas.CAMPOS_TIME, "sofridos")[0]), (111, 90))
        self.assertEqual(ler(t[2], metricas.CAMPOS_TIME, "casa")[0], 0)

    def test_banco_antigo_ganha_coluna_copa(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "x.db"
            con = coletor.conectar(p)
            con.execute("ALTER TABLE jogos DROP COLUMN copa")
            con.close()
            con = coletor.conectar(p)
            self.assertEqual(con.execute("SELECT COUNT(copa) FROM jogos").fetchone()[0], 0)
            con.close()


class Coleta(unittest.TestCase):
    def test_box_ignora_quem_nao_jogou(self):
        def a(i, stats, dnp=False):
            return {"athlete": {"id": str(i), "displayName": "X"}, "didNotPlay": dnp, "stats": stats}
        resumo = {"boxscore": {"teams": [], "players": [{"team": {"id": "1"}, "statistics": [{
            "names": NOMES, "athletes": [
                a(1, "30 20 8-15 2-5 2-2 7 6 1 2 1 1 6 3 +5".split()),
                a(2, "0 0 0-0 0-0 0-0 0 0 0 0 0 0 0 0 -2".split()),   # não entrou
                a(3, "0 0 0-1 0-0 0-0 0 0 0 0 0 0 0 0 0".split()),    # entrou por segundos
                a(4, [], True)]}]}]}}
        js, _ = coletor.extrair_box(resumo)
        self.assertEqual([j["jogador_id"] for j in js], [1, 3])
        self.assertEqual([js[0][s] for s in coletor.STATS], [30, 20, 6, 7, 2, 1, 2, 5, 1, 3])

    def test_box_incompleto_recusado(self):
        with self.assertRaises(ValueError):
            coletor.validar({"casa": 1, "fora": 2, "pts_casa": 100, "pts_fora": 90}, [], {})

    def test_datas(self):
        self.assertEqual(str(coletor.data_rodada(coletor.ler_utc("2026-12-29T03:30Z"))), "2026-12-28")
        self.assertEqual(list(coletor.meses(datetime(2026, 11, 1), datetime(2027, 1, 2))),
                         ["202611", "202612", "202701"])


if __name__ == "__main__":
    unittest.main()
