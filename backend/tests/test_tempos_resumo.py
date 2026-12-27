"""Resumo dos tempos por etapa de uma execução: agregados e rota."""
from dataclasses import replace

import pytest

from backend.app import db
from backend.app.services import tempos
from backend.app.sources.cronometro import Tempo
from backend.tests.api_support import NOW, StubSource, make_client


def nova_execucao(conn):
    return conn.execute("INSERT INTO runs (inicio, status) VALUES (?, 'concluida')", (NOW,)).lastrowid


def passo(etapa, inicio, duracao, vaga=None, resultado="ok"):
    return Tempo(etapa, vaga, inicio, duracao, resultado)


def resumo(conn, run_id=None):
    return tempos.resumo(conn, run_id, meta_mediana_s=5, meta_p90_s=7)


def test_mediana_e_p90_somam_as_etapas_de_cada_vaga_aberta(conn):
    run_id = nova_execucao(conn)
    lidas = [passo("ler_descricao", n * 10_000, n * 1000, str(n)) for n in range(1, 11)]
    lidas.append(passo("filtrar_gravar", 200_000, 500, "1"))
    lidas.append(passo("filtrar_gravar", 201_000, 0, "so_em_cache"))
    tempos.gravar(conn, run_id, "linkedin", lidas)

    fonte = resumo(conn, run_id)["fontes"][0]

    assert (fonte["vagas"], fonte["mediana_ms"], fonte["p90_ms"]) == (10, 5500, 9000)
    assert (fonte["mediana_na_meta"], fonte["p90_na_meta"]) == (False, False)
    assert [v["id_da_vaga"] for v in fonte["vaga_a_vaga"]][:3] == ["1", "2", "3"]
    assert fonte["vaga_a_vaga"][0] == {"id_da_vaga": "1", "total_ms": 1500, "falhou": False}


def test_fonte_sem_vaga_aberta_nao_tem_mediana_nem_meta(conn):
    run_id = nova_execucao(conn)
    tempos.gravar(conn, run_id, "gupy", [passo("requisicao", 0, 800), passo("filtrar_gravar", 800, 5, "1")])

    fonte = resumo(conn, run_id)["fontes"][0]

    assert (fonte["vagas"], fonte["mediana_ms"], fonte["p90_ms"]) == (0, None, None)
    assert (fonte["mediana_na_meta"], fonte["p90_na_meta"]) == (None, None)


def test_categorias_separam_site_ritmo_processamento_e_falha(conn):
    run_id = nova_execucao(conn)
    tempos.gravar(conn, run_id, "indeed", [
        passo("conexao", 0, 1), passo("abrir_busca", 1, 2), passo("pausa_pagina", 3, 4),
        passo("ler_cards", 7, 8), passo("abrir_painel", 15, 16, "1", "nova_tentativa"),
        passo("espera_retentativa", 31, 32, "1"), passo("abrir_painel", 63, 64, "1"),
        passo("pausa_ritmo", 127, 128, "1"), passo("ler_data", 255, 256, "1", "falha"),
    ])

    fonte = resumo(conn, run_id)["fontes"][0]

    assert fonte["categorias"] == {"espera_site": 67, "pausa_ritmo": 132, "processamento": 8, "falha": 304}
    assert fonte["vaga_a_vaga"][0]["falhou"] is True


def test_etapas_vem_da_maior_para_a_menor_com_mediana_e_total(conn):
    run_id = nova_execucao(conn)
    tempos.gravar(conn, run_id, "linkedin", [
        passo("ler_data", 0, 10, "1"), passo("abrir_painel", 10, 100, "1"), passo("abrir_painel", 110, 300, "2"),
    ])

    assert resumo(conn, run_id)["fontes"][0]["etapas"] == [
        {"etapa": "abrir_painel", "vezes": 2, "mediana_ms": 200, "total_ms": 400},
        {"etapa": "ler_data", "vezes": 1, "mediana_ms": 10, "total_ms": 10},
    ]


def test_as_dez_mais_lentas_trazem_as_etapas(conn):
    run_id = nova_execucao(conn)
    tempos.gravar(conn, run_id, "linkedin", [passo("ler_descricao", n, n, str(n)) for n in range(1, 13)])

    lentas = resumo(conn, run_id)["fontes"][0]["mais_lentas"]

    assert [v["id_da_vaga"] for v in lentas] == [str(n) for n in range(12, 2, -1)]
    assert lentas[0]["etapas"] == [{"etapa": "ler_descricao", "duracao_ms": 12, "resultado": "ok"}]


def test_duracao_total_soma_os_trechos_da_execucao_retomada(conn):
    run_id = nova_execucao(conn)
    tempos.gravar(conn, run_id, "linkedin", [passo("conexao", 0, 100), passo("ler_cards", 900, 100)])
    tempos.gravar(conn, run_id, "linkedin", [passo("conexao", 0, 50), passo("ler_cards", 200, 50)])

    assert resumo(conn, run_id)["fontes"][0]["duracao_ms"] == 1250


def test_sem_execucao_escolhida_usa_a_ultima_que_tem_tempos(conn):
    assert resumo(conn)["run_id"] is None and resumo(conn)["fontes"] == []
    medida = nova_execucao(conn)
    tempos.gravar(conn, medida, "linkedin", [passo("conexao", 0, 1)])
    nova_execucao(conn)

    assert resumo(conn)["run_id"] == medida


@pytest.fixture
def client(settings):
    api = replace(settings.api, meta_mediana_s=2, meta_p90_s=3)
    with make_client(replace(settings, api=api), [StubSource()]) as test_client:
        conn = db.connect(settings.geral.db_path)
        run_id = nova_execucao(conn)
        tempos.gravar(conn, run_id, "linkedin", [passo("ler_descricao", 0, 2500, "1")])
        conn.commit()
        conn.close()
        yield test_client, run_id


def test_rota_devolve_o_resumo_com_as_metas_do_config(client):
    test_client, run_id = client

    corpo = test_client.get("/api/estatisticas/tempos", params={"run_id": run_id}).json()

    assert (corpo["run_id"], corpo["meta_mediana_ms"], corpo["meta_p90_ms"]) == (run_id, 2000, 3000)
    assert (corpo["fontes"][0]["mediana_na_meta"], corpo["fontes"][0]["p90_na_meta"]) == (False, True)


def test_rota_de_execucao_inexistente_da_404(client):
    assert client[0].get("/api/estatisticas/tempos", params={"run_id": 999}).status_code == 404
