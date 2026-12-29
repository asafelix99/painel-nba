"""Atualiza tudo: coleta -> banco -> métricas -> painel/index.html.   Uso: python atualizar.py"""
import json
import logging
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import coletor
import metricas

RAIZ = Path(__file__).resolve().parent


def main():
    saidas = [logging.FileHandler(RAIZ / "atualizacao.log", encoding="utf-8")]
    if sys.stderr:  # pythonw não tem console
        saidas.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, handlers=saidas,
                        format="%(asctime)s %(levelname)s %(message)s")
    log = logging.getLogger("nba")
    try:
        con = coletor.conectar(RAIZ / "nba.db")
        temporada, rodada, lesoes, falhas = coletor.coletar(con)
        jogadores = metricas.calcular_jogadores(con, temporada)
        fichas = dict(con.execute("SELECT jogador_id, dados FROM fichas"))
        for j in jogadores:
            j["ficha"] = json.loads(fichas.get(j["id"], "{}"))
            j["lesao"] = (lesoes or {}).get(j["id"])
        ultima, total = con.execute(
            "SELECT MAX(data), COUNT(*) FROM jogos WHERE temporada=?", (temporada,)).fetchone()
        dados = {
            "gerado": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "temporada": f"{temporada - 1}-{temporada % 100:02d}",
            "ultima_rodada": ultima, "total_jogos": total, "falhas": falhas,
            "lesoes_ok": lesoes is not None, "rodada": rodada,
            "nomes_times": {i: {"sigla": s, "nome": n}
                            for i, s, n in con.execute("SELECT id, sigla, nome FROM times")},
            "campos": {"jogadores": metricas.CAMPOS_JOGADOR, "times": metricas.CAMPOS_TIME},
            "jogadores": jogadores, "times": metricas.calcular_times(con, temporada)}
        con.close()
        # Dados embutidos: a página é um arquivo único e abre em qualquer lugar.
        # "<" escapado para nenhum texto da fonte conseguir fechar a tag <script>.
        carga = json.dumps(dados, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
        modelo = (RAIZ / "modelo.html").read_text(encoding="utf-8")
        if modelo.count("/*DADOS*/") != 1:
            raise ValueError("modelo.html sem o marcador /*DADOS*/")
        destino = RAIZ / "painel" / "index.html"
        destino.parent.mkdir(exist_ok=True)
        temporario = destino.with_suffix(".tmp")
        temporario.write_text(modelo.replace("/*DADOS*/", f"window.DADOS={carga};"), encoding="utf-8")
        os.replace(temporario, destino)  # troca atômica: o painel nunca lê arquivo parcial
    except Exception:
        log.exception("atualização falhou; o painel mantém os dados anteriores")
        return 1
    log.info("ok: %d jogos, %d jogadores, última rodada %s, %d falhas",
             total, len(jogadores), ultima, falhas)
    return 1 if falhas else 0


if __name__ == "__main__":
    sys.exit(main())
