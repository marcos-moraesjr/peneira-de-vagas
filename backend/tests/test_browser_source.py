"""Fluxo de BrowserSource com um navegador simulado (sem Chrome e sem rede)."""
from contextlib import contextmanager
from dataclasses import replace

import pytest

from backend.app.sources.browser import BrowserSource
from backend.app.sources.navigator import PlaywrightNavigator
from backend.app.sources.errors import SourceBlocked, SourceLayoutChanged, SourceUnavailable
from backend.app.sources.types import Job
from backend.tests.browser_fakes import (
    ExpandableSite, FakeNavigator, FakeSite, PanelOnlySite, ProgressivePage, card, make_source,
)


def test_le_paginas_ate_acabar_e_junta_as_vagas(settings):
    nav = FakeNavigator(
        {
            "https://site/?q=x&start=0": {"raw": [card(1), card(2)]},
            "https://site/?q=x&start=2": {"raw": [card(3)]},
            "https://site/?q=x&start=4": {"raw": []},
        }
    )
    source, *_ = make_source(settings, nav)
    assert [j.id for j in source.search(["x"])] == ["1", "2", "3"]


def test_cards_sem_titulo_ainda_nao_renderizados_sao_descartados(settings):
    nav = FakeNavigator({"https://site/?q=x&start=0": {"raw": [card(1), {"id": "2", "title": "", "text": ""}]}})
    source, *_ = make_source(settings, nav)
    assert [j.id for j in source.search(["x"])] == ["1"]


def test_para_quando_a_pagina_so_traz_vagas_repetidas(settings):
    nav = FakeNavigator(
        {
            "https://site/?q=x&start=0": {"raw": [card(1), card(2)]},
            "https://site/?q=x&start=2": {"raw": [card(1), card(2)]},
        }
    )
    source, *_ = make_source(settings, nav)
    assert len(source.search(["x"])) == 2
    assert len(nav.opened) == 2


def test_pagina_so_com_vagas_de_outro_termo_nao_encerra_o_termo(settings):
    nav = FakeNavigator(
        {
            "https://site/?q=a&start=0": {"raw": [card(1), card(2)]},
            "https://site/?q=b&start=0": {"raw": [card(1), card(2)]},
            "https://site/?q=b&start=2": {"raw": [card(3)]},
        }
    )
    source, *_ = make_source(com_paginas(settings, 2), nav)
    assert [j.id for j in source.search(["a", "b"])] == ["1", "2", "3"]


@pytest.mark.parametrize(
    "segunda_pagina, motivo",
    [([], "pagina_vazia"), ([card(1)], "so_repetidas"), ([card(2)], "limite_de_paginas")],
)
def test_loga_os_cards_de_cada_pagina_e_o_motivo_da_parada(settings, caplog, segunda_pagina, motivo):
    nav = FakeNavigator({"https://site/?q=x&start=0": {"raw": [card(1)]}, "https://site/?q=x&start=2": {"raw": segunda_pagina}})
    source, *_ = make_source(com_paginas(settings, 2), nav)

    with caplog.at_level("INFO"):
        source.search(["x"])

    assert "Pagina lida: fonte=fake termo='x' inicio=0 cards=1 novas_no_termo=1 ineditas=1" in caplog.text
    assert f"Termo encerrado: fonte=fake termo='x' motivo={motivo}" in caplog.text


def com_paginas(settings, paginas):
    return replace(settings, limites=replace(settings.limites, max_paginas_por_termo=paginas))


def paginas_do_termo(termo, base, quantas=4):
    return {f"https://site/?q={termo}&start={2 * n}": {"raw": [card(base + 2 * n), card(base + 2 * n + 1)]} for n in range(quantas)}


def test_abre_so_o_numero_de_paginas_configurado(settings):
    nav = FakeNavigator(paginas_do_termo("x", 0))
    source, *_ = make_source(com_paginas(settings, 2), nav)
    assert [j.id for j in source.search(["x"])] == ["0", "1", "2", "3"]
    assert nav.opened == ["https://site/?q=x&start=0", "https://site/?q=x&start=2"]


def test_cada_termo_abre_as_proprias_paginas(settings):
    nav = FakeNavigator(paginas_do_termo("a", 0) | paginas_do_termo("b", 100))
    source, *_ = make_source(com_paginas(settings, 2), nav)
    assert [j.id for j in source.search(["a", "b"])] == ["0", "1", "2", "3", "100", "101", "102", "103"]
    assert len(nav.opened) == 4


