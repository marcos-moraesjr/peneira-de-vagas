"""Aba do Chrome dedicado via CDP: abre e lê páginas, traduz os erros do Playwright e gerencia a sessão."""
import logging
import random
import threading
import time
from collections.abc import Callable
from contextlib import AbstractContextManager, contextmanager, nullcontext, suppress
from typing import Protocol

import httpx
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeout
from playwright.sync_api import sync_playwright

from ..config import Settings
from .errors import BrowserClosed, PageReadError, SourceBlocked, SourceRateLimited, SourceUnavailable
from .navigation import DETAIL_PAGE_PATH, RATE_LIMIT_STATUSES, VISIBLE_TEXT_JS, NavigationResponse
from .parada import Parada


log = logging.getLogger(__name__)


SNAPSHOT_TEXT_CHARS = 3000
# fontes em paralelo fecham as abas em threads diferentes: contar e fechar precisa ser uma operação só
_FECHAMENTO_DE_ABA = threading.Lock()


class Navigator(Protocol):
    def open(self, url: str) -> None: ...

    def snapshot(self) -> tuple[str, str, str]: ...

    def extract(self, js: str) -> list[dict]: ...

    def extract_progressive(self, js: str, card_selector: str, pause: Callable[[], None]) -> list[dict]: ...

    def first_text(self, selectors: list[str]) -> str: ...

    def expand_detail(self, js: str) -> bool: ...

    def open_detail(self, js: str) -> bool: ...

    def wait_detail(self, js: str) -> bool: ...


def _was_closed(error: PlaywrightError) -> bool:
    return "has been closed" in str(error)


@contextmanager
def _page_errors():
    """Fronteira com o Playwright: erro de leitura da página vira erro da fonte, nunca estoura cru."""
    try:
        yield
    except PlaywrightError as error:
        if _was_closed(error):
            raise BrowserClosed(f"A aba ou o Chrome dedicado foi fechado: {error}") from error
        raise PageReadError(f"Falha ao ler a página: {error}") from error


