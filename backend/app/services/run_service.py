"""Orquestra uma execução: busca por fonte (isolada), filtro, deduplicação e registro do resultado."""
import json
import logging
import sqlite3
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import date
from typing import Protocol

from .. import db
from ..config import Settings
from ..errors import DomainError
from ..sources.cronometro import Cronometro
from ..sources.errors import SourceEmpty, SourceError
from ..sources.parada import Parada
from ..sources.types import Job
from . import cache_detalhe, conjuntos, duplicadas, keywords, logs, runs, scanners, tempos
from .coleta import Coleta
from .filters import Filter, normalize
from .ocupacao import Ocupacao
from .scanners import Manifest

log = logging.getLogger(__name__)

# Falha que encerra a sequência de conjuntos: bloqueio, login ou limitação de taxa (nunca contornados) e Chrome
# fechado (os demais conjuntos falhariam do mesmo jeito).
MOTIVOS_QUE_ENCERRAM_A_SEQUENCIA = ("captcha", "login", "http_erro", "cdp_indisponivel")


class Source(Protocol):
    name: str

    def search(self, termos: list[str]) -> list[Job]: ...

    def enrich(self, jobs: list[Job], on_job: Callable[[Job], None] | None = None) -> list[Job]: ...


def build_filter(conn: sqlite3.Connection, settings: Settings, conjunto_id: int | None = None) -> tuple[list[str], Filter]:
    """Termos enviados às fontes (só os `busca`, os primeiros `max_termos_busca`) e o filtro, que pontua com
    `busca` + `ranking` (um termo nos dois grupos conta uma vez). Palavras do conjunto pedido (padrão: o ativo)."""
    termos = [k["termo"] for k in keywords.list_all(conn, "busca", conjunto_id)]
    ranking = [k["termo"] for k in keywords.list_all(conn, "ranking", conjunto_id)]
    pontuam = list({normalize(termo): termo for termo in termos + ranking}.values())
    exclusoes = [k["termo"] for k in keywords.list_all(conn, "exclusao", conjunto_id)]
    empresas = [k["termo"] for k in keywords.list_all(conn, "empresa", conjunto_id)]
    f = settings.filtro
    return termos[: settings.busca.max_termos_busca], Filter(
        pontuam, exclusoes, f.peso_titulo, f.peso_descricao, f.min_score,
        f.min_palavras_exclusao, f.pontos_resgate, empresas,
    )


def _update_source(conn: sqlite3.Connection, run_id: int, fonte: str, **fields) -> None:
    sets = ", ".join(f"{key}=?" for key in fields)
    conn.execute(f"UPDATE run_sources SET {sets} WHERE run_id=? AND fonte=?", (*fields.values(), run_id, fonte))
    conn.commit()


def _run_source(conn, settings, source: Source, termos, flt, conjunto_id: int, run_id: int, now: str) -> None:
    # retomada: lidas e posição já gravadas na linha da fonte (zeros numa execução nova)
    saved = conn.execute(
        "SELECT lidas, termo_pos, pagina_pos, termos_pulados FROM run_sources WHERE run_id=? AND fonte=?",
        (run_id, source.name),
    ).fetchone()
    pulados = dict(json.loads(saved["termos_pulados"] or "[]"))  # a fonte acrescenta e retira
    coleta = Coleta(
        conn, settings, flt, source.name,
        filtrar=getattr(source, "local_filter", True), conjunto_id=conjunto_id, run_id=run_id, agora=now,
    )

    def gravar_contadores(**posicao) -> None:
        _update_source(
            conn, run_id, source.name, lidas=saved["lidas"] + coleta.lidas,
            termos_pulados=json.dumps(sorted(pulados.items())), **coleta.contadores, **posicao,
        )

    cronometro = getattr(source, "cronometro", None) or Cronometro()

    def gravar_tempos() -> None:
        tempos.gravar(conn, run_id, source.name, cronometro.drenar())

    def selecionar(page: list[Job]) -> list[Job]:
        with cronometro.medir("filtrar_gravar"):
            return coleta.selecionar(page)

    def salvar(job: Job) -> None:
        with cronometro.medir("filtrar_gravar", job.id):
            coleta.salvar(job)
        gravar_tempos()  # a cada vaga, para acompanhar a execução enquanto ela roda

    def checkpoint(termo: int, pagina: int) -> None:
        """Próxima posição a abrir, gravada a cada página concluída: é daqui que a retomada recomeça."""
        gravar_contadores(termo_pos=termo, pagina_pos=pagina)
        gravar_tempos()

    search_and_enrich = getattr(source, "search_and_enrich", None)
    try:
        if callable(search_and_enrich):
            jobs = search_and_enrich(
                termos, selecionar, on_job=salvar, inicio=(saved["termo_pos"], saved["pagina_pos"]),
                on_page=checkpoint, pulados=pulados,
            )
        else:
            jobs = source.search(termos)
            if not jobs:
                raise SourceEmpty("A fonte não devolveu nenhuma vaga")
            source.enrich(selecionar(jobs), on_job=salvar)
    finally:
        # o que já foi lido e gravado continua contado na linha da fonte, qualquer que seja o erro
        gravar_contadores()
        gravar_tempos()
    total_lidas = saved["lidas"] + (coleta.lidas if callable(search_and_enrich) else len(jobs))
    if not total_lidas:  # na retomada, `jobs` só traz o trecho refeito; vazio de verdade é nada lido em nenhum momento
        raise SourceEmpty("A fonte não devolveu nenhuma vaga")
    _update_source(conn, run_id, source.name, status="ok", lidas=total_lidas, **coleta.contadores)


