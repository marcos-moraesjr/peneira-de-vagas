"""Tempos por etapa registrados pelas fontes, com relógio, navegador e API simulados."""
from contextlib import contextmanager

import httpx
import pytest

from backend.app.sources.browser import BrowserSource
from backend.app.sources.errors import SourceLayoutChanged, SourceUnavailable
from backend.app.sources.gupy import GupySource
from backend.app.sources.types import Job
from backend.tests.browser_fakes import ExpandableSite, FakeNavigator, PanelOnlySite, card


class Relogio:
    def __init__(self):
        self.agora = 0.0

    def __call__(self):
        return self.agora

    def gastar(self, segundos):
        self.agora += segundos


def fonte_cronometrada(settings, nav, relogio, site, **extras):
    @contextmanager
    def session():
        relogio.gastar(1)
        yield nav

    extras.setdefault("pause", lambda: relogio.gastar(2))
    return BrowserSource(
        site, settings, session, scroll_pause=lambda: None, sleep=relogio.gastar, monotonic=relogio, **extras
    )


def resumo(tempos):
    return [(t.etapa, t.id_da_vaga, t.inicio_ms, t.duracao_ms, t.resultado) for t in tempos]


def test_vaga_aberta_no_painel_registra_cada_etapa_em_milissegundos(settings):
    relogio = Relogio()
    nav = FakeNavigator({})
    nav._current = {"detail": "descrição"}
    nav.open_detail = lambda js: relogio.gastar(3) or True
    source = fonte_cronometrada(settings, nav, relogio, ExpandableSite(), detail_interval=lambda: 5.0)
    source.cronometro.iniciar()
    source.enrich([Job(n, f"Vaga {n}", "ACME", f"https://site/job/{n}", "curto", "fake") for n in ("1", "2")])
    assert resumo(source.cronometro.drenar()) == [
        ("conexao", None, 0, 1000, "ok"),
        ("abrir_painel", "1", 1000, 3000, "ok"),
        ("ler_descricao", "1", 4000, 0, "ok"),
        ("pausa_ritmo", "1", 4000, 2000, "ok"),
        ("abrir_painel", "2", 6000, 3000, "ok"),
        ("ler_descricao", "2", 9000, 0, "ok"),
    ]
    assert source.cronometro.drenar() == []


def test_painel_que_nao_abre_registra_nova_tentativa_espera_e_falha(settings):
    relogio = Relogio()
    nav = FakeNavigator({})
    nav.open_detail = lambda js: relogio.gastar(3) or False
    source = fonte_cronometrada(settings, nav, relogio, PanelOnlySite())
    with pytest.raises(SourceLayoutChanged):
        source.enrich([Job("1", "Vaga 1", "ACME", "https://site/job/1", "curto", "fake")])
    tentativas = settings.navegador.max_tentativas_painel
    etapas = [(t.etapa, t.resultado) for t in source.cronometro.drenar() if t.id_da_vaga == "1"]
    intermediarias = [("abrir_painel", "nova_tentativa"), ("espera_retentativa", "ok")] * (tentativas - 1)
    assert etapas == intermediarias + [("abrir_painel", "falha")]


def test_pagina_de_busca_registra_abertura_pausa_e_leitura_dos_cards(settings):
    relogio = Relogio()
    nav = FakeNavigator({})
    abrir = nav.open
    nav.open = lambda url: relogio.gastar(5) or abrir(url)
    nav.extract = lambda js: relogio.gastar(4) or []
    nav.snapshot = lambda: ("https://site/", "", "sem resultados")
    source = fonte_cronometrada(settings, nav, relogio, ExpandableSite())
    source.search(["x"])
    assert resumo(source.cronometro.drenar())[1:] == [
        ("abrir_busca", None, 1000, 5000, "ok"),
        ("pausa_pagina", None, 6000, 2000, "ok"),
        ("ler_cards", None, 8000, 4000, "ok"),
    ]


def test_vaga_aberta_pelo_link_conta_como_abrir_painel_e_a_data_como_ler_data(settings):
    relogio = Relogio()
    site = ExpandableSite()
    site.open_detail_js = None
    site.published_selectors = ["#when"]
    site.parse_published = lambda text, now: "2026-10-14"
    nav = FakeNavigator({}, details={"https://site/job/1": card(1)})
    source = fonte_cronometrada(settings, nav, relogio, site)
    source.enrich([Job("1", "Vaga 1", "ACME", "https://site/job/1", "curto", "fake")])
    etapas = [(t.etapa, t.id_da_vaga) for t in source.cronometro.drenar()]
    assert etapas[1:] == [("abrir_painel", "1"), ("pausa_pagina", "1"), ("ler_descricao", "1"), ("ler_data", "1")]


def test_conexao_que_falha_e_registrada_como_falha(settings):
    @contextmanager
    def session():
        raise SourceLayoutChanged("sem Chrome")
        yield

    source = BrowserSource(ExpandableSite(), settings, session, pause=lambda: None, scroll_pause=lambda: None)
    with pytest.raises(SourceLayoutChanged):
        source.search(["x"])
    assert [(t.etapa, t.resultado) for t in source.cronometro.drenar()] == [("conexao", "falha")]


def test_cada_requisicao_da_gupy_e_cronometrada_inclusive_a_que_falha(settings):
    relogio = Relogio()
    respostas = iter([200, 500])

    def handler(request):
        relogio.gastar(2)
        return httpx.Response(next(respostas), json={"data": [], "pagination": {"total": 0}})

    source = GupySource(settings, client=httpx.Client(transport=httpx.MockTransport(handler)), monotonic=relogio)
    with pytest.raises(SourceUnavailable):
        source.search(["x", "y"])
    assert resumo(source.cronometro.drenar()) == [
        ("requisicao", None, 0, 2000, "ok"),
        ("requisicao", None, 2000, 2000, "falha"),
    ]