class PlaywrightNavigator:
    def __init__(self, page, timeout_ms: int, max_tentativas_abertura: int = 1,
                 monotonic: Callable[[], float] = time.monotonic):
        self._monotonic = monotonic
        self._page = page
        self._timeout_ms = timeout_ms
        self._max_tentativas_abertura = max_tentativas_abertura

    def open(self, url: str) -> None:
        for attempt in range(self._max_tentativas_abertura):
            response = NavigationResponse(self._page, url)
            try:
                self._page.goto(url, wait_until="domcontentloaded", timeout=self._timeout_ms)
                return
            except PlaywrightTimeout as error:
                raise SourceUnavailable(
                    f"Tempo esgotado ao abrir {url} após {attempt + 1} tentativa(s)"
                    f" de {self._max_tentativas_abertura}",
                    motivo="http_erro",
                ) from error
            except PlaywrightError as error:
                if _was_closed(error):
                    raise BrowserClosed(f"A aba ou o Chrome dedicado foi fechado ao abrir {url}: {error}") from error
                detail = f"HTTP {response.status}: " if response.status else ""
                if "ERR_ABORTED" not in str(error).upper() or attempt + 1 == self._max_tentativas_abertura:
                    failure = SourceRateLimited if response.status in RATE_LIMIT_STATUSES else SourceUnavailable
                    raise failure(
                        f"Falha ao abrir {url} após {attempt + 1} tentativa(s)"
                        f" de {self._max_tentativas_abertura}: {detail}{error}",
                        motivo="http_erro",
                    ) from error
                log.warning(
                    "Abertura abortada em %s; nova tentativa %d/%d",
                    url, attempt + 2, self._max_tentativas_abertura,
                )
            finally:
                response.close()

    @_page_errors()
    def snapshot(self) -> tuple[str, str, str]:
        try:
            text = self._page.inner_text("body", timeout=self._timeout_ms)
        except PlaywrightError:
            text = ""
        return self._page.url, self._page.title(), text[:SNAPSHOT_TEXT_CHARS]

    @_page_errors()
    def extract(self, js: str) -> list[dict]:
        return self._page.evaluate(js)

    @_page_errors()
    def extract_progressive(self, js: str, card_selector: str, pause: Callable[[], None]) -> list[dict]:
        """Rola até cada card e lê o que já renderizou, sem depender de o card continuar renderizado depois.

        Um card só substitui o já lido se tiver título (o card ainda vazio tem o ID mas nada mais).
        """
        merged: dict[str, dict] = {}
        cards = self._page.locator(card_selector)

        def merge(raws: list[dict]) -> None:
            for raw in raws:
                if raw.get("id") and (raw["id"] not in merged or raw.get("title")):
                    merged[raw["id"]] = raw

        # Muitos cards do LinkedIn já vêm completos no primeiro DOM. Evita
        # rolagem e pausa nesses cards, mantendo a rolagem dos lazy cards.
        def read() -> None:
            merge(self._page.evaluate(js))

        inicio = self._monotonic()
        read()
        extracao_s = self._monotonic() - inicio
        tempos = []  # por card rolado: (rolagem, pausa, extração)
        total = cards.count()
        for index in range(total):
            card = cards.nth(index)
            card_id = card.get_attribute("data-occludable-job-id") or (card.get_attribute("componentkey") or "").rsplit("-", 1)[-1]
            if card_id and merged.get(card_id, {}).get("title"):
                continue
            tempos.append(self._reveal_card(card, pause, read))
        _log_card_times(total, extracao_s, tempos)
        return list(merged.values())

    def _reveal_card(self, card, pause: Callable[[], None], read: Callable[[], None]) -> tuple[float, float, float]:
        """Rola até o card, pausa e relê; devolve os segundos de cada passo."""
        antes = self._monotonic()
        card.scroll_into_view_if_needed(timeout=self._timeout_ms)
        rolado = self._monotonic()
        pause()
        pausado = self._monotonic()
        read()
        return rolado - antes, pausado - rolado, self._monotonic() - pausado

    @_page_errors()
    def first_text(self, selectors: list[str]) -> str:
        for selector in selectors:
            locator = self._page.locator(selector).first
            if locator.count():
                # o painel do Indeed embute um <style> na descrição; sem removê-lo o CSS consome o limite de caracteres
                return locator.evaluate(VISIBLE_TEXT_JS, timeout=self._timeout_ms) or ""
        return ""

    @_page_errors()
    def expand_detail(self, js: str) -> bool:
        expanded = bool(self._page.evaluate(js))
        if expanded:
            self._page.wait_for_timeout(100)
        return expanded

    @_page_errors()
    def wait_detail(self, js: str) -> bool:
        """Espera o painel passar a ser o da vaga clicada; False se não passar dentro do tempo limite."""
        try:
            self._page.wait_for_function(js, timeout=self._timeout_ms)
        except PlaywrightTimeout:
            return False
        return True

    @_page_errors()
    def open_detail(self, js: str) -> bool:
        opened = bool(self._page.evaluate(js))
        if not opened and DETAIL_PAGE_PATH in self._page.url:
            # janela estreita: o clique levou a aba à página da vaga e a lista sumiu; volta a ela e tenta de novo
            self._page.go_back(wait_until="domcontentloaded", timeout=self._timeout_ms)
            opened = bool(self._page.evaluate(js))
        if opened:
            self._page.wait_for_timeout(250)
        return opened


def _log_card_times(total: int, leitura_inicial_s: float, tempos: list[tuple[float, float, float]]) -> None:
    log.info(
        "Tempo cards: total=%d rolados=%d rolagem_s=%.1f pausa_s=%.1f extracao_s=%.1f card_max_s=%.1f",
        total, len(tempos), sum(t[0] for t in tempos), sum(t[1] for t in tempos),
        leitura_inicial_s + sum(t[2] for t in tempos), max(map(sum, tempos), default=0.0),
    )


def make_pause(minimum_s: float, maximum_s: float, sleep: Callable[[float], None] = time.sleep) -> Callable[[], None]:
    """Pausa aleatória (ritmo humano) entre minimum_s e maximum_s, vindos da config."""
    return lambda: sleep(random.uniform(minimum_s, maximum_s))