def _warn_scanners_to_redo(conn: sqlite3.Connection, settings: Settings, manifest: Manifest, now: str) -> None:
    for state in scanners.evaluate(conn, settings, manifest, date.fromisoformat(now[:10])):
        if state["status"] == "refazer":
            log.warning(
                "Scanner %s: refazer (v%s, %d falhas seguidas, motivo %s)",
                state["fonte"], state["versao"], state["falhas_consecutivas"], state["ultimo_motivo"],
            )


@contextmanager
def _nunca_presa(settings: Settings, run_id: int, now: Callable[[], str]):
    """Erro fora do laço das fontes encerra a execução; sem isso ela fica 'executando' até reiniciar o backend."""
    try:
        yield
    except Exception as error:
        log.exception("Execução %s encerrada por erro interno", run_id)
        conn = db.connect(settings.geral.db_path)
        try:
            db.close_run(conn, run_id, now(), str(error))
        finally:
            conn.close()
        raise


def execute_run(
    settings: Settings,
    run_id: int,
    sources: list[Source],
    now: Callable[[], str],
    manifest: Manifest | None = None,
    conjunto_id: int | None = None,
    parada: Parada | None = None,
) -> None:
    """Roda cada fonte isolada: a falha de uma é registrada e a execução segue para a próxima.

    Em sequência por padrão; com `navegador.abas_paralelas` todas rodam ao mesmo tempo, uma aba por fonte."""
    parada = parada or Parada()
    conn = db.connect(settings.geral.db_path)
    try:
        with logs.registrar_execucao(settings.geral.log_dir, run_id), _nunca_presa(settings, run_id, now):
            conjunto_id = conjunto_id or conjuntos.active_id(conn)  # as vagas vão para o conjunto cujas palavras foram lidas agora
            termos, flt = build_filter(conn, settings, conjunto_id)
            termos = db.termos_da_execucao(conn, run_id, termos)
            cache_detalhe.expurgar(conn, settings.limites.dias_cache_descricao, now())
            _iniciar_cronometros(sources)
            if settings.navegador.abas_paralelas and len(sources) > 1:
                _run_sources_in_parallel(settings, run_id, sources, termos, flt, conjunto_id, now, parada)
            else:
                for source in sources:
                    _run_isolated(conn, settings, source, termos, flt, conjunto_id, run_id, now, parada)
            marcadas = duplicadas.excluir_duplicadas(conn, conjunto_id, now())
            conn.execute("UPDATE runs SET duplicadas=COALESCE(duplicadas, 0)+? WHERE id=?", (marcadas, run_id))
            conn.execute("UPDATE runs SET status='concluida', fim=? WHERE id=?", (now(), run_id))
            conn.commit()
            if manifest:
                _warn_scanners_to_redo(conn, settings, manifest, now())
    finally:
        conn.close()


def _iniciar_cronometros(sources: list[Source]) -> None:
    """Todas partem do mesmo instante: `inicio_ms` é relativo à execução, não à vez de cada fonte."""
    for source in sources:
        cronometro = getattr(source, "cronometro", None)
        if cronometro:
            cronometro.iniciar()


def _run_isolated(conn, settings, source: Source, termos, flt, conjunto_id: int, run_id: int, now, parada: Parada) -> None:
    def falhar(motivo: str, detalhe: str) -> None:
        # erro depois do pedido é efeito dele (ex.: aba travada fechada à força)
        motivo = "interrompida" if parada.pedida() else motivo
        _update_source(conn, run_id, source.name, status="falha", motivo=motivo, detalhe=detalhe)

    if parada.pedida():
        falhar("interrompida", "Busca interrompida antes desta fonte")
        return
    _update_source(conn, run_id, source.name, status="buscando")
    try:
        _run_source(conn, settings, source, termos, flt, conjunto_id, run_id, now())
    except SourceError as error:
        log.warning("Fonte %s falhou: %s (%s)", source.name, error.motivo, error.detalhe)
        falhar(error.motivo, error.detalhe)
    except Exception as error:  # noqa: BLE001 - uma fonte nunca derruba as demais
        log.exception("Erro inesperado na fonte %s", source.name)
        falhar("erro_interno", str(error))