def test_vaga_achada_por_dois_termos_aparece_uma_vez(settings):
    nav = FakeNavigator(
        {
            "https://site/?q=a&start=0": {"raw": [card(1), card(2)]},
            "https://site/?q=b&start=0": {"raw": [card(2), card(3)]},
        }
    )
    source, *_ = make_source(com_paginas(settings, 1), nav)
    assert [j.id for j in source.search(["a", "b"])] == ["1", "2", "3"]


def test_site_com_cards_incrementais_le_rolando_e_pausa_a_cada_passo(settings):
    nav = FakeNavigator({"https://site/?q=x&start=0": {"raw": [card(1)]}})
    source, pauses, scroll_pauses = make_source(settings, nav, lazy_cards=True)
    source.search(["x"])
    assert nav.progressive_reads == len(nav.opened) and nav.plain_reads == 0
    assert len(scroll_pauses) == nav.progressive_reads
    assert len(pauses) == len(nav.opened)  # uma pausa humana depois de cada página aberta


def test_site_sem_cards_incrementais_le_de_uma_vez(settings):
    nav = FakeNavigator({"https://site/?q=x&start=0": {"raw": [card(1)]}})
    source, _, scroll_pauses = make_source(settings, nav, lazy_cards=False)
    source.search(["x"])
    assert nav.plain_reads == len(nav.opened) and nav.progressive_reads == 0
    assert scroll_pauses == []


def test_navegador_progressivo_nao_rola_cards_ja_renderizados():
    page = ProgressivePage(["1", "2", "3"], loaded=["1"])
    pauses = []
    navigator = PlaywrightNavigator(page, timeout_ms=1000)

    jobs = navigator.extract_progressive("JS", "li", lambda: pauses.append(1))

    assert [job["id"] for job in jobs] == ["1", "2", "3"]
    assert page.scrolled == ["2", "3"]
    assert len(pauses) == 2


def test_navegador_progressivo_loga_o_tempo_de_rolagem_pausa_e_extracao_por_card(caplog):
    page = ProgressivePage(["1", "2", "3"], loaded=["1"])
    navigator = PlaywrightNavigator(page, timeout_ms=1000, monotonic=iter(range(100)).__next__)

    with caplog.at_level("INFO"):
        navigator.extract_progressive("JS", "li", lambda: None)

    assert "Tempo cards: total=3 rolados=2 rolagem_s=2.0 pausa_s=2.0 extracao_s=3.0 card_max_s=3.0" in caplog.text


def test_cada_palavra_chave_gera_uma_busca(settings):
    nav = FakeNavigator({})
    source, *_ = make_source(settings, nav)
    nav.pages = {
        "https://site/?q=a&start=0": {"raw": [card(1)]},
        "https://site/?q=b&start=0": {"raw": [card(2)]},
    }
    assert [j.id for j in source.search(["a", "b"])] == ["1", "2"]


def test_cada_vaga_guarda_a_palavra_chave_que_a_trouxe_e_repetida_fica_com_a_primeira(settings):
    nav = FakeNavigator({})
    source, *_ = make_source(settings, nav)
    nav.pages = {
        "https://site/?q=a&start=0": {"raw": [card(1)]},
        "https://site/?q=b&start=0": {"raw": [card(1), card(2)]},
    }
    assert [(j.id, j.palavra_chave) for j in source.search(["a", "b"])] == [("1", "a"), ("2", "b")]


def test_busca_abre_o_detalhe_de_cada_pagina_antes_de_continuar_a_paginar(settings):
    nav = FakeNavigator(
        {
            "https://site/?q=x&start=0": {"raw": [card(1)]},
            "https://site/?q=x&start=2": {"raw": []},
        },
        details={"https://site/job/1": {"detail": "descrição completa"}},
    )
    source, *_ = make_source(settings, nav)
    recebidas = []

    source.search_and_enrich(["x"], lambda jobs: jobs, on_job=recebidas.append)

    assert recebidas[0].trecho == "descrição completa"
    assert nav.opened == [
        "https://site/?q=x&start=0",
        "https://site/job/1",
        "https://site/?q=x&start=2",
    ]


