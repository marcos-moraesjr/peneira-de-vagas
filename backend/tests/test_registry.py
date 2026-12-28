import pytest
from playwright.sync_api import Error as PlaywrightError

from backend.app.sources.navigator import playwright_session
from backend.app.sources.errors import SourceBlocked, SourceUnavailable
from backend.app.sources.registry import build_sources


def test_fontes_ativas_na_ordem_navegador_primeiro_e_api_por_ultimo(settings):
    assert [source.name for source in build_sources(settings)] == ["linkedin", "indeed", "gupy"]


def test_chrome_dedicado_fechado_falha_com_cdp_indisponivel(settings):
    fechado = settings.navegador.__class__(**{**settings.navegador.__dict__, "cdp_url": "http://127.0.0.1:9", "timeout_s": 3})
    sem_chrome = settings.__class__(**{**settings.__dict__, "navegador": fechado})
    with pytest.raises(SourceUnavailable) as erro:
        with playwright_session(sem_chrome):
            pass
    assert erro.value.motivo == "cdp_indisponivel"
    assert "9" in erro.value.detalhe


def _com_abas(settings, paralelas):
    navegador = settings.navegador.__class__(**{**settings.navegador.__dict__, "abas_paralelas": paralelas})
    return settings.__class__(**{**settings.__dict__, "navegador": navegador})


class _PaginaFalsa:
    def __init__(self, eventos=None):
        self.fechada = False
        self.eventos = [] if eventos is None else eventos

    def close(self):
        self.fechada = True
        self.eventos.append("fecha_aba")


class _ChromeHttpFalso:
    HTTPError = OSError

    def __init__(self, abas, eventos):
        self.abas, self.eventos = abas, eventos

    def get(self, url):
        abas = [{"type": "page"}] * self.abas + [{"type": "service_worker"}]
        return type("Resposta", (), {"json": lambda _: abas})()

    def put(self, url):
        self.eventos.append("abre_aba")


def _playwright_falso(monkeypatch, pagina):
    class Contexto:
        def new_page(self):
            return pagina

    class Navegador:
        contexts = [Contexto()]

    class Chromium:
        def connect_over_cdp(self, *args, **kwargs):
            return Navegador()

    class Playwright:
        chromium = Chromium()

        def stop(self):
            pass

    class Inicio:
        def start(self):
            return Playwright()

    monkeypatch.setattr("backend.app.sources.navigator.sync_playwright", lambda: Inicio())
    monkeypatch.setattr("backend.app.sources.navigator.httpx", _ChromeHttpFalso(2, pagina.eventos))


def test_bloqueio_mantem_a_aba_aberta_para_o_usuario_resolver(settings, monkeypatch):
    pagina = _PaginaFalsa()
    _playwright_falso(monkeypatch, pagina)
    with pytest.raises(SourceBlocked):
        with playwright_session(_com_abas(settings, False)):
            raise SourceBlocked("bloqueio", motivo="cloudflare")
    assert pagina.fechada is False


@pytest.mark.parametrize("erro", [None, SourceUnavailable("fora", motivo="http_erro")])
def test_aba_fecha_ao_terminar_sem_bloqueio(settings, monkeypatch, erro):
    pagina = _PaginaFalsa()
    _playwright_falso(monkeypatch, pagina)
    try:
        with playwright_session(_com_abas(settings, False)):
            if erro:
                raise erro
    except SourceUnavailable:
        pass
    assert pagina.fechada is True


@pytest.mark.parametrize("abas, eventos", [(1, ["abre_aba", "fecha_aba"]), (2, ["fecha_aba"])])
def test_ao_fechar_a_ultima_aba_abre_outra_antes_para_o_chrome_continuar_aberto(settings, monkeypatch, abas, eventos):
    pagina = _PaginaFalsa()
    _playwright_falso(monkeypatch, pagina)
    monkeypatch.setattr("backend.app.sources.navigator.httpx", _ChromeHttpFalso(abas, pagina.eventos))
    with playwright_session(_com_abas(settings, False)):
        pass
    assert pagina.eventos == eventos


class _ContextoComJanelas:
    """Chrome com a aba de outra fonte já aberta: a janela nova tem de ser achada pelo alvo, não pela ordem."""

    def __init__(self, pagina):
        self.pagina, self.pages, self.pedidos = pagina, [_PaginaFalsa()], []

    def new_cdp_session(self, page):
        alvo = "nova" if page is self.pagina else "de-outra-fonte"
        return type("Sessao", (), {"send": lambda _, metodo: {"targetInfo": {"targetId": alvo}}})()

    def new_browser_cdp_session(self):
        contexto = self

        class Sessao:
            def send(self, metodo, parametros):
                contexto.pedidos.append((metodo, parametros))
                return {"targetId": "nova"}

        return Sessao()

    def wait_for_event(self, evento, timeout):
        self.pages.append(self.pagina)


def test_abas_paralelas_abrem_cada_fonte_em_janela_propria(settings, monkeypatch):
    pagina = _PaginaFalsa()
    _playwright_falso(monkeypatch, pagina)
    contexto = _ContextoComJanelas(pagina)
    navegador = type("Navegador", (), {"contexts": [contexto], "new_browser_cdp_session": lambda _: contexto.new_browser_cdp_session()})()
    chromium = type("Chromium", (), {"connect_over_cdp": lambda *_, **__: navegador})()
    playwright = type("Playwright", (), {"chromium": chromium, "stop": lambda _: None})()
    monkeypatch.setattr("backend.app.sources.navigator.sync_playwright", lambda: type("Inicio", (), {"start": lambda _: playwright})())
    with playwright_session(_com_abas(settings, True)):
        pass

    assert contexto.pedidos == [("Target.createTarget", {"url": "about:blank", "newWindow": True})]
    assert pagina.fechada is True


class _JanelaAnunciadaNaConsulta(_ContextoComJanelas):
    """O Playwright entrega o evento "page" durante qualquer chamada: a janela pode chegar na consulta de outra aba."""

    def new_cdp_session(self, page):
        if self.pagina not in self.pages:
            self.pages.append(self.pagina)
        return super().new_cdp_session(page)

    def wait_for_event(self, evento, timeout):
        raise PlaywrightError('Timeout 30000ms exceeded while waiting for event "page"')


def test_janela_que_chega_durante_a_consulta_das_abas_nao_estoura_o_tempo(settings, monkeypatch):
    pagina = _PaginaFalsa()
    _playwright_falso(monkeypatch, pagina)
    contexto = _JanelaAnunciadaNaConsulta(pagina)
    navegador = type("Navegador", (), {"contexts": [contexto], "new_browser_cdp_session": lambda _: contexto.new_browser_cdp_session()})()
    chromium = type("Chromium", (), {"connect_over_cdp": lambda *_, **__: navegador})()
    playwright = type("Playwright", (), {"chromium": chromium, "stop": lambda _: None})()
    monkeypatch.setattr("backend.app.sources.navigator.sync_playwright", lambda: type("Inicio", (), {"start": lambda _: playwright})())
    with playwright_session(_com_abas(settings, True)):
        pass
    assert pagina.fechada is True
