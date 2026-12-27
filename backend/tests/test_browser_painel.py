"""Abertura do painel de detalhe com navegador simulado (sem Chrome e sem rede)."""
from contextlib import contextmanager

import pytest

from backend.app.sources.browser import BrowserSource
from backend.app.sources.navigator import PlaywrightNavigator
from backend.app.sources.errors import SourceLayoutChanged
from backend.app.sources.types import Job
from backend.tests.browser_fakes import ExpandableSite, FakeNavigator, PanelOnlySite


def test_depois_de_navegar_para_uma_vaga_as_seguintes_vao_direto_ao_link_sem_tentar_o_painel(settings):
    # o goto do fallback sai da lista: os cards somem e tentar o painel das próximas só gasta os intervalos
    jobs = [Job(i, f"Vaga {i}", "ACME", f"https://site/job/{i}", "curto", "fake") for i in ("1", "2", "3")]
    nav = FakeNavigator({}, details={job.link: {"detail": "descrição"} for job in jobs})
    tentativas = []
    nav.open_detail = lambda js: tentativas.append(js) and False

    @contextmanager
    def session():
        yield nav

    esperas = []
    source = BrowserSource(
        ExpandableSite(), settings, session, pause=lambda: None, scroll_pause=lambda: None, sleep=esperas.append
    )
    source.enrich(jobs)
    assert nav.opened == [job.link for job in jobs]
    assert len(tentativas) == settings.navegador.max_tentativas_painel
    assert len(esperas) == settings.navegador.max_tentativas_painel - 1


class FakePaginaEstreita:
    """Layout estreito do Indeed: o clique troca a lista pela página da vaga; `go_back` traz a lista de volta."""

    def __init__(self):
        self.url = "https://br.indeed.com/jobs?q=x&vjk=a"
        self.voltou = 0

    def evaluate(self, js):
        return self.url.startswith("https://br.indeed.com/jobs")

    def go_back(self, **kwargs):
        self.voltou += 1
        self.url = "https://br.indeed.com/jobs?q=x&vjk=a"

    def wait_for_timeout(self, ms):
        pass


def test_painel_volta_a_lista_quando_o_layout_estreito_deixou_a_aba_na_pagina_da_vaga():
    page = FakePaginaEstreita()
    navigator = PlaywrightNavigator(page, timeout_ms=1000)
    assert navigator.open_detail("clicar") is True
    page.url = "https://br.indeed.com/viewjob?jk=a&from=serp"  # efeito do clique na janela estreita
    assert navigator.open_detail("clicar") is True
    assert page.voltou == 1


def test_painel_que_segue_mostrando_outra_vaga_nao_tem_a_descricao_lida(settings):
    class VerifiedPanelSite(PanelOnlySite):
        detail_ready_js = "READY __JOB_ID__"

    nav = FakeNavigator({})
    nav._current = {"detail": "descrição da vaga anterior"}
    checked = []
    nav.wait_detail = lambda js: checked.append(js) and False

    @contextmanager
    def session():
        yield nav

    source = BrowserSource(VerifiedPanelSite(), settings, session, pause=lambda: None, scroll_pause=lambda: None, sleep=lambda s: None)
    with pytest.raises(SourceLayoutChanged, match="painel"):
        source.enrich([Job("2", "Vaga 2", "ACME", "https://site/job/2", "curto", "fake")])
    assert checked == ['READY "2"'] * settings.navegador.max_tentativas_painel
