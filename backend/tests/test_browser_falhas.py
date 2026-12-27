"""BrowserSource diante de falhas: bloqueio, verificação, painel e abertura de página."""
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime, timezone

import pytest

from backend.app.sources.browser import BrowserSource
from backend.app.sources.navigator import PlaywrightNavigator, playwright_session
from backend.app.sources.errors import (
    BrowserClosed, PageReadError, SourceLayoutChanged, SourceRateLimited, SourceUnavailable,
)
from backend.app.sources.types import Job
from playwright.sync_api import Error as PlaywrightError
from backend.tests.browser_fakes import (
    FakeNavigator, FakeSite, PanelOnlySite, card, make_source,
)
from backend.tests.test_browser_source import FakeGate, make_source_with_gate


def test_reabertura_interrompida_logo_apos_a_verificacao_tenta_de_novo(settings):
    """Ao concluir o CAPTCHA o Chrome ainda está redirecionando; o `goto` da reabertura pode ser abortado."""
    nav = FakeNavigator({"https://site/?q=x&start=0": {"url": "https://site/login", "raw": []}})
    gate = FakeGate(nav, "https://site/?q=x&start=0", {"raw": [card(1)]})
    abertas = nav.open

    def open_interrompido_uma_vez(url):
        abertas(url)
        if nav.opened.count(url) == 2:
            raise SourceUnavailable(f"Falha ao abrir {url}: net::ERR_ABORTED", motivo="http_erro")

    nav.open = open_interrompido_uma_vez
    source = make_source_with_gate(settings, nav, gate)
    assert [j.id for j in source.search(["x"])] == ["1"]


def test_reabertura_que_continua_falhando_apos_a_verificacao_interrompe_a_fonte(settings):
    nav = FakeNavigator({"https://site/?q=x&start=0": {"url": "https://site/login", "raw": []}})
    gate = FakeGate(nav, "https://site/?q=x&start=0", {"raw": [card(1)]})
    abertas = nav.open

    def open_sempre_falha_apos_bloqueio(url):
        abertas(url)
        if nav.opened.count(url) >= 2:
            raise SourceUnavailable(f"Falha ao abrir {url}", motivo="http_erro")

    nav.open = open_sempre_falha_apos_bloqueio
    source = make_source_with_gate(settings, nav, gate)
    with pytest.raises(SourceUnavailable):
        source.search(["x"])


def test_navegador_repete_goto_abortado_ate_ter_sucesso():
    class Page:
        def __init__(self):
            self.calls = 0

        def goto(self, url, wait_until, timeout):
            self.calls += 1
            if self.calls < 3:
                raise PlaywrightError("net::ERR_ABORTED")

    page = Page()
    PlaywrightNavigator(page, timeout_ms=1000, max_tentativas_abertura=3).open("https://indeed.test/job")
    assert page.calls == 3


def test_navegador_informa_status_http_e_nao_repete_resposta_de_erro():
    """O código do Chromium esconde o status HTTP que explica a falha da página."""
    url = "https://linkedin.test/jobs?start=25"

    class Response:
        def __init__(self, response_url):
            self.url = response_url
            self.status = 429

    class Page:
        def __init__(self):
            self.calls = 0
            self.listener = None

        def on(self, event, listener):
            assert event == "response"
            self.listener = listener

        def remove_listener(self, event, listener):
            assert event == "response"
            assert listener is self.listener
            self.listener = None

        def goto(self, url, wait_until, timeout):
            self.calls += 1
            self.listener(Response(url))
            raise PlaywrightError("net::ERR_HTTP_RESPONSE_CODE_FAILURE")

    page = Page()
    with pytest.raises(SourceUnavailable, match=r"HTTP 429.*ERR_HTTP_RESPONSE_CODE_FAILURE"):
        PlaywrightNavigator(page, timeout_ms=1000, max_tentativas_abertura=3).open(url)
    assert page.calls == 1
    assert page.listener is None


def test_navegador_aborta_depois_do_limite_de_gotos_abortados():
    class Page:
        def goto(self, url, wait_until, timeout):
            raise PlaywrightError("net::ERR_ABORTED")

    with pytest.raises(SourceUnavailable, match="ERR_ABORTED"):
        PlaywrightNavigator(Page(), timeout_ms=1000, max_tentativas_abertura=2).open("https://indeed.test/job")


def test_falha_de_abertura_informa_fonte_etapa_e_url(settings):
    nav = FakeNavigator({"https://site/?q=x&start=0": {"raw": []}})

    def open_falha(url):
        raise SourceUnavailable(
            f"Falha ao abrir {url} após 3 tentativas: net::ERR_ABORTED",
            motivo="http_erro",
        )

    nav.open = open_falha
    source, *_ = make_source(settings, nav)

    with pytest.raises(SourceUnavailable) as erro:
        source.search(["x"])

    assert erro.value.detalhe == (
        "Fonte fake: falha na etapa busca: Falha ao abrir "
        "https://site/?q=x&start=0 após 3 tentativas: net::ERR_ABORTED"
    )


