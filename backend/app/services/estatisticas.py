"""Contadores de uma execução, ou somados de todas, por fonte."""
import sqlite3

from . import runs

CAMPOS = (
    "lidas", "abertas", "aprovadas", "novas", "ja_conhecidas",
    "excluidas_palavra", "excluidas_local", "excluidas_modalidade", "abaixo_pontos",
)


def resumo(conn: sqlite3.Connection, run_id: int | None, conjunto_id: int | None) -> dict:
    """`run_id` escolhe uma execução (404 se não existe); sem ele, todas (de um conjunto, se `conjunto_id`).

    Contador nulo = nenhuma execução considerada registrou o dado (anteriores ao cemitério)."""
    if run_id is not None:
        runs.get_run(conn, run_id)
        where, params = "WHERE r.id=?", [run_id]
    elif conjunto_id is not None:
        where, params = "WHERE r.conjunto_id=?", [conjunto_id]
    else:
        where, params = "", []
    origem = f"FROM run_sources s JOIN runs r ON r.id = s.run_id {where}"
    somas = ", ".join(f"SUM(s.{campo}) AS {campo}" for campo in CAMPOS)
    fontes = conn.execute(f"SELECT s.fonte, {somas} {origem} GROUP BY s.fonte ORDER BY s.fonte", params).fetchall()
    total = conn.execute(f"SELECT {somas} {origem}", params).fetchone()
    execucoes, sem_dados = conn.execute(
        f"SELECT COUNT(DISTINCT r.id), COUNT(DISTINCT CASE WHEN s.excluidas_palavra IS NULL THEN r.id END) {origem}", params
    ).fetchone()
    duplicadas = conn.execute(f"SELECT SUM(r.duplicadas) FROM runs r {where}", params).fetchone()[0]
    return {
        "fontes": [dict(f) for f in fontes], "total": dict(total), "duplicadas": duplicadas,
        "execucoes": execucoes, "execucoes_sem_dados": sem_dados,
    }