def test_busca_comeca_na_posicao_gravada_sem_reabrir_termos_nem_paginas_anteriores(settings):
    nav = FakeNavigator(
        {
            "https://site/?q=b&start=2": {"raw": [card(3)]},
            "https://site/?q=b&start=4": {"raw": []},
        },
        details={"https://site/job/3": {"detail": "descrição"}},
    )
    source, *_ = make_source(settings, nav)

    source.search_and_enrich(["a", "b"], lambda jobs: jobs, inicio=(1, 1))

    assert nav.opened == ["https://site/?q=b&start=2", "https://site/job/3", "https://site/?q=b&start=4"]


def test_busca_avisa_a_proxima_posicao_a_cada_pagina_concluida_depois_dos_detalhes(settings):
    nav = FakeNavigator(
        {
            "https://site/?q=a&start=0": {"raw": [card(1)]},
            "https://site/?q=a&start=2": {"raw": []},
            "https://site/?q=b&start=0": {"raw": [card(2)]},
            "https://site/?q=b&start=2": {"raw": [card(3)]},
            "https://site/?q=b&start=4": {"raw": [card(4)]},
        },
    )
    source, *_ = make_source(settings, nav)
    avisos = []

    source.search_and_enrich(
        ["a", "b"], lambda jobs: jobs, on_page=lambda termo, pagina: avisos.append((termo, pagina, len(nav.opened)))
    )

    # página 0 de "a" (+ detalhe), "a" acaba na página vazia; "b" lê as 3 páginas permitidas e passa do último termo
    assert [(termo, pagina) for termo, pagina, _ in avisos] == [(0, 1), (1, 0), (1, 1), (1, 2), (2, 0)]
    assert avisos[0][2] == 2  # aviso só depois de abrir o detalhe da vaga 1


def with_localidades(settings, localidades):
    busca = settings.busca.__class__(**{**settings.busca.__dict__, "localidades": localidades})
    return settings.__class__(**{**settings.__dict__, "busca": busca})


def test_localidades_da_config_nao_multiplicam_as_buscas(settings):
    nav = FakeNavigator({"https://site/?q=a&start=0": {"raw": [card(1)]}, "https://site/?q=b&start=0": {"raw": [card(2)]}})
    source, *_ = make_source(with_localidades(settings, ["SP", "Minas Gerais"]), nav)
    assert [j.id for j in source.search(["a", "b"])] == ["1", "2"]
    assert [url for url in nav.opened if "start=0" in url] == ["https://site/?q=a&start=0", "https://site/?q=b&start=0"]


@pytest.mark.parametrize("pagina,motivo", [({"url": "https://site/login"}, "login"), ({"title": "Just a moment..."}, "cloudflare")])
def test_bloqueio_interrompe_a_fonte_com_o_motivo(settings, pagina, motivo):
    nav = FakeNavigator({"https://site/?q=x&start=0": pagina})
    source, *_ = make_source(settings, nav)
    with pytest.raises(SourceBlocked) as erro:
        source.search(["x"])
    assert erro.value.motivo == motivo


def test_pagina_sem_cards_e_sem_marcador_de_vazio_e_mudanca_de_layout(settings):
    nav = FakeNavigator({"https://site/?q=x&start=0": {"raw": [], "text": "conteúdo qualquer"}})
    source, *_ = make_source(settings, nav)
    with pytest.raises(SourceLayoutChanged, match="seletor"):
        source.search(["x"])


def test_pagina_com_marcador_de_vazio_devolve_lista_vazia(settings):
    nav = FakeNavigator({"https://site/?q=x&start=0": {"raw": [], "text": "sem resultados"}})
    source, *_ = make_source(settings, nav)
    assert source.search(["x"]) == []


def test_enrich_substitui_o_trecho_pela_descricao_completa(settings):
    job = Job("1", "Vaga 1", "ACME", "https://site/job/1", "curto", "fake")
    nav = FakeNavigator({}, details={"https://site/job/1": {"detail": "descrição completa"}})
    source, pauses, _ = make_source(settings, nav)
    assert source.enrich([job])[0].trecho == "descrição completa"
    assert pauses


def test_enrich_expande_o_detalhe_antes_de_ler_o_texto(settings):
    job = Job("1", "Vaga 1", "ACME", "https://site/job/1", "curto", "fake")
    nav = FakeNavigator({}, details={"https://site/job/1": {"detail": "descriÃ§Ã£o completa"}})

    @contextmanager
    def session():
        yield nav

    source = BrowserSource(ExpandableSite(), settings, session, lambda: None, lambda: None)
    source.enrich([job])

    assert nav.opened_details == ['OPEN "1"']
    assert nav.expanded == ["EXPAND"]