def test_bloqueio_no_detalhe_com_confirmacao_retoma_a_vaga(settings):
    detalhe = "https://site/job/1"
    nav = FakeNavigator({}, details={detalhe: {"url": "https://site/login", "detail": ""}})
    gate = FakeGate(nav, detalhe, {"detail": "descrição completa"})
    nav.details = nav.pages  # a página liberada vale também para o detalhe
    nav.pages[detalhe] = {"url": "https://site/login"}
    source = make_source_with_gate(settings, nav, gate)
    job = Job("1", "Vaga 1", "ACME", detalhe, "resumo", "fake")
    assert source.enrich([job])[0].trecho == "descrição completa"


class FakeDatedSite(FakeSite):
    published_selectors = ["#when"]

    def parse_published(self, text, now):
        return f"{now.date().isoformat()}|{text}" if text else None


def test_enrich_le_a_data_de_publicacao_do_detalhe_quando_o_site_a_informa(settings):
    link = "https://site/job/1"
    nav = FakeNavigator({}, details={link: {"detail": "descrição", "published": "há 3 dias"}})

    @contextmanager
    def session():
        yield nav

    agora = datetime(2026, 10, 14, 12, 0, tzinfo=timezone.utc)
    source = BrowserSource(
        FakeDatedSite(), settings, session, pause=lambda: None, scroll_pause=lambda: None, clock=lambda: agora
    )
    job = Job("1", "Vaga 1", "ACME", link, "curto", "fake")
    assert source.enrich([job])[0].publicada_em == "2026-10-14|há 3 dias"


def test_enrich_sem_data_no_detalhe_mantem_publicada_em_vazia(settings):
    link = "https://site/job/1"
    nav = FakeNavigator({}, details={link: {"detail": "descrição"}})

    @contextmanager
    def session():
        yield nav

    source = BrowserSource(FakeDatedSite(), settings, session, pause=lambda: None, scroll_pause=lambda: None)
    assert source.enrich([Job("1", "Vaga 1", "ACME", link, "curto", "fake")])[0].publicada_em is None


def _fonte_datada(settings, nav, site=None):
    @contextmanager
    def session():
        yield nav

    agora = datetime(2026, 10, 14, 12, 0, tzinfo=timezone.utc)
    return BrowserSource(
        site or FakeDatedSite(), settings, session, pause=lambda: None, scroll_pause=lambda: None, clock=lambda: agora
    )


def test_enrich_sem_data_no_seletor_procura_a_linha_da_data_no_texto_da_pagina(settings):
    link = "https://site/job/1"
    corpo = "Engenheiro\nACME\nBelo Horizonte · Há 3 dias · 95 candidaturas\nSobre a vaga"
    nav = FakeNavigator({}, details={link: {"detail": corpo, "published": ""}})
    job = Job("1", "Vaga 1", "ACME", link, "curto", "fake")
    assert _fonte_datada(settings, nav).enrich([job])[0].publicada_em == "2026-10-11T12:00:00Z"


def test_enrich_avisa_no_log_quantas_vagas_ficaram_sem_data(settings, caplog):
    um, dois = "https://site/job/1", "https://site/job/2"
    nav = FakeNavigator({}, details={um: {"detail": "d", "published": "há 3 dias"}, dois: {"detail": "d"}})
    jobs = [Job("1", "V1", "ACME", um, "c", "fake"), Job("2", "V2", "ACME", dois, "c", "fake")]
    with caplog.at_level("WARNING"):
        _fonte_datada(settings, nav).enrich(jobs)
    assert "1 de 2 vagas abertas no detalhe ficaram sem data" in caplog.text


def test_enrich_nao_avisa_quando_todas_as_vagas_tem_data(settings, caplog):
    um = "https://site/job/1"
    nav = FakeNavigator({}, details={um: {"detail": "d", "published": "há 3 dias"}})
    with caplog.at_level("WARNING"):
        _fonte_datada(settings, nav).enrich([Job("1", "V1", "ACME", um, "c", "fake")])
    assert "sem data" not in caplog.text


class FakeNavigatorPorSeletor(FakeNavigator):
    def first_text(self, selectors):
        if selectors == ["body"]:
            return self._current.get("detail", "")
        return self._current.get("por_seletor", {}).get(selectors[0], "")


class FakeDoisSeletores(FakeDatedSite):
    published_selectors = ["#a", "#b"]


