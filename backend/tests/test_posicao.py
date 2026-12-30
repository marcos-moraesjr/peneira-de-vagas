"""Posição confiável: a retomada usa os termos da execução e refaz os pulados."""
from dataclasses import replace

import pytest

from backend.app import db
from backend.app.errors import DomainError
from backend.app.services import conjuntos, keywords, run_service
from backend.app.sources.errors import SourceBlocked, SourceUnavailable
from backend.tests.browser_fakes import FakeNavigator, card, make_source
from backend.tests.test_run_sequencia import _outro_conjunto
from backend.tests.test_run_service import FakeSource, now


class NavegadorInstavel(FakeNavigator):
    """Página marcada com `erro` falha ao abrir, como um timeout."""

    def open(self, url):
        super().open(url)
        if self._current.get("erro"):
            raise SourceUnavailable("timeout")


def _fonte(settings, paginas, falhas_seguidas=3):
    navegador = replace(settings.navegador, max_falhas_termo_seguidas=falhas_seguidas)
    limites = replace(settings.limites, max_paginas_por_termo=2)
    nav = NavegadorInstavel(paginas)
    return make_source(replace(settings, navegador=navegador, limites=limites), nav)[0], nav


def _url(termo, start=0):
    return f"https://site/?q={termo}&start={start}"


def test_termo_pulado_fica_pendente_na_pagina_em_que_falhou(settings):
    source, _ = _fonte(settings, {_url("a"): {"raw": [card(1)]}, _url("a", 2): {"erro": True}, _url("b"): {"raw": [card(2)]}})
    pulados = {}

    source.search_and_enrich(["a", "b"], lambda jobs: [], pulados=pulados)

    assert pulados == {0: 1}


def test_retomada_refaz_o_pulado_sem_voltar_a_posicao(settings):
    source, nav = _fonte(settings, {_url("a", 2): {"raw": [card(1)]}, _url("c"): {"raw": [card(2)]}})
    pulados, avisos = {0: 1}, []

    source.search_and_enrich(
        ["a", "b", "c"], lambda jobs: [], inicio=(2, 0), on_page=lambda *posicao: avisos.append(posicao), pulados=pulados
    )

    assert nav.opened == [_url("a", 2), _url("c"), _url("c", 2)]
    assert pulados == {}
    assert avisos == [(2, 1), (3, 0)]


def test_pulado_que_falha_de_novo_continua_pendente(settings):
    source, _ = _fonte(settings, {_url("a"): {"erro": True}, _url("b"): {"raw": [card(1)]}})
    pulados = {0: 0}

    source.search_and_enrich(["a", "b"], lambda jobs: [], inicio=(1, 0), pulados=pulados)

    assert pulados == {0: 0}


def test_fonte_que_falha_grava_os_termos_pulados_e_a_retomada_os_refaz(conn, settings):
    for termo in ("a", "b"):
        keywords.add(conn, settings, termo, "busca", now())
    termos, _ = run_service.build_filter(conn, settings)
    paginas = {_url(termo): {"erro": True} for termo in termos}
    source, nav = _fonte(settings, paginas, falhas_seguidas=2)
    run_id = run_service.start_run(conn, settings, [source], now, spawn=lambda fn: fn())
    nav.pages = {_url(termo): {"raw": [card(n)]} for n, termo in enumerate(termos)}
    nav.opened.clear()

    run_service.resume_run(conn, settings, [source], now, run_id, spawn=lambda fn: fn())

    assert [url for url in nav.opened if url.endswith("start=0")] == [_url(termo) for termo in termos]


def test_retomada_usa_os_termos_gravados_na_execucao(conn, settings):
    fonte = FakeSource(error=SourceBlocked("captcha"))
    run_id = run_service.start_run(conn, settings, [fonte], now, spawn=lambda fn: fn())
    originais = fonte.search_calls[0]
    keywords.add(conn, settings, "Termo novo", "busca", now())
    primeiro = keywords.list_all(conn, "busca", conjuntos.active_id(conn))[0]
    keywords.remove(conn, primeiro["id"])
    fonte._error = None

    run_service.resume_run(conn, settings, [fonte], now, run_id, spawn=lambda fn: fn())

    assert fonte.search_calls[1] == originais


def test_retomar_conjunto_excluido_e_recusado(conn, settings):
    ids = [_outro_conjunto(conn, settings, nome, nome.lower()) for nome in ("Soldador", "Pintor")]
    fonte = FakeSource(error=SourceBlocked("captcha"))
    run_id = run_service.start_run(conn, settings, [fonte], now, spawn=lambda fn: fn(), conjunto_ids=ids[1:])
    conjuntos.remove(conn, ids[1])

    with pytest.raises(DomainError, match="excluído"):
        run_service.resume_run(conn, settings, [fonte], now, run_id, spawn=lambda fn: fn())

    assert conn.execute("SELECT status FROM runs WHERE id=?", (run_id,)).fetchone()[0] == "concluida"


def test_migracao_20_cria_as_colunas_de_termos(conn):
    colunas = {
        tabela: [row["name"] for row in conn.execute(f"PRAGMA table_info({tabela})")] for tabela in ("runs", "run_sources")
    }
    assert "termos" in colunas["runs"] and "termos_pulados" in colunas["run_sources"]
    assert db.SCHEMA_VERSION == 23
