import sqlite3

from fastapi import APIRouter, Depends

from ..config import Settings
from ..deps import get_conn, get_settings, get_now
from ..schemas import DescartadasPage, EstatisticasOut, JobOut, TemposOut
from ..services import cemiterio, estatisticas, jobs, tempos

router = APIRouter()


@router.get("/estatisticas", response_model=EstatisticasOut)
def resumo(run_id: int | None = None, conjunto_id: int | None = None, conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    return estatisticas.resumo(conn, run_id, conjunto_id)


@router.get("/estatisticas/tempos", response_model=TemposOut)
def resumo_tempos(
    run_id: int | None = None, conn: sqlite3.Connection = Depends(get_conn), settings: Settings = Depends(get_settings)
) -> dict:
    return tempos.resumo(conn, run_id, settings.api.meta_mediana_s, settings.api.meta_p90_s)


@router.get("/descartadas", response_model=DescartadasPage)
def listar_descartadas(
    conjunto_id: int | None = None,
    termo: str | None = None,
    limit: int | None = None,
    offset: int = 0,
    ordenar: str | None = None,
    direcao: str | None = None,
    fonte: str | None = None,
    q: str | None = None,
    max_dias: int | None = None,
    local: str | None = None,
    min_pontos: int | None = None,
    conn: sqlite3.Connection = Depends(get_conn),
    settings: Settings = Depends(get_settings),
    now=Depends(get_now),
) -> dict:
    return cemiterio.listar(
        conn, conjunto_id, termo, limit or settings.api.jobs_page_size, offset, ordenar=ordenar, direcao=direcao,
        fonte=fonte, q=q, corte=jobs.cutoff_date(now(), max_dias), local=local, min_pontos=min_pontos,
    )


@router.post("/descartadas/{descartada_id}/resgatar", response_model=JobOut)
def resgatar(descartada_id: int, conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    return jobs.get_job(conn, cemiterio.resgatar(conn, descartada_id))
