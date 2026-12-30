"""Cemitério: vagas barradas só por palavra de exclusão, guardadas para o usuário poder resgatá-las."""
import sqlite3

from ..errors import DomainError, NotFound
from ..sources.types import Job
from . import runs
from .filters import Filter
from .jobs import DIRECTIONS, filtros_de_vaga

_COLUNAS = (
    "conjunto_id", "fonte", "id_da_vaga", "titulo", "empresa", "link", "trecho", "localidade", "modalidade",
    "publicada_em", "palavra_chave", "termos_exclusao", "pontos", "parcial", "run_id", "descartada_em",
)


def registrar(
    conn: sqlite3.Connection, jobs: list[Job], flt: Filter, *, conjunto_id: int, run_id: int, agora: str, parcial: bool
) -> None:
    """Grava (ou atualiza) cada vaga barrada; `parcial` = pontuada só com o card, sem abrir o detalhe."""
    atualizar = ", ".join(f"{coluna}=excluded.{coluna}" for coluna in _COLUNAS[3:])
    conn.executemany(
        f"INSERT INTO descartadas ({', '.join(_COLUNAS)}) VALUES ({', '.join('?' * len(_COLUNAS))}) "
        f"ON CONFLICT (conjunto_id, fonte, id_da_vaga) DO UPDATE SET {atualizar}",
        [
            (
                conjunto_id, job.fonte, job.id, job.titulo, job.empresa, job.link, job.trecho, job.localidade,
                job.modalidade, job.publicada_em, job.palavra_chave,
                ", ".join(_motivos(flt, job)),
                flt.score(job.titulo, job.trecho), int(parcial), run_id, agora,
            )
            for job in jobs
        ],
    )
    conn.commit()


def _motivos(flt: Filter, job: Job) -> list[str]:
    empresas = [f"empresa: {nome}" for nome in flt.blocked_companies(job.empresa)]
    return flt.matched_exclusions(job.titulo, job.trecho) + empresas


_ORDENAVEIS = {
    "titulo": "norm(d.titulo)", "empresa": "norm(d.empresa)", "conjunto": "norm(c.nome)",
    "termos_exclusao": "d.termos_exclusao", "descartada_em": "d.descartada_em", "fonte": "d.fonte", "pontos": "d.pontos",
}


def _ordem(ordenar: str | None, direcao: str | None) -> str:
    if direcao is not None and direcao not in DIRECTIONS:
        raise DomainError(f"direcao={direcao!r}: esperado um de {list(DIRECTIONS)}")
    if ordenar is None:
        return "d.pontos DESC, d.id DESC"
    if ordenar not in _ORDENAVEIS:
        raise DomainError(f"ordenar={ordenar!r}: esperado um de {list(_ORDENAVEIS)}")
    return f"{_ORDENAVEIS[ordenar]} {(direcao or 'asc').upper()}, d.id DESC"


def listar(
    conn: sqlite3.Connection, conjunto_id: int | None, termo: str | None, limit: int, offset: int, *,
    ordenar: str | None = None, direcao: str | None = None, fonte: str | None = None, q: str | None = None,
    corte: str | None = None, local: str | None = None, min_pontos: int | None = None,
) -> dict:
    """Vagas do cemitério (de um conjunto ou de todos) e os termos que barraram alguma; padrão: maior pontuação."""
    clauses, params = ([], []) if conjunto_id is None else (["d.conjunto_id=?"], [conjunto_id])
    onde_conjunto = f" WHERE {clauses[0]}" if clauses else ""
    gravados = conn.execute(f"SELECT d.termos_exclusao FROM descartadas d{onde_conjunto}", params).fetchall()
    termos = sorted({t for row in gravados for t in row[0].split(", ") if t})
    if termo:
        clauses.append("(', ' || d.termos_exclusao || ', ') LIKE ?")
        params.append(f"%, {termo}, %")
    filtros, valores = filtros_de_vaga(fonte, q, corte, local, min_pontos)
    clauses += filtros
    params += valores
    where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
    total = conn.execute(f"SELECT COUNT(*) FROM descartadas d{where}", params).fetchone()[0]
    rows = conn.execute(
        f"SELECT d.*, c.nome AS conjunto FROM descartadas d JOIN conjuntos c ON c.id = d.conjunto_id{where} "
        f"ORDER BY {_ordem(ordenar, direcao)} LIMIT ? OFFSET ?",
        [*params, limit, offset],
    ).fetchall()
    return {"items": [{**dict(row), "parcial": bool(row["parcial"])} for row in rows], "total": total, "termos": termos}


def resgatar(conn: sqlite3.Connection, descartada_id: int) -> int:
    """Move a vaga do cemitério para a lista, como nova; devolve o id da vaga. `resgatada` preserva os pontos no recálculo."""
    runs.ensure_idle(conn)
    row = conn.execute("SELECT * FROM descartadas WHERE id=?", (descartada_id,)).fetchone()
    if row is None:
        raise NotFound(f"Vaga inexistente no cemitério: id={descartada_id}")
    conn.execute(
        "INSERT OR IGNORE INTO jobs (conjunto_id, fonte, id_da_vaga, titulo, empresa, link, trecho, localidade, modalidade, "
        "publicada_em, palavra_chave, pontos, run_id, encontrada_em, resgatada) "
        "SELECT conjunto_id, fonte, id_da_vaga, titulo, empresa, link, trecho, localidade, modalidade, "
        "publicada_em, palavra_chave, pontos, run_id, descartada_em, 1 FROM descartadas WHERE id=?",
        (descartada_id,),
    )
    conn.execute("DELETE FROM descartadas WHERE id=?", (descartada_id,))
    conn.commit()
    return conn.execute(
        "SELECT id FROM jobs WHERE conjunto_id=? AND fonte=? AND id_da_vaga=?", (row["conjunto_id"], row["fonte"], row["id_da_vaga"])
    ).fetchone()[0]


def recalcular(conn: sqlite3.Connection, flt: Filter, conjunto_id: int) -> None:
    rows = conn.execute("SELECT id, titulo, trecho FROM descartadas WHERE conjunto_id=?", (conjunto_id,)).fetchall()
    conn.executemany("UPDATE descartadas SET pontos=? WHERE id=?", [(flt.score(r["titulo"], r["trecho"]), r["id"]) for r in rows])