def _run_sources_in_parallel(settings, run_id: int, sources, termos, flt, conjunto_id: int, now, parada: Parada) -> None:
    """Uma thread, uma conexão de banco e uma aba por fonte; cada uma segue com as próprias pausas."""

    def work(source: Source) -> None:
        conn = db.connect(settings.geral.db_path)
        try:
            _run_isolated(conn, settings, source, termos, flt, conjunto_id, run_id, now, parada)
        finally:
            conn.close()

    with ThreadPoolExecutor(max_workers=len(sources)) as pool:
        list(pool.map(work, sources))


def spawn_thread(target: Callable[[], None]) -> None:
    threading.Thread(target=target, daemon=True).start()


def _ends_sequence(conn: sqlite3.Connection, run_id: int) -> bool:
    marks = ",".join("?" * len(MOTIVOS_QUE_ENCERRAM_A_SEQUENCIA))
    row = conn.execute(
        f"SELECT 1 FROM run_sources WHERE run_id=? AND status='falha' AND motivo IN ({marks})", (run_id, *MOTIVOS_QUE_ENCERRAM_A_SEQUENCIA)
    ).fetchone()
    return row is not None


SourcesFor = Callable[[Settings], list[Source]]


def _busca_do_conjunto(settings: Settings, sources: list[Source], estado: str, sources_for: SourcesFor | None):
    """Config e fontes da busca de um conjunto: sem estado, as da largada; com estado, a config busca só nele."""
    if not estado:
        return settings, sources
    run_settings = replace(settings, busca=replace(settings.busca, localidades=[estado]))
    return run_settings, sources_for(run_settings) if sources_for else sources


def _parametros_do_conjunto(parametros: dict | None, conjunto_id: int, estado: str) -> dict:
    """Parâmetros gravados na execução do conjunto (a retomada refaz a busca com eles); sem estado, `localidade` fica nula."""
    return {**(parametros or {}), "conjunto_id": conjunto_id, "localidade": estado or None}


def execute_sequence(
    settings: Settings,
    run_id: int,
    conjunto_ids: list[int],
    sources: list[Source],
    now: Callable[[], str],
    manifest: Manifest | None = None,
    parametros: dict | None = None,
    sources_for: SourcesFor | None = None,
    parada: Parada | None = None,
    ocupacao: Ocupacao | None = None,
    continua: bool = False,
) -> None:
    """Roda um conjunto por execução, na ordem pedida; cada um tem a própria linha no histórico.

    O conjunto com estado definido busca nesse estado: a config e as fontes são refeitas (`sources_for`) para ele.
    Com `continua`, `run_id` é a execução anterior da sequência (retomada): o primeiro conjunto já abre uma nova.
    A execução guarda os conjuntos ainda não buscados até a seguinte ser aberta."""
    parada = parada or Parada()
    ocupacao = ocupacao or Ocupacao()
    conn = db.connect(settings.geral.db_path)
    try:
        for position, conjunto_id in enumerate(conjunto_ids):
            with _nunca_presa(settings, run_id, now):
                estado = conjuntos.estado_of(conn, conjunto_id)
                run_settings, run_sources = _busca_do_conjunto(settings, sources, estado, sources_for)
                if position or continua:
                    anterior = run_id
                    run_id = db.create_run(
                        conn, [source.name for source in run_sources], now(), manifest.versions() if manifest else None,
                        conjuntos.name_of(conn, conjunto_id), _parametros_do_conjunto(parametros, conjunto_id, estado),
                    )
                    db.set_sequencia_pendente(conn, run_id, conjunto_ids[position + 1:])
                    db.set_sequencia_pendente(conn, anterior, [])
                    ocupacao.ocupar(run_id)
            execute_run(run_settings, run_id, run_sources, now, manifest, conjunto_id, parada)
            if parada.pedida() or _ends_sequence(conn, run_id):
                log.warning("Sequência encerrada no conjunto %s", conjuntos.name_of(conn, conjunto_id))
                return
    finally:
        conn.close()


@dataclass(frozen=True)
class BuscaBase:
    """Config e fontes da largada (sem o estado de um conjunto), com que a sequência retomada segue."""

    settings: Settings
    sources: list[Source]
    sources_for: SourcesFor | None = None


