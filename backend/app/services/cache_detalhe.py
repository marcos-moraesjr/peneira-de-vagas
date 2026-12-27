"""Descrições já lidas no detalhe: a vaga conhecida pelo cache é reavaliada sem reabrir a página."""
import sqlite3
from dataclasses import replace
from datetime import datetime, timedelta

from ..sources.types import Job


def guardar(conn: sqlite3.Connection, job: Job, agora: str) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO lidas_detalhe (fonte, id_da_vaga, trecho, publicada_em, lida_em) VALUES (?,?,?,?,?)",
        (job.fonte, job.id, job.trecho, job.publicada_em, agora),
    )


def expurgar(conn: sqlite3.Connection, dias: int, agora: str) -> None:
    """Apaga as leituras com mais de `dias` dias (as datas são ISO em UTC, comparáveis como texto)."""
    limite = (datetime.fromisoformat(agora) - timedelta(days=dias)).isoformat()
    conn.execute("DELETE FROM lidas_detalhe WHERE lida_em < ?", (limite,))
    conn.commit()


def completar(conn: sqlite3.Connection, job: Job) -> Job | None:
    """A vaga do card com a descrição e a data já lidas; None quando a página nunca foi lida."""
    lida = conn.execute(
        "SELECT trecho, publicada_em FROM lidas_detalhe WHERE fonte=? AND id_da_vaga=?", (job.fonte, job.id)
    ).fetchone()
    if not lida:
        return None
    return replace(job, trecho=lida["trecho"], publicada_em=lida["publicada_em"] or job.publicada_em)
