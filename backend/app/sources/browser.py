"""Base comum das fontes de navegador (LinkedIn e Indeed): Chrome dedicado via CDP, ritmo humano,
detecção de bloqueio e leitura da lista. Nada aqui tenta contornar bloqueio: ao detectá-lo, a fonte para.
"""
import logging
import json
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import replace
from datetime import datetime, timezone
from typing import Protocol


from ..config import Settings
from .cronometro import Cronometro
from .errors import (
    BrowserClosed, PageReadError, SourceBlocked, SourceLayoutChanged, SourceRateLimited, SourceUnavailable,
)
from .parada import Parada
from .relative_date import find_published_line
from .types import Job
from .verification import VerificationGate
from .navigator import Navigator


log = logging.getLogger(__name__)


class Site(Protocol):
    """O que muda de um site para outro; o fluxo de leitura é o mesmo."""

    name: str
    page_size: int
    extract_js: str
    card_selector: str
    lazy_cards: bool  # True: os cards só renderizam ao rolar até eles (LinkedIn)
    detail_selectors: list[str]

    def search_url(self, termo: str, start: int) -> str: ...

    def classify(self, url: str, title: str, text: str) -> str | None: ...

    def is_empty_page(self, text: str) -> bool: ...

    def to_job(self, raw: dict) -> Job | None: ...


def _termos_a_buscar(total: int, inicio: tuple[int, int], pulados: dict[int, int]) -> list[tuple[int, int, bool]]:
    """`(índice, primeira página, é refeito)`: os pulados antes da posição e depois os termos a partir dela."""
    first_term, first_page = inicio
    refazer = [(index, pulados[index], True) for index in sorted(pulados) if index < min(first_term, total)]
    seguir = [(index, first_page if index == first_term else 0, False) for index in range(first_term, total)]
    return refazer + seguir