def _ocupar(ocupacao: Ocupacao | None, run_id: int, parada: Parada | None, spawn, busca: Callable[[], None]) -> None:
    """Dispara a busca em segundo plano, ocupada do início ao fim (inclusive entre um conjunto e outro)."""
    if parada:
        parada.iniciar()
    if ocupacao:
        ocupacao.ocupar(run_id)

    def rodar() -> None:
        try:
            busca()
        finally:
            if ocupacao:
                ocupacao.liberar()

    spawn(rodar)


def start_run(
    conn: sqlite3.Connection,
    settings: Settings,
    sources: list[Source],
    now: Callable[[], str],
    spawn: Callable[[Callable[[], None]], None] = spawn_thread,
    manifest: Manifest | None = None,
    conjunto_ids: list[int] | None = None,
    parametros: dict | None = None,
    sources_for: SourcesFor | None = None,
    parada: Parada | None = None,
    ocupacao: Ocupacao | None = None,
) -> int:
    """Valida, abre a execução (uma por vez) e a dispara em segundo plano, gravando a versão de cada scanner.

    Com `conjunto_ids`, roda uma execução por conjunto, em sequência; devolve o id da primeira.
    `parametros` (`modalidade`, `janela_dias`) e o estado do conjunto ficam gravados na execução para a retomada."""
    if ocupacao:
        ocupacao.exigir_livre()
    ids = conjunto_ids or [conjuntos.active_id(conn)]
    if len(set(ids)) != len(ids):
        raise DomainError("Conjunto repetido na sequência")
    for conjunto_id in ids:
        if not keywords.list_all(conn, "busca", conjunto_id):
            raise DomainError(f"Adicione ao menos uma palavra-chave para buscar no conjunto {conjuntos.name_of(conn, conjunto_id)!r}")
    versions = manifest.versions() if manifest else None
    primeiro_estado = conjuntos.estado_of(conn, ids[0])
    run_id = db.create_run(
        conn, [source.name for source in sources], now(), versions, conjuntos.name_of(conn, ids[0]),
        _parametros_do_conjunto(parametros, ids[0], primeiro_estado),
    )
    db.set_sequencia_pendente(conn, run_id, ids[1:])
    _ocupar(ocupacao, run_id, parada, spawn, lambda: execute_sequence(
        settings, run_id, ids, sources, now, manifest, parametros, sources_for, parada, ocupacao
    ))
    return run_id


def resume_run(
    conn: sqlite3.Connection,
    settings: Settings,
    sources: list[Source],
    now: Callable[[], str],
    run_id: int,
    spawn: Callable[[Callable[[], None]], None] = spawn_thread,
    manifest: Manifest | None = None,
    parada: Parada | None = None,
    base: BuscaBase | None = None,
    ocupacao: Ocupacao | None = None,
) -> int:
    """Retoma, na mesma execução, as fontes (entre `sources`) que falharam: cada uma continua da página em que parou,
    com os contadores já somados. Fontes que terminaram bem não são tocadas. Depois segue os conjuntos que a sequência
    não buscou, com a `base`. `404` se a execução não existe, `422` se nenhuma das fontes falhou, `409` se há outra
    em andamento."""
    if ocupacao:
        ocupacao.exigir_livre()
    base = base or BuscaBase(settings, sources)
    run = runs.get_run(conn, run_id)
    existentes = {conjunto["id"] for conjunto in conjuntos.list_all(conn)}
    if run["conjunto_id"] and run["conjunto_id"] not in existentes:
        raise DomainError(f"O conjunto {run['conjunto']!r} desta execução foi excluído: não há o que retomar")
    failed = {row["fonte"] for row in run["fontes"] if row["status"] == "falha"}
    to_resume = [source for source in sources if source.name in failed]
    if not to_resume:
        raise DomainError("Nenhuma das fontes pedidas falhou nesta execução: não há o que retomar")
    db.reopen_run(conn, run_id, [source.name for source in to_resume])
    pendentes = [conjunto_id for conjunto_id in db.sequencia_pendente(conn, run_id) if conjunto_id in existentes]
    parametros = {key: run[key] for key in ("modalidade", "janela_dias")}
    parada = parada or Parada()

    def retomar_e_seguir() -> None:
        execute_run(settings, run_id, to_resume, now, manifest, run["conjunto_id"], parada)
        if not pendentes or parada.pedida() or _bloqueada(settings, run_id):
            return
        execute_sequence(
            base.settings, run_id, pendentes, base.sources, now, manifest, parametros, base.sources_for,
            parada, ocupacao, continua=True,
        )

    _ocupar(ocupacao, run_id, parada, spawn, retomar_e_seguir)
    return run_id


def _bloqueada(settings: Settings, run_id: int) -> bool:
    conn = db.connect(settings.geral.db_path)
    try:
        return _ends_sequence(conn, run_id)
    finally:
        conn.close()
