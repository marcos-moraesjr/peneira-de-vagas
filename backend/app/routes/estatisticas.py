import sqlite3

from fastapi import APIRouter, Depends

from ..config import Settings
from ..deps import get_conn, get_settings
from ..schemas import DescartadasPage, EstatisticasOut, JobOut
from ..services import cemiterio, estatisticas, jobs

router = APIRouter()


@router.get("/estatisticas", response_model=EstatisticasOut)
def resumo(run_id: int | None = None, conjunto_id: int | None = None, conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    return estatisticas.resumo(conn, run_id, conjunto_id)


@router.get("/descartadas", response_model=DescartadasPage)
def listar_descartadas(
    conjunto_id: int | None = None,
    termo: str | None = None,
    limit: int | None = None,
    offset: int = 0,
    conn: sqlite3.Connection = Depends(get_conn),
    settings: Settings = Depends(get_settings),
) -> dict:
    return cemiterio.listar(conn, conjunto_id, termo, limit or settings.api.jobs_page_size, offset)


@router.post("/descartadas/{descartada_id}/resgatar", response_model=JobOut)
def resgatar(descartada_id: int, conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    return jobs.get_job(conn, cemiterio.resgatar(conn, descartada_id))