class BrowserSource:
    def __init__(
        self,
        site: Site,
        settings: Settings,
        session: Callable[[], AbstractContextManager],
        pause: Callable[[], None],
        scroll_pause: Callable[[], None],
        gate: VerificationGate | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
        detail_interval: Callable[[], float] = lambda: 0.0,
        sleep: Callable[[float], None] = time.sleep,
        parada: Parada | None = None,
        monotonic: Callable[[], float] = time.monotonic,
    ):
        self._monotonic = monotonic
        self.cronometro = Cronometro(monotonic)
        self._parada = parada or Parada()
        self._sleep = sleep
        self._site = site
        self._settings = settings
        self._session = session
        self._pause = pause
        self._scroll_pause = scroll_pause
        self._detail_interval = detail_interval
        self._clique_liberado: tuple[float, str] | None = None  # (instante, vaga do último clique)
        self._gate = gate
        self._clock = clock
        self.name = site.name

    def search(self, termos: list[str]) -> list[Job]:
        found: dict[str, Job] = {}
        with self._conectar() as navigator:
            self._search_terms(navigator, termos, found)
        return list(found.values())

    def search_and_enrich(
        self,
        termos: list[str],
        select_jobs: Callable[[list[Job]], list[Job]],
        on_job: Callable[[Job], None] | None = None,
        inicio: tuple[int, int] = (0, 0),
        on_page: Callable[[int, int], None] | None = None,
        pulados: dict[int, int] | None = None,
    ) -> list[Job]:
        """Busca por páginas e abre os detalhes elegíveis antes da próxima página.

        `select_jobs` recebe somente vagas novas da página; a fonte mantém a mesma aba
        para a busca e para os detalhes, reduzindo a espera visível no navegador.

        Retomada: `inicio` = (índice do termo, página) a abrir primeiro, sem reabrir o que já foi lido;
        `on_page(termo, pagina)` recebe a **próxima** posição depois de cada página concluída (detalhes inclusos).
        `pulados` (índice do termo → página) entra com o que refazer antes de seguir e é atualizado aqui.
        """
        found: dict[str, Job] = {}
        enriched = []

        def deliver(job: Job) -> None:
            enriched.append(job)
            if on_job:
                on_job(job)

        with self._conectar() as navigator:
            self._search_terms(navigator, termos, found, select_jobs, deliver, inicio, on_page, pulados)
        self._warn_missing_publication(enriched)
        return list(found.values())

    def enrich(self, jobs: list[Job], on_job: Callable[[Job], None] | None = None) -> list[Job]:
        """Abre a página de cada vaga e troca o trecho pela descrição completa (quando encontrada).

        `on_job` recebe cada vaga assim que o detalhe dela é lido (antes de abrir a próxima)."""
        if not jobs:
            return jobs
        max_chars = self._settings.filtro.trecho_max_chars
        enriched = []
        with self._conectar() as navigator:
            enriched.extend(self._enrich_jobs(navigator, jobs, max_chars, on_job))
        self._warn_missing_publication(enriched)
        return enriched

    @contextmanager
    def _conectar(self) -> Iterator[Navigator]:
        """Abre a sessão medindo só a conexão, não o que se faz dentro dela."""
        sessao = self._session()
        with self.cronometro.medir("conexao"):
            navigator = sessao.__enter__()
        try:
            yield navigator
        except BaseException:
            if not sessao.__exit__(*sys.exc_info()):
                raise
        else:
            sessao.__exit__(None, None, None)

    def _warn_missing_publication(self, jobs: list[Job]) -> None:
        """Registra quando a fonte abriu detalhes mas não encontrou suas datas."""
        if not getattr(self._site, "published_selectors", None):
            return
        undated = sum(1 for job in jobs if not job.publicada_em)
        if undated:
            log.warning(
                "Fonte %s: %d de %d vagas abertas no detalhe ficaram sem data de publicação (o texto da página pode ter mudado)",
                self.name, undated, len(jobs),
            )

    def _enrich_jobs(
        self,
        navigator: Navigator,
        jobs: list[Job],
        max_chars: int,
        on_job: Callable[[Job], None] | None,
    ) -> list[Job]:
        """Abre uma sequência de detalhes usando a aba já conectada."""
        enriched = []
        failures = 0
        last_error: SourceLayoutChanged | PageReadError | None = None
        left_list = False
        for job in jobs:
            self._parada.checar()
            try:
                self._wait_interval()
                inicio = self._monotonic()
                left_list = self._open_job_detail(navigator, job, left_list)
                aberta = self._monotonic()
                detailed = self._read_detail(navigator, job, max_chars)
            except (SourceLayoutChanged, PageReadError) as error:
                # uma vaga isolada (removida, isca, painel lento) não derruba a fonte: pula e segue; sem gravar,
                # a próxima execução tenta de novo. Falhas seguidas indicam seletor alterado de fato.
                failures += 1
                last_error = error
                if failures >= self._settings.navegador.max_falhas_detalhe_seguidas:
                    raise
                log.warning("Fonte %s: vaga %s pulada (%s)", self.name, job.id, error.detalhe)
                continue
            failures = 0
            log.info(
                "Tempo vaga: fonte=%s id=%s abrir_s=%.1f ler_s=%.1f",
                self.name, job.id, aberta - inicio, self._monotonic() - aberta,
            )
            enriched.append(detailed)
            if on_job:
                on_job(detailed)
        if last_error and not enriched:
            raise last_error
        return enriched

    def _read_detail(self, navigator: Navigator, job: Job, max_chars: int) -> Job:
        """Lê a descrição (expandida, se o site pedir) da vaga já aberta."""
        with self.cronometro.medir("ler_descricao", job.id):
            expand_detail = getattr(self._site, "expand_detail_js", None)
            if expand_detail:
                navigator.expand_detail(expand_detail)
            text = " ".join(navigator.first_text(self._site.detail_selectors).split())[:max_chars]
        return self._with_detail(navigator, job, text)

    def _open_job_detail(self, navigator: Navigator, job: Job, left_list: bool = False) -> bool:
        """Abre o painel da lista ou, se a fonte permite, a URL; True = a aba saiu da lista (próximas vão ao link)."""
        open_detail = getattr(self._site, "open_detail_js", None)
        if not open_detail or left_list:
            self._open_checked(navigator, job.link, "detalhe", job.id)
            return True
        tentativas = self._settings.navegador.max_tentativas_painel
        for attempt in range(tentativas):
            intervalo, clique = self._detail_interval(), self._monotonic()
            with self.cronometro.medir("abrir_painel", job.id) as tempo:
                abriu = self._show_panel(navigator, open_detail, job.id)
                if not abriu:
                    tempo.resultado = "nova_tentativa" if attempt + 1 < tentativas else "falha"
            if abriu:
                self._clique_liberado = (clique + intervalo, job.id)
                return False
            if attempt + 1 < tentativas:
                log.warning("Painel da vaga %s em %s não abriu; nova tentativa %d/%d", job.id, self.name, attempt + 2, tentativas)
                with self.cronometro.medir("espera_retentativa", job.id):
                    self._sleep(self._settings.navegador.intervalo_tentativa_painel_s)
        if not getattr(self._site, "detail_navigation_fallback", True):
            raise SourceLayoutChanged(f"Não abriu o painel da vaga {job.id} em {self.name} após {tentativas} tentativa(s)")
        self._open_checked(navigator, job.link, "detalhe", job.id)
        return True

    def _wait_interval(self) -> None:
        """O ritmo é o intervalo entre cliques: carregar o painel, ler e gravar já contam nele.

        Chamado antes da próxima ação no site (clique ou página)."""
        if self._clique_liberado is None:
            return
        liberado_em, job_id = self._clique_liberado
        self._clique_liberado = None
        restante = liberado_em - self._monotonic()
        if restante > 0:
            with self.cronometro.medir("pausa_ritmo", job_id):
                self._sleep(restante)

    def _show_panel(self, navigator: Navigator, open_detail: str, job_id: str) -> bool:
        """Clica no card e, quando o site sabe dizer de quem é o painel, espera o desta vaga."""
        quoted = json.dumps(job_id)
        if not navigator.open_detail(open_detail.replace("__JOB_ID__", quoted)):
            return False
        ready = getattr(self._site, "detail_ready_js", None)
        return not ready or navigator.wait_detail(ready.replace("__JOB_ID__", quoted))

    def _with_detail(self, navigator: Navigator, job: Job, text: str) -> Job:
        """Troca o trecho pela descrição e, se o site mostra a data no detalhe (LinkedIn), preenche `publicada_em`."""
        changes = {"trecho": text} if text else {}
        selectors = getattr(self._site, "published_selectors", [])
        if selectors:
            with self.cronometro.medir("ler_data", job.id):
                published = self._published_at(navigator, selectors)
            if published:
                changes["publicada_em"] = published
        return replace(job, **changes) if changes else job

    def _published_at(self, navigator: Navigator, selectors: list[str]) -> str | None:
        """Cada seletor do site, em ordem; sem data em nenhum (classe mudou), procura a linha da data no texto da página."""
        now = self._clock()
        for selector in selectors:
            published = self._site.parse_published(navigator.first_text([selector]), now)
            if published:
                return published
        return find_published_line(navigator.first_text(["body"]), now)

    def _search_terms(
        self,
        navigator: Navigator,
        termos: list[str],
        found: dict[str, Job],
        select_jobs: Callable[[list[Job]], list[Job]] | None = None,
        on_job: Callable[[Job], None] | None = None,
        inicio: tuple[int, int] = (0, 0),
        on_page: Callable[[int, int], None] | None = None,
        pulados: dict[int, int] | None = None,
    ) -> None:
        """Um termo que falha por erro transitório (timeout, 5xx, abertura abortada) é pulado, fica em `pulados` e a
        busca segue com o próximo; `max_falhas_termo_seguidas` falhas seguidas indicam problema da fonte e a encerram.
        Limitação de taxa (`SourceRateLimited`), bloqueio e seletor alterado nunca são pulados: encerram a fonte."""
        failures = 0
        last_error: SourceUnavailable | None = None
        pulados = {} if pulados is None else pulados
        for index, first_page, refeito in _termos_a_buscar(len(termos), inicio, pulados):
            self._parada.checar()
            reached = [first_page]

            def page_hook(page: int, index=index, refeito=refeito, reached=reached) -> None:
                reached[0] = page
                if refeito:  # refazer um pulado não move a posição da fonte
                    pulados[index] = page
                elif on_page:
                    on_page(index, page)

            try:
                self._search_term(navigator, termos[index], found, select_jobs, on_job, first_page, page_hook)
            except (SourceRateLimited, BrowserClosed):
                raise
            except SourceUnavailable as error:
                failures += 1
                last_error = error
                if failures >= self._settings.navegador.max_falhas_termo_seguidas:
                    raise
                log.warning("Fonte %s: termo %r pulado (%s); seguindo com o próximo", self.name, termos[index], error.detalhe)
                pulados[index] = reached[0]
                self._pausar_pagina()
            else:
                failures = 0
                pulados.pop(index, None)
            if on_page and not refeito:
                on_page(index + 1, 0)
        if last_error and not found:
            raise last_error

    def _search_term(
        self,
        navigator: Navigator,
        termo: str,
        found: dict[str, Job],
        select_jobs: Callable[[list[Job]], list[Job]] | None = None,
        on_job: Callable[[Job], None] | None = None,
        first_page: int = 0,
        on_page: Callable[[int], None] | None = None,
    ) -> None:
        """Abre até `max_paginas_por_termo` páginas de resultados do termo, a partir de `first_page`; para antes se a
        página vier vazia ou só repetir vagas que este termo já viu. Vaga já achada por outro termo fica com o primeiro
        e não é reaberta, mas não encerra a paginação deste.
        `on_page` recebe o número da próxima página depois de concluir cada uma (a última do termo não avisa)."""
        seen: set[str] = set()
        max_pages = self._settings.limites.max_paginas_por_termo
        for page_number in range(first_page, max_pages):
            self._parada.checar()
            start = page_number * self._site.page_size
            antes = self._monotonic()
            self._open_checked(navigator, self._site.search_url(termo, start), "busca")
            aberta = self._monotonic()
            with self.cronometro.medir("ler_cards"):
                raws = self._read_cards(navigator)
            log.info(
                "Tempo pagina: fonte=%s termo=%r inicio=%d busca_s=%.1f cards_s=%.1f",
                self.name, termo, start, aberta - antes, self._monotonic() - aberta,
            )
            if not raws:
                self._check_layout(navigator, start)
                return self._log_fim_do_termo(termo, "pagina_vazia")
            page = [job for job in map(self._site.to_job, raws) if job and job.id not in seen]
            ineditas = [replace(job, palavra_chave=termo) for job in page if job.id not in found]
            log.info(
                "Pagina lida: fonte=%s termo=%r inicio=%d cards=%d novas_no_termo=%d ineditas=%d",
                self.name, termo, start, len(raws), len(page), len(ineditas),
            )
            if not page:
                return self._log_fim_do_termo(termo, "so_repetidas")
            seen.update(job.id for job in page)
            for job in ineditas:
                found.setdefault(job.id, job)
            if select_jobs and ineditas:
                selected = select_jobs(ineditas)
                self._enrich_jobs(navigator, selected, self._settings.filtro.trecho_max_chars, on_job)
            if on_page and page_number + 1 < max_pages:
                on_page(page_number + 1)
        self._log_fim_do_termo(termo, "limite_de_paginas")

    def _log_fim_do_termo(self, termo: str, motivo: str) -> None:
        log.info("Termo encerrado: fonte=%s termo=%r motivo=%s", self.name, termo, motivo)

    def _read_cards(self, navigator: Navigator) -> list[dict]:
        if self._site.lazy_cards:
            return navigator.extract_progressive(self._site.extract_js, self._site.card_selector, self._scroll_pause)
        return navigator.extract(self._site.extract_js)

    def _open_checked(
        self, navigator: Navigator, url: str, etapa: str = "abertura", id_da_vaga: str | None = None
    ) -> None:
        """Abre a página; se bloqueada, espera o usuário concluir a verificação à mão e reabre **a mesma página**
        (a busca segue de onde parou). Sem portão, sem confirmação ou com o prazo esgotado, a fonte para."""
        self._wait_interval()
        try:
            with self.cronometro.medir("abrir_painel" if id_da_vaga else "abrir_busca", id_da_vaga):
                navigator.open(url)
        except SourceUnavailable as error:
            raise type(error)(
                f"Fonte {self.name}: falha na etapa {etapa}: {error.detalhe}",
                motivo=error.motivo,
            ) from error
        self._pausar_pagina(id_da_vaga)
        while True:
            try:
                self._check_block(navigator)
                return
            except SourceBlocked:
                if self._gate is None or not self._gate.wait(self.name, self._settings.navegador.espera_verificacao_s):
                    self._parada.checar()  # o pedido de interrupção também libera a espera
                    raise
            self._parada.checar()
            self._reopen_after_verification(navigator, url)
            self._pausar_pagina(id_da_vaga)

    def _pausar_pagina(self, id_da_vaga: str | None = None) -> None:
        with self.cronometro.medir("pausa_pagina", id_da_vaga):
            self._pause()

    def _reopen_after_verification(self, navigator: Navigator, url: str) -> None:
        """Ao concluir a verificação o site ainda redireciona e o `goto` pode ser abortado: uma nova tentativa, após a pausa."""
        try:
            navigator.open(url)
        except (SourceRateLimited, BrowserClosed):
            raise
        except SourceUnavailable:
            self._pause()
            navigator.open(url)

    def _check_block(self, navigator: Navigator) -> None:
        url, title, text = navigator.snapshot()
        motivo = self._site.classify(url, title, text)
        if motivo:
            raise SourceBlocked(f"Página de bloqueio detectada ({motivo}) em {url}", motivo=motivo)

    def _check_layout(self, navigator: Navigator, start: int) -> None:
        """Sem cards na primeira página e sem aviso de 'nenhum resultado' = seletor provavelmente mudou."""
        _, _, text = navigator.snapshot()
        if start == 0 and not self._site.is_empty_page(text):
            raise SourceLayoutChanged(f"Nenhum card encontrado em {self._site.name}: o seletor pode ter mudado")