def test_enrich_tenta_cada_seletor_da_data_ate_um_dar_data(settings):
    link = "https://site/job/1"
    nav = FakeNavigatorPorSeletor({}, details={link: {"detail": "descrição", "por_seletor": {"#a": "", "#b": "há 2 dias"}}})
    job = Job("1", "Vaga 1", "ACME", link, "curto", "fake")
    assert _fonte_datada(settings, nav, FakeDoisSeletores()).enrich([job])[0].publicada_em == "2026-10-14|há 2 dias"


def _com_falhas_seguidas(settings, limite):
    return replace(settings, navegador=replace(settings.navegador, max_falhas_termo_seguidas=limite))


def _nav_que_falha_em(urls, erro, pages):
    nav = FakeNavigator(pages)
    abertas = nav.open

    def open_com_falha(url):
        abertas(url)
        if url in urls:
            raise erro(f"Falha ao abrir {url}: net::ERR_ABORTED")

    nav.open = open_com_falha
    return nav


def test_termo_que_falha_por_erro_transitorio_e_pulado_e_a_busca_segue(settings):
    nav = _nav_que_falha_em(
        {"https://site/?q=a&start=0"},
        SourceUnavailable,
        {"https://site/?q=b&start=0": {"raw": [card(1)]}, "https://site/?q=b&start=2": {"raw": []}},
    )
    source, *_ = make_source(_com_falhas_seguidas(settings, 2), nav)
    assert [j.id for j in source.search(["a", "b"])] == ["1"]
    assert "https://site/?q=b&start=0" in nav.opened


def test_falhas_seguidas_acima_do_limite_encerram_a_fonte(settings):
    nav = _nav_que_falha_em(
        {"https://site/?q=a&start=0", "https://site/?q=b&start=0"}, SourceUnavailable, {}
    )
    source, *_ = make_source(_com_falhas_seguidas(settings, 2), nav)
    with pytest.raises(SourceUnavailable):
        source.search(["a", "b", "c"])
    assert "https://site/?q=c&start=0" not in nav.opened


def test_termo_com_sucesso_zera_a_contagem_de_falhas_seguidas(settings):
    nav = _nav_que_falha_em(
        {"https://site/?q=a&start=0", "https://site/?q=c&start=0"},
        SourceUnavailable,
        {"https://site/?q=b&start=0": {"raw": [card(1)]}, "https://site/?q=b&start=2": {"raw": []}},
    )
    source, *_ = make_source(_com_falhas_seguidas(settings, 2), nav)
    assert [j.id for j in source.search(["a", "b", "c"])] == ["1"]


def test_limitacao_de_taxa_encerra_a_fonte_sem_pular_para_o_proximo_termo(settings):
    nav = _nav_que_falha_em({"https://site/?q=a&start=0"}, SourceRateLimited, {})
    source, *_ = make_source(_com_falhas_seguidas(settings, 5), nav)
    with pytest.raises(SourceRateLimited):
        source.search(["a", "b"])
    assert nav.opened == ["https://site/?q=a&start=0"]


def test_navegador_classifica_http_429_como_limitacao_de_taxa():
    class Response:
        def __init__(self, response_url):
            self.url = response_url
            self.status = 429

    class Page:
        listener = None

        def on(self, event, listener):
            self.listener = listener

        def remove_listener(self, event, listener):
            self.listener = None

        def goto(self, url, wait_until, timeout):
            self.listener(Response(url))
            raise PlaywrightError("net::ERR_HTTP_RESPONSE_CODE_FAILURE")

    with pytest.raises(SourceRateLimited):
        PlaywrightNavigator(Page(), timeout_ms=1000, max_tentativas_abertura=3).open("https://linkedin.test/jobs")


def _painel_que_falha_em(settings, falham, limite=3):
    nav = FakeNavigator({})
    nav._current = {"detail": "descrição"}
    nav.open_detail = lambda js: not any(f'"{id_}"' in js for id_ in falham)

    @contextmanager
    def session():
        yield nav

    config = replace(settings, navegador=replace(settings.navegador, max_falhas_detalhe_seguidas=limite))
    return BrowserSource(PanelOnlySite(), config, session, pause=lambda: None, scroll_pause=lambda: None, sleep=lambda s: None)


def _vagas(*ids):
    return [Job(i, f"Vaga {i}", "ACME", f"https://site/job/{i}", "curto", "fake") for i in ids]


def test_vaga_cujo_painel_nao_abre_e_pulada_e_as_demais_seguem(settings):
    source = _painel_que_falha_em(settings, {"2"})
    entregues = []
    source.enrich(_vagas("1", "2", "3"), on_job=entregues.append)
    assert [j.id for j in entregues] == ["1", "3"]


