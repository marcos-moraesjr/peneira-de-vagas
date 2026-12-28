"""Cache das descrições lidas no detalhe: a vaga já lida é reavaliada sem reabrir a página."""
from dataclasses import replace

from backend.app.services import keywords
from backend.tests.test_run_service import NOW, FakeSource, job, run_all, sources_of


def test_vaga_reprovada_no_detalhe_nao_e_reaberta_na_execucao_seguinte(conn, settings):
    fonte = FakeSource(jobs=[job("1", titulo="Pintor")], enriched_trecho="descrição completa sem nada da busca")
    run_all(conn, settings, [fonte])
    fonte.enrich_calls.clear()
    run_id = run_all(conn, settings, [fonte])
    assert fonte.enrich_calls == [[]]
    linha = sources_of(conn, run_id)["fake"]
    assert (linha["abertas"], linha["abaixo_pontos"]) == (0, 1)


def test_vaga_sem_descricao_lida_e_reaberta(conn, settings):
    fonte = FakeSource(jobs=[job("1", titulo="Pintor", trecho="texto do card")])
    run_all(conn, settings, [fonte])
    fonte.enrich_calls.clear()
    run_all(conn, settings, [fonte])
    assert fonte.enrich_calls == [["1"]]


def test_palavras_novas_aprovam_a_vaga_ja_lida_sem_reabrir(conn, settings):
    fonte = FakeSource(jobs=[job("1", titulo="Pintor")], enriched_trecho="pintura industrial de estruturas")
    run_all(conn, settings, [fonte])
    keywords.add(conn, settings, "Pintor", "busca", NOW)
    fonte.enrich_calls.clear()
    run_id = run_all(conn, replace(settings, filtro=replace(settings.filtro, min_score=1)), [fonte])
    assert fonte.enrich_calls == [[]]
    assert sources_of(conn, run_id)["fake"]["novas"] == 1
    assert conn.execute("SELECT trecho FROM jobs").fetchone()[0] == "pintura industrial de estruturas"


def test_descricao_mais_antiga_que_o_prazo_e_apagada_e_a_vaga_reaberta(conn, settings):
    fonte = FakeSource(jobs=[job("1", titulo="Pintor")], enriched_trecho="descrição completa")
    run_all(conn, settings, [fonte])
    conn.execute("UPDATE lidas_detalhe SET lida_em='2026-09-01T00:00:00+00:00'")
    conn.commit()
    fonte.enrich_calls.clear()
    run_all(conn, settings, [fonte])
    assert fonte.enrich_calls == [["1"]]


def test_loga_o_destino_das_vagas_de_cada_pagina(conn, settings, caplog):
    fonte = FakeSource(jobs=[job("1", titulo="Pintor")], enriched_trecho="descrição completa sem nada da busca")
    run_all(conn, settings, [fonte])

    with caplog.at_level("INFO"):
        run_all(conn, settings, [fonte])

    assert "Triagem da pagina: fonte=fake vagas=1 conhecidas=0 descartadas=0 do_cache=1 a_abrir=0" in caplog.text
