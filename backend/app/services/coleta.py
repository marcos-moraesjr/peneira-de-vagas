"""Coleta de uma fonte numa execução: triagem, gravação das aprovadas e contagem dos descartes."""
import logging
import sqlite3

from .. import db
from ..config import Settings
from ..sources.types import Job
from . import cache_detalhe, cemiterio
from .filters import Filter
from .triagem import Triagem, triar_detalhe, triar_lista

log = logging.getLogger(__name__)

# Fontes cuja lista já traz a descrição: não há página de detalhe aberta.
FONTES_SEM_PAGINA = ("gupy",)
CONTADORES = (
    "aprovadas", "novas", "abertas", "ja_conhecidas",
    "excluidas_palavra", "excluidas_local", "excluidas_modalidade", "abaixo_pontos",
)


class Coleta:
    def __init__(
        self, conn: sqlite3.Connection, settings: Settings, flt: Filter, fonte: str, *,
        filtrar: bool, conjunto_id: int, run_id: int, agora: str,
    ):
        self._conn, self._settings, self._flt, self._filtrar = conn, settings, flt, filtrar
        self._fonte, self._abre_pagina = fonte, fonte not in FONTES_SEM_PAGINA
        self._conjunto_id, self._run_id, self._agora = conjunto_id, run_id, agora
        # retomada: os contadores já gravados na linha da fonte continuam somando (zeros numa execução nova)
        linha = conn.execute(f"SELECT {', '.join(CONTADORES)} FROM run_sources WHERE run_id=? AND fonte=?", (run_id, fonte)).fetchone()
        self.contadores = {nome: linha[nome] or 0 for nome in CONTADORES}
        self.lidas = 0
        self._cards: dict[str, str] = {}  # trecho do card por id, para saber se o detalhe trouxe a descrição

    def selecionar(self, page: list[Job]) -> list[Job]:
        """Deduplicação e triagem da página antes de abrir os detalhes."""
        self.lidas += len(page)
        unknown = db.filter_unknown(self._conn, page, self._conjunto_id)
        conhecidas = len(page) - len(unknown)
        self.contadores["ja_conhecidas"] += conhecidas
        self.contadores["aprovadas"] += conhecidas
        if not self._filtrar:
            return unknown
        triagem = triar_lista(unknown, self._flt, self._settings)
        self._descartar(triagem, parcial=True)
        a_abrir = self._separar_nao_lidas(triagem.aprovadas)
        self._log_triagem(len(page), conhecidas, len(unknown) - len(triagem.aprovadas), len(triagem.aprovadas), a_abrir)
        return a_abrir

    def _log_triagem(self, vagas: int, conhecidas: int, descartadas: int, aprovadas: int, a_abrir: list[Job]) -> None:
        """Explica por que uma página de resultados passa sem vaga aberta."""
        log.info(
            "Triagem da pagina: fonte=%s vagas=%d conhecidas=%d descartadas=%d do_cache=%d a_abrir=%d",
            self._fonte, vagas, conhecidas, descartadas, aprovadas - len(a_abrir), len(a_abrir),
        )

    def _separar_nao_lidas(self, jobs: list[Job]) -> list[Job]:
        """Avalia na hora as vagas já lidas e devolve só as que precisam abrir a página."""
        if not self._abre_pagina:
            return jobs
        nao_lidas = []
        for job in jobs:
            lida = cache_detalhe.completar(self._conn, job)
            if lida:
                self._avaliar(lida)
                continue
            self._cards[job.id] = job.trecho
            nao_lidas.append(job)
        return nao_lidas

    def salvar(self, job: Job) -> None:
        """Avalia a vaga com o detalhe e grava assim que ele é lido, para aparecer na lista antes de a fonte terminar."""
        self.contadores["abertas"] += int(self._abre_pagina)
        # sem descrição (só o texto do card) a página é reaberta na próxima vez
        if self._abre_pagina and job.trecho != self._cards.get(job.id):
            cache_detalhe.guardar(self._conn, job, self._agora)
        self._avaliar(job)

    def _avaliar(self, job: Job) -> None:
        triagem = triar_detalhe([job], self._flt, self._settings) if self._filtrar else Triagem(aprovadas=[job])
        self._descartar(triagem, parcial=False)
        self.contadores["aprovadas"] += len(triagem.aprovadas)
        self.contadores["novas"] += db.insert_new_jobs(
            self._conn, triagem.aprovadas, triagem.pontos, self._run_id, self._agora, self._conjunto_id,
            triagem.resgatadas,
        )

    def _descartar(self, triagem: Triagem, *, parcial: bool) -> None:
        self.contadores["excluidas_local"] += len(triagem.por_local)
        self.contadores["excluidas_modalidade"] += len(triagem.por_modalidade)
        self.contadores["excluidas_palavra"] += len(triagem.por_palavra)
        self.contadores["abaixo_pontos"] += len(triagem.abaixo_pontos)
        cemiterio.registrar(
            self._conn, triagem.por_palavra, self._flt,
            conjunto_id=self._conjunto_id, run_id=self._run_id, agora=self._agora, parcial=parcial,
        )