def test_paineis_seguidos_acima_do_limite_encerram_a_fonte(settings):
    source = _painel_que_falha_em(settings, {"1", "2", "3", "4"}, limite=2)
    entregues = []
    with pytest.raises(SourceLayoutChanged):
        source.enrich(_vagas("1", "2", "3", "4"), on_job=entregues.append)


def test_painel_que_abre_zera_a_contagem_de_falhas_seguidas(settings):
    source = _painel_que_falha_em(settings, {"1", "3"}, limite=2)
    entregues = []
    source.enrich(_vagas("1", "2", "3", "4"), on_job=entregues.append)
    assert [j.id for j in entregues] == ["2", "4"]


class PaginaQueFalha:
    """Página do Playwright cuja leitura sempre levanta o erro dado."""

    url = "https://site/"

    def __init__(self, mensagem):
        self.mensagem = mensagem

    def _falha(self, *args, **kwargs):
        raise PlaywrightError(self.mensagem)

    evaluate = locator = title = goto = _falha

    def inner_text(self, selector, timeout):
        return ""


LEITURAS = [
    lambda nav: nav.first_text(["#desc"]),
    lambda nav: nav.extract("JS"),
    lambda nav: nav.extract_progressive("JS", "li", lambda: None),
    lambda nav: nav.expand_detail("JS"),
    lambda nav: nav.open_detail("JS"),
    lambda nav: nav.snapshot(),
]


@pytest.mark.parametrize("ler", LEITURAS)
def test_erro_do_playwright_na_leitura_vira_erro_da_fonte(ler):
    navegador = PlaywrightNavigator(PaginaQueFalha("Timeout 30000ms exceeded"), timeout_ms=1000)
    with pytest.raises(PageReadError, match="Timeout 30000ms") as erro:
        ler(navegador)
    assert erro.value.motivo == "erro_interno"


@pytest.mark.parametrize("ler", [*LEITURAS, lambda nav: nav.open("https://site/x")])
def test_aba_ou_chrome_fechado_vira_cdp_indisponivel(ler):
    navegador = PlaywrightNavigator(PaginaQueFalha("Target page, context or browser has been closed"), timeout_ms=1000)
    with pytest.raises(BrowserClosed) as erro:
        ler(navegador)
    assert erro.value.motivo == "cdp_indisponivel"


def navegador_com_detalhe_que_falha(erro, falham):
    nav = FakeNavigator({"https://site/?q=x&start=0": {"raw": [card(1), card(2)]}})
    original = nav.first_text

    def first_text(selectors):
        if nav.opened[-1] in falham:
            raise erro
        return original(selectors)

    nav.first_text = first_text
    return nav


def test_descricao_que_nao_pode_ser_lida_pula_so_aquela_vaga(settings):
    nav = navegador_com_detalhe_que_falha(PageReadError("sumiu"), {"https://site/job/1"})
    source, *_ = make_source(settings, nav)
    lidas = []
    source.search_and_enrich(["x"], lambda page: page, on_job=lidas.append)
    assert [vaga.id for vaga in lidas] == ["2"]


def test_chrome_fechado_no_detalhe_encerra_a_fonte(settings):
    nav = navegador_com_detalhe_que_falha(BrowserClosed("fechado"), {"https://site/job/1"})
    source, *_ = make_source(settings, nav)
    with pytest.raises(BrowserClosed):
        source.search_and_enrich(["x"], lambda page: page)
    assert "https://site/job/2" not in nav.opened


def test_chrome_fechado_na_busca_nao_passa_para_o_proximo_termo(settings):
    nav = FakeNavigator({})
    abertas = []

    def open_fechado(url):
        abertas.append(url)
        raise BrowserClosed("fechado")

    nav.open = open_fechado
    source, *_ = make_source(settings, nav)
    with pytest.raises(BrowserClosed):
        source.search(["x", "y"])
    assert len(abertas) == 1


def test_falha_de_conexao_ao_chrome_informa_a_causa_real(settings, monkeypatch):
    class Chromium:
        def connect_over_cdp(self, url, timeout):
            raise PlaywrightError("Timeout 30000ms exceeded\nCall log:\n  - <ws connected>")

    class Playwright:
        chromium = Chromium()

        def start(self):
            return self

        def stop(self):
            pass

    monkeypatch.setattr("backend.app.sources.navigator.sync_playwright", Playwright)

    with pytest.raises(SourceUnavailable) as failure:
        with playwright_session(settings):
            pass

    assert failure.value.motivo == "cdp_indisponivel"
    assert "Timeout 30000ms exceeded" in str(failure.value)
    assert "Call log" not in str(failure.value)