def keep_chrome_open(cdp_url: str, client) -> None:
    """Fechar a última aba encerra o Chrome: se só resta uma, abre outra antes."""
    base = cdp_url.rstrip("/")
    try:
        tabs = client.get(f"{base}/json/list").json()
        if sum(tab.get("type") == "page" for tab in tabs) <= 1:
            client.put(f"{base}/json/new")
    except (client.HTTPError, ValueError) as error:
        log.warning("Não foi possível garantir outra aba em %s: %s", base, error)


def close_project_tab(cdp_url: str, target_id: str, client=httpx) -> None:
    """Fecha, por HTTP, só a aba do projeto que travou: o Playwright não pode ser chamado de outra thread."""
    keep_chrome_open(cdp_url, client)
    try:
        client.get(f"{cdp_url.rstrip('/')}/json/close/{target_id}")
    except httpx.HTTPError as error:
        log.warning("Não foi possível fechar a aba travada %s: %s", target_id, error)


def _closable(settings: Settings, parada: Parada | None, context, page) -> AbstractContextManager:
    """Enquanto em uso, a aba fica registrada para ser fechada se a interrupção não a alcançar."""
    if parada is None:
        return nullcontext()
    with _page_errors():
        target_id = _target_id(context, page)
    return parada.aba(lambda: close_project_tab(settings.navegador.cdp_url, target_id))


def _target_id(context, page) -> str:
    return context.new_cdp_session(page).send("Target.getTargetInfo")["targetInfo"]["targetId"]


def _nova_janela(browser, context, timeout_ms: int):
    """Aba em segundo plano não renderiza e a fonte paralela quase para: cada uma ganha a própria janela.

    A página é achada pelo alvo criado, porque as outras fontes abrem janelas ao mesmo tempo."""
    criado = browser.new_browser_cdp_session().send("Target.createTarget", {"url": "about:blank", "newWindow": True})
    return _pagina_do_alvo(context, criado["targetId"], timeout_ms)


def _pagina_do_alvo(context, alvo: str, timeout_ms: int):
    """O evento "page" pode chegar durante a consulta de outra aba: só espera quando não há aba por consultar."""
    vistas = []
    while True:
        novas = [page for page in context.pages if page not in vistas]
        if not novas:
            context.wait_for_event("page", timeout=timeout_ms)
        for page in novas:
            if _target_id(context, page) == alvo:
                return page
            vistas.append(page)


def playwright_session(settings: Settings, parada: Parada | None = None) -> AbstractContextManager[Navigator]:
    """Conecta ao Chrome dedicado já aberto pelo usuário e usa uma aba por vez; nunca fecha o Chrome.

    A aba é fechada ao terminar, exceto em bloqueio (`SourceBlocked`): fica aberta para o usuário concluir a
    verificação à mão; a próxima execução abre uma aba nova."""

    @contextmanager
    def session():
        timeout_ms = settings.navegador.timeout_s * 1000
        playwright = sync_playwright().start()
        try:
            try:
                browser = playwright.chromium.connect_over_cdp(settings.navegador.cdp_url, timeout=timeout_ms)
            except Exception as error:  # noqa: BLE001 - qualquer falha de conexão é "Chrome indisponível"
                # o log de chamadas do Playwright vem nas linhas seguintes; a primeira já diz a causa
                cause = str(error).partition("\n")[0]
                log.warning("Falha ao conectar ao Chrome dedicado em %s: %s", settings.navegador.cdp_url, error)
                raise SourceUnavailable(
                    f"Sem conexão com o Chrome dedicado em {settings.navegador.cdp_url}: {cause}",
                    motivo="cdp_indisponivel",
                ) from error
            context = browser.contexts[0] if browser.contexts else browser.new_context()
            with _page_errors():
                paralela = settings.navegador.abas_paralelas
                page = _nova_janela(browser, context, timeout_ms) if paralela else context.new_page()
            keep_open = False
            try:
                with _closable(settings, parada, context, page):
                    yield PlaywrightNavigator(page, timeout_ms, settings.navegador.max_tentativas_abertura)
            except SourceBlocked:
                keep_open = True  # o usuário resolve a verificação à mão nesta aba
                raise
            finally:
                if not keep_open:
                    with _FECHAMENTO_DE_ABA, suppress(PlaywrightError):  # aba já fechada não esconde o erro original
                        keep_chrome_open(settings.navegador.cdp_url, httpx)
                        page.close()
        finally:
            playwright.stop()

    return session()