def test_fonte_de_painel_sem_fallback_nao_abre_a_url_individual(settings):
    job = Job("1", "Vaga 1", "ACME", "https://site/job/1", "curto", "fake")
    nav = FakeNavigator({}, details={job.link: {"detail": "não deve abrir"}})
    nav.open_detail = lambda js: False

    @contextmanager
    def session():
        yield nav

    source = BrowserSource(PanelOnlySite(), settings, session, pause=lambda: None, scroll_pause=lambda: None, sleep=lambda s: None)
    with pytest.raises(SourceLayoutChanged, match="painel"):
        source.enrich([job])
    assert nav.opened == []


def test_painel_e_tentado_ate_o_limite_configurado_antes_da_falha(settings):
    job = Job("1", "Vaga 1", "ACME", "https://site/job/1", "curto", "fake")
    nav = FakeNavigator({})
    attempts = []
    nav.open_detail = lambda js: attempts.append(js) and False

    @contextmanager
    def session():
        yield nav

    pauses = []
    source = BrowserSource(
        PanelOnlySite(), settings, session, pause=lambda: None, scroll_pause=lambda: pauses.append(1), sleep=lambda s: None
    )
    with pytest.raises(SourceLayoutChanged, match="3 tentativa"):
        source.enrich([job])
    assert len(attempts) == settings.navegador.max_tentativas_painel == 3


def test_tentativas_do_painel_esperam_o_intervalo_configurado_entre_si(settings):
    job = Job("1", "Vaga 1", "ACME", "https://site/job/1", "curto", "fake")
    nav = FakeNavigator({})
    nav.open_detail = lambda js: False

    @contextmanager
    def session():
        yield nav

    esperas = []
    source = BrowserSource(
        PanelOnlySite(), settings, session, pause=lambda: None, scroll_pause=lambda: None, sleep=esperas.append
    )
    with pytest.raises(SourceLayoutChanged):
        source.enrich([job])
    assert settings.navegador.intervalo_tentativa_painel_s == 15
    assert esperas == [15, 15]  # entre 3 tentativas há 2 intervalos; nenhum depois da última


def test_cada_painel_aberto_espera_a_pausa_de_detalhe_e_nao_a_de_rolagem(settings):
    nav = FakeNavigator({})
    nav._current = {"detail": "descrição"}

    @contextmanager
    def session():
        yield nav

    detail_pauses, scroll_pauses = [], []
    source = BrowserSource(
        PanelOnlySite(), settings, session, pause=lambda: None,
        scroll_pause=lambda: scroll_pauses.append(1), detail_interval=lambda: detail_pauses.append(1) or 0.0,
    )
    source.enrich([Job(i, f"Vaga {i}", "ACME", f"https://site/job/{i}", "curto", "fake") for i in ("1", "2", "3")])
    assert len(detail_pauses) == 3
    assert scroll_pauses == []


def test_enrich_entrega_cada_vaga_ao_callback_assim_que_o_detalhe_e_lido(settings):
    um = Job("1", "Vaga 1", "ACME", "https://site/job/1", "curto", "fake")
    dois = Job("2", "Vaga 2", "ACME", "https://site/job/2", "curto", "fake")
    nav = FakeNavigator({}, details={
        "https://site/job/1": {"detail": "descrição 1"},
        "https://site/job/2": {"url": "https://site/login"},
    })
    source, *_ = make_source(settings, nav)
    entregues = []
    with pytest.raises(SourceBlocked):
        source.enrich([um, dois], on_job=entregues.append)
    assert [(j.id, j.trecho) for j in entregues] == [("1", "descrição 1")]


def test_enrich_mantem_a_vaga_quando_nao_acha_a_descricao(settings):
    job = Job("1", "Vaga 1", "ACME", "https://site/job/1", "curto", "fake")
    source, *_ = make_source(settings, FakeNavigator({}, details={"https://site/job/1": {"detail": ""}}))
    assert source.enrich([job])[0].trecho == "curto"


