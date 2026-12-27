"""Log de tempo por etapa da fonte de navegador, com relógio e navegador simulados."""
import logging
from contextlib import contextmanager

import pytest

from backend.app.sources.browser import BrowserSource
from backend.app.sources.types import Job
from backend.tests.browser_fakes import ExpandableSite, FakeNavigator, card


def test_cada_vaga_aberta_registra_o_tempo_de_abrir_e_de_ler(settings, caplog):
    agora = [0.0]

    def gastar(segundos):
        agora[0] += segundos

    nav = FakeNavigator({}, details={"d": {"detail": "descrição"}})
    nav._current = {"detail": "descrição"}
    nav.open_detail = lambda js: gastar(3) or True
    nav.expand_detail = lambda js: gastar(2) or True

    @contextmanager
    def session():
        yield nav

    source = BrowserSource(
        ExpandableSite(), settings, session, pause=lambda: None, scroll_pause=lambda: None,
        detail_interval=lambda: 7.0, sleep=gastar, monotonic=lambda: agora[0],
    )
    with caplog.at_level(logging.INFO):
        source.enrich([Job("1", "Vaga 1", "ACME", "https://site/job/1", "curto", "fake")])
    assert "Tempo vaga: fonte=fake id=1 abrir_s=3.0 ler_s=2.0" in caplog.messages


@pytest.mark.parametrize(("carregamento", "esperado"), [(3, [2]), (7, [])])
def test_o_carregamento_do_painel_conta_dentro_do_intervalo_entre_cliques(settings, carregamento, esperado):
    agora, esperas = [0.0], []
    nav = FakeNavigator({})
    nav._current = {"detail": "descrição"}

    def abrir(js):
        agora[0] += carregamento
        return True

    nav.open_detail = abrir

    @contextmanager
    def session():
        yield nav

    source = BrowserSource(
        ExpandableSite(), settings, session, pause=lambda: None, scroll_pause=lambda: None,
        detail_interval=lambda: 5.0, sleep=esperas.append, monotonic=lambda: agora[0],
    )
    source.enrich([Job(n, f"Vaga {n}", "ACME", f"https://site/job/{n}", "curto", "fake") for n in ("1", "2")])
    assert esperas == esperado


def test_ler_e_gravar_acontecem_dentro_do_intervalo_entre_cliques(settings):
    agora, passos = [0.0], []

    def gastar(segundos):
        agora[0] += segundos

    nav = FakeNavigator({})
    nav._current = {"detail": "descrição"}
    nav.open_detail = lambda js: passos.append(("clique", agora[0])) or True

    @contextmanager
    def session():
        yield nav

    source = BrowserSource(
        ExpandableSite(), settings, session, pause=lambda: None, scroll_pause=lambda: None,
        detail_interval=lambda: 5.0, sleep=gastar, monotonic=lambda: agora[0],
    )
    source.enrich(
        [Job(n, f"Vaga {n}", "ACME", f"https://site/job/{n}", "curto", "fake") for n in ("1", "2")],
        on_job=lambda job: passos.append(("gravou", agora[0])) or gastar(2),
    )
    assert passos == [("clique", 0.0), ("gravou", 0.0), ("clique", 5.0), ("gravou", 5.0)]


def test_a_proxima_pagina_so_abre_depois_do_intervalo_do_ultimo_clique(settings):
    agora, aberturas = [0.0], []

    def gastar(segundos):
        agora[0] += segundos

    nav = FakeNavigator({})
    nav._current = {"detail": "descrição"}
    nav.open = lambda url: aberturas.append(agora[0])
    paginas = [[card("1")], []]
    nav.extract = lambda js: paginas.pop(0)
    nav.open_detail = lambda js: True
    nav.snapshot = lambda: ("https://site/", "", "sem resultados")

    @contextmanager
    def session():
        yield nav

    source = BrowserSource(
        ExpandableSite(), settings, session, pause=lambda: None, scroll_pause=lambda: None,
        detail_interval=lambda: 5.0, sleep=gastar, monotonic=lambda: agora[0],
    )
    source.search_and_enrich(["x"], lambda vagas: vagas)
    assert aberturas == [0.0, 5.0]


def test_cada_pagina_registra_o_tempo_da_busca_e_dos_cards(settings, caplog):
    agora = [0.0]

    def gastar(segundos):
        agora[0] += segundos

    nav = FakeNavigator({})
    abrir = nav.open
    nav.open = lambda url: gastar(5) or abrir(url)
    nav.extract = lambda js: gastar(2) or []
    nav.snapshot = lambda: ("https://site/", "", "sem resultados")

    @contextmanager
    def session():
        yield nav

    source = BrowserSource(
        ExpandableSite(), settings, session, pause=lambda: None, scroll_pause=lambda: None, monotonic=lambda: agora[0]
    )
    with caplog.at_level(logging.INFO):
        source.search(["x"])
    assert "Tempo pagina: fonte=fake termo='x' inicio=0 busca_s=5.0 cards_s=2.0" in caplog.messages
