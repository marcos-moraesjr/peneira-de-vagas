"""Interromper: fontes param no próximo ponto de checagem, a execução fica retomável e a sequência para."""
from dataclasses import replace

import httpx
import pytest

from backend.app import db
from backend.app.services import conjuntos, keywords, run_service
from backend.app.sources.errors import BrowserClosed, SourceInterrupted
from backend.app.sources.gupy import GupySource
from backend.app.sources.navigator import close_project_tab
from backend.app.sources.parada import Parada
from backend.app.sources.verification import VerificationGate
from backend.tests.browser_fakes import FakeNavigator, card, make_source
from backend.tests.test_run_service import NOW, FakeSource, job, now, run_all, sources_of


def make_parada():
    class NoTimer:
        def __init__(self, seconds, action):
            pass

        def start(self):
            pass

        def cancel(self):
            pass

    return Parada(schedule=NoTimer)


def browser_source(settings, nav, parada):
    source, _, _ = make_source(settings, nav)
    source._parada = parada
    return source


def pages(*termos):
    return {f"https://site/?q={termo}&start=0": {"raw": [card(index)]} for index, termo in enumerate(termos, 1)}


def test_fonte_de_navegador_para_antes_do_proximo_termo_com_a_posicao_salva(settings):
    parada, positions = make_parada(), []
    nav = FakeNavigator(pages("a", "b"))

    def save(termo, pagina):
        positions.append((termo, pagina))
        parada.pedir()

    with pytest.raises(SourceInterrupted):
        browser_source(settings, nav, parada).search_and_enrich(["a", "b"], lambda jobs: [], on_page=save)
    assert positions == [(0, 1)]
    assert not any("q=b" in url for url in nav.opened)


def test_fonte_de_navegador_para_antes_do_proximo_detalhe(settings):
    parada, read = make_parada(), []
    source = browser_source(settings, FakeNavigator({}), parada)

    def stop(vaga):
        read.append(vaga.id)
        parada.pedir()

    with pytest.raises(SourceInterrupted):
        source.enrich([job("1"), job("2")], on_job=stop)
    assert read == ["1"]


def test_gupy_para_antes_do_proximo_termo(settings):
    parada, asked = make_parada(), []

    def respond(request):
        asked.append(request.url.params["jobName"])
        return httpx.Response(200, json={"data": [], "pagination": {"total": 0}})

    client = httpx.Client(transport=httpx.MockTransport(respond))
    source = GupySource(settings, client, parada=parada)
    with pytest.raises(SourceInterrupted):
        source.search_and_enrich(["a", "b"], lambda jobs: [], on_page=lambda termo, pagina: parada.pedir())
    assert asked == ["a"]


def test_fontes_montadas_para_a_execucao_obedecem_a_parada_do_portao(settings):
    from backend.app.sources.registry import build_sources

    parada = make_parada()
    parada.pedir()
    for source in build_sources(settings, VerificationGate(parada)):
        assert source._parada is parada


class StoppingSource(FakeSource):
    """Pede a interrupção no meio da busca, como o clique no botão."""

    def __init__(self, parada, error=SourceInterrupted, name="fake"):
        super().__init__(jobs=[job("1", trecho="engenheiro mecânico")], name=name)
        self.parada, self.error = parada, error

    def search_and_enrich(self, termos, select_jobs, on_job=None, inicio=(0, 0), on_page=None, pulados=None):
        for vaga in select_jobs(self._jobs):
            on_job(vaga)
        on_page(1, 0)
        self.parada.pedir()
        raise self.error("parou")


@pytest.mark.parametrize("error", [SourceInterrupted, BrowserClosed])
def test_execucao_interrompida_guarda_contadores_e_posicao_e_nao_inicia_as_demais(conn, settings, error):
    parada = make_parada()
    settings = replace(settings, navegador=replace(settings.navegador, abas_paralelas=False))
    later = FakeSource(jobs=[job("2")], name="outra")
    run_id = db.create_run(conn, ["fake", "outra"], NOW)
    run_service.execute_run(settings, run_id, [StoppingSource(parada, error), later], now, parada=parada)
    rows = sources_of(conn, run_id)
    assert (rows["fake"]["status"], rows["fake"]["motivo"], rows["fake"]["novas"]) == ("falha", "interrompida", 1)
    assert conn.execute("SELECT termo_pos FROM run_sources WHERE run_id=? AND fonte='fake'", (run_id,)).fetchone()[0] == 1
    assert (rows["outra"]["status"], rows["outra"]["motivo"]) == ("falha", "interrompida")
    assert later.enrich_calls == []
    assert conn.execute("SELECT status FROM runs WHERE id=?", (run_id,)).fetchone()[0] == "concluida"


def two_conjuntos(conn, settings):
    first = conjuntos.active_id(conn)
    second = conjuntos.add(conn, settings, "Tecnologia", NOW)["id"]
    keywords.add(conn, settings, "Python", "busca", NOW)
    conjuntos.activate(conn, first)
    return [first, second]


def total_runs(conn):
    return conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0]


def test_interromper_encerra_a_sequencia(conn, settings):
    parada = make_parada()
    ids = two_conjuntos(conn, settings)
    run_service.start_run(conn, settings, [StoppingSource(parada)], now, lambda fn: fn(), conjunto_ids=ids, parada=parada)
    assert total_runs(conn) == 1


def test_busca_nova_zera_o_pedido_anterior(conn, settings):
    parada = make_parada()
    parada.pedir()
    run_id = db.create_run(conn, ["fake"], NOW)
    db.close_run(conn, run_id, NOW, "x")
    new_id = run_service.start_run(conn, settings, [FakeSource(jobs=[job("1")])], now, lambda fn: fn(), parada=parada)
    assert sources_of(conn, new_id)["fake"]["status"] == "ok"


def test_chrome_fechado_encerra_a_sequencia(conn, settings):
    ids = two_conjuntos(conn, settings)
    source = FakeSource(error=BrowserClosed("fechado"))
    run_service.start_run(conn, settings, [source], now, lambda fn: fn(), conjunto_ids=ids)
    assert total_runs(conn) == 1


class FakeCdp:
    def __init__(self, *tabs):
        self.tabs, self.calls = list(tabs), []

    def get(self, url):
        self.calls.append(("GET", url))
        return httpx.Response(200, json=self.tabs)

    def put(self, url):
        self.calls.append(("PUT", url))


@pytest.mark.parametrize("tabs, opened", [(2, []), (1, [("PUT", "http://127.0.0.1:9222/json/new")])])
def test_fecha_so_a_aba_travada_e_deixa_o_chrome_aberto(tabs, opened):
    client = FakeCdp(*[{"type": "page"}] * tabs)
    close_project_tab("http://127.0.0.1:9222/", "ABC", client)
    assert client.calls[1:] == [*opened, ("GET", "http://127.0.0.1:9222/json/close/ABC")]