def test_enrich_trunca_a_descricao_no_limite_da_config(settings):
    job = Job("1", "Vaga 1", "ACME", "https://site/job/1", "curto", "fake")
    longa = "a" * (settings.filtro.trecho_max_chars + 50)
    nav = FakeNavigator({}, details={"https://site/job/1": {"detail": longa}})
    source, *_ = make_source(settings, nav)
    assert len(source.enrich([job])[0].trecho) == settings.filtro.trecho_max_chars


def test_enrich_sem_vagas_nao_abre_o_navegador(settings):
    abriu = []

    @contextmanager
    def session():
        abriu.append(1)
        yield FakeNavigator({})

    source = BrowserSource(FakeSite(), settings, session, pause=lambda: None, scroll_pause=lambda: None)
    assert source.enrich([]) == []
    assert abriu == []


def test_enrich_com_bloqueio_na_pagina_de_detalhe_interrompe_a_fonte(settings):
    job = Job("1", "Vaga 1", "ACME", "https://site/job/1", "curto", "fake")
    nav = FakeNavigator({}, details={"https://site/job/1": {"url": "https://site/login"}})
    source, *_ = make_source(settings, nav)
    with pytest.raises(SourceBlocked):
        source.enrich([job])


def test_falha_ao_abrir_o_navegador_propaga_cdp_indisponivel(settings):
    @contextmanager
    def session():
        raise SourceUnavailable("Chrome dedicado não encontrado", motivo="cdp_indisponivel")
        yield

    source = BrowserSource(FakeSite(), settings, session, pause=lambda: None, scroll_pause=lambda: None)
    with pytest.raises(SourceUnavailable) as erro:
        source.search(["x"])
    assert erro.value.motivo == "cdp_indisponivel"


class FakeGate:
    """Simula o usuário: ao esperar, 'conclui a verificação' trocando a página bloqueada pela real."""

    def __init__(self, nav, url, liberada, confirma=True):
        self.nav, self.url, self.liberada, self.confirma = nav, url, liberada, confirma
        self.calls = []

    def wait(self, fonte, timeout_s):
        self.calls.append((fonte, timeout_s))
        if self.confirma:
            self.nav.pages[self.url] = self.liberada
        return self.confirma

    def check(self):
        pass


def make_source_with_gate(settings, nav, gate):
    @contextmanager
    def session():
        yield nav

    return BrowserSource(FakeSite(), settings, session, pause=lambda: None, scroll_pause=lambda: None, gate=gate)


def test_bloqueio_com_confirmacao_retoma_a_busca_de_onde_parou(settings):
    bloqueada = {"url": "https://site/login", "raw": []}
    nav = FakeNavigator(
        {
            "https://site/?q=x&start=0": {"raw": [card(1), card(2)]},
            "https://site/?q=x&start=2": bloqueada,
            "https://site/?q=x&start=4": {"raw": []},
        }
    )
    gate = FakeGate(nav, "https://site/?q=x&start=2", {"raw": [card(3)]})
    source = make_source_with_gate(settings, nav, gate)
    assert [j.id for j in source.search(["x"])] == ["1", "2", "3"]
    assert nav.opened.count("https://site/?q=x&start=0") == 1  # não recomeçou da primeira página
    assert nav.opened.count("https://site/?q=x&start=2") == 2  # reabriu só a página que bloqueou
    assert gate.calls == [("fake", settings.navegador.espera_verificacao_s)]


def test_bloqueio_sem_confirmacao_dentro_do_prazo_interrompe_a_fonte(settings):
    nav = FakeNavigator({"https://site/?q=x&start=0": {"url": "https://site/login", "raw": []}})
    gate = FakeGate(nav, "https://site/?q=x&start=0", {"raw": []}, confirma=False)
    source = make_source_with_gate(settings, nav, gate)
    with pytest.raises(SourceBlocked):
        source.search(["x"])


def test_bloqueio_que_continua_apos_a_confirmacao_volta_a_esperar(settings):
    nav = FakeNavigator({"https://site/?q=x&start=0": {"url": "https://site/login", "raw": []}})
    gate = FakeGate(nav, "https://site/?q=x&start=0", {"url": "https://site/login", "raw": []}, confirma=False)
    respostas = iter([True, False])
    gate.wait = lambda fonte, timeout_s: next(respostas)
    source = make_source_with_gate(settings, nav, gate)
    with pytest.raises(SourceBlocked):
        source.search(["x"])
    assert nav.opened.count("https://site/?q=x&start=0") == 2
