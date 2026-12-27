"""Consulta de execuções e seus resultados por fonte."""
import sqlite3

from ..errors import Conflict, NotFound


def _with_sources(conn: sqlite3.Connection, run: sqlite3.Row) -> dict:
    fontes = conn.execute(
        "SELECT fonte, status, motivo, detalhe, lidas, aprovadas, novas, scanner_versao FROM run_sources WHERE run_id=? ORDER BY rowid",
        (run["id"],),
    ).fetchall()
    return {**dict(run), "fontes": [dict(f) for f in fontes]}


def get_run(conn: sqlite3.Connection, run_id: int) -> dict:
    run = conn.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
    if run is None:
        raise NotFound(f"Execução inexistente: id={run_id}")
    return _with_sources(conn, run)


def active_run(conn: sqlite3.Connection, ocupada: int | None) -> dict | None:
    """Execução da busca ativa. `ocupada` (registro em memória) vale como 'executando' entre um conjunto e outro."""
    where, value = ("id=?", ocupada) if ocupada is not None else ("status=?", "executando")
    run = conn.execute(f"SELECT * FROM runs WHERE {where}", (value,)).fetchone()
    return None if run is None else {**_with_sources(conn, run), "status": "executando"}


def ensure_idle(conn: sqlite3.Connection) -> None:
    if conn.execute("SELECT 1 FROM runs WHERE status='executando'").fetchone():
        raise Conflict("Há uma execução em andamento")


def clear_history(conn: sqlite3.Connection) -> int:
    """Apaga todas as execuções e seus resultados por fonte; as vagas ficam, sem execução de origem (`run_id` nulo)."""
    ensure_idle(conn)
    conn.execute("DELETE FROM run_sources")
    removidas = conn.execute("DELETE FROM runs").rowcount
    conn.commit()
    return removidas


def delete_run(conn: sqlite3.Connection, run_id: int) -> int:
    """Apaga uma execução e seus resultados por fonte; 404 se não existe, 409 se está em andamento."""
    if get_run(conn, run_id)["status"] == "executando":
        raise Conflict("A execução está em andamento")
    conn.execute("DELETE FROM run_sources WHERE run_id=?", (run_id,))
    removidas = conn.execute("DELETE FROM runs WHERE id=?", (run_id,)).rowcount
    conn.commit()
    return removidas


def list_runs(conn: sqlite3.Connection, limit: int) -> list[dict]:
    rows = conn.execute("SELECT * FROM runs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [_with_sources(conn, row) for row in rows]
