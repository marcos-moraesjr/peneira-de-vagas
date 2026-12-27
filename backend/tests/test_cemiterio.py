from dataclasses import replace

from backend.app import db
from backend.app.services import keywords, run_service
from backend.app.sources.errors import SourceRateLimited
from backend.app.sources.types import Job

NOW = "2026-10-14T12:00:00+00:00"


def vaga(id_da_vaga, titulo="Engenheiro Mecânico", trecho="", localidade=""):
    return Job(id=id_da_vaga, titulo=titulo, empresa=f"E{id_da_vaga}", link="https://x", trecho=trecho, fonte="linkedin", localidade=localidade)


class FontePaginada:
    """Entrega as páginas pela triagem e devolve cada detalhe lido; `detalhes` troca o trecho do card."""

    def __init__(self, *paginas, detalhes=None, falha=None, name="linkedin"):
        self.name = name
        self._paginas = paginas
        self._detalhes = detalhes or {}
        self._falha = falha

    def search_and_enrich(self, termos, select_jobs, on_job=None, inicio=(0, 0), on_page=None, pulados=None):
        lidas = []
        for pagina in self._paginas:
            lidas += pagina
            for job in select_jobs(pagina):
                on_job(replace(job, trecho=self._detalhes.get(job.id, job.trecho)))
        if self._falha:
            raise self._falha
        return lidas


def rodar(conn, settings, fonte):
    run_id = db.create_run(conn, [fonte.name], NOW)
    run_service.execute_run(settings, run_id, [fonte], lambda: NOW)
    return run_id


def contadores(conn, run_id):
    return dict(conn.execute("SELECT * FROM run_sources WHERE run_id=?", (run_id,)).fetchone())


def cemiterio(conn):
    return {row["id_da_vaga"]: dict(row) for row in conn.execute("SELECT * FROM descartadas")}


def preparar(conn, settings):
    for tabela in ("keywords",):
        conn.execute(f"DELETE FROM {tabela}")
    for termo, tipo in (("mecanico", "busca"), ("junior", "exclusao")):
        keywords.add(conn, settings, termo, tipo, NOW)


def test_esquema_tem_cemiterio_e_execucao_nova_nasce_com_contadores_zerados(conn):
    run_id = db.create_run(conn, ["linkedin"], NOW)

    linha = contadores(conn, run_id)

    nomes = ("abertas", "ja_conhecidas", "excluidas_palavra", "excluidas_local", "excluidas_modalidade", "abaixo_pontos")
    assert [linha[nome] for nome in nomes] == [0] * 6
    assert conn.execute("SELECT duplicadas FROM runs WHERE id=?", (run_id,)).fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM descartadas").fetchone()[0] == 0
    assert "resgatada" in [c["name"] for c in conn.execute("PRAGMA table_info(jobs)")]


def test_barrada_por_palavra_vai_ao_cemiterio_com_pontos_na_lista_e_no_detalhe(conn, settings):
    preparar(conn, settings)
    fonte = FontePaginada([vaga("card", "Mecânico Júnior"), vaga("detalhe")], detalhes={"detalhe": "mecanico junior"})

    run_id = rodar(conn, settings, fonte)

    mortas = cemiterio(conn)
    assert (mortas["card"]["pontos"], mortas["card"]["parcial"], mortas["card"]["termos_exclusao"]) == (3, 1, "junior")
    assert (mortas["detalhe"]["pontos"], mortas["detalhe"]["parcial"], mortas["detalhe"]["run_id"]) == (4, 0, run_id)


def test_contadores_separam_os_motivos_de_descarte_e_contam_paginas_abertas(conn, settings):
    preparar(conn, settings)
    settings = replace(settings, busca=replace(settings.busca, localidades=["Pernambuco"]))
    pagina = [vaga("ok"), vaga("palavra", "Mecânico Júnior"), vaga("local", localidade="Curitiba, PR"), vaga("fraca", "Pintor")]

    run_id = rodar(conn, settings, FontePaginada(pagina))
    linha = contadores(conn, run_id)

    assert (linha["lidas"], linha["abertas"], linha["aprovadas"], linha["novas"]) == (4, 2, 1, 1)
    assert (linha["excluidas_palavra"], linha["excluidas_local"], linha["abaixo_pontos"], linha["ja_conhecidas"]) == (1, 1, 1, 0)


def test_vaga_ja_gravada_conta_como_conhecida_e_nao_volta_ao_cemiterio(conn, settings):
    preparar(conn, settings)
    rodar(conn, settings, FontePaginada([vaga("1")]))

    run_id = rodar(conn, settings, FontePaginada([vaga("1", "Mecânico Júnior")]))
    linha = contadores(conn, run_id)

    assert (linha["ja_conhecidas"], linha["excluidas_palavra"], linha["aprovadas"], linha["abertas"]) == (1, 0, 1, 0)
    assert cemiterio(conn) == {}


def test_gupy_nao_abre_paginas(conn, settings):
    preparar(conn, settings)

    run_id = rodar(conn, settings, FontePaginada([vaga("1")], name="gupy"))

    assert contadores(conn, run_id)["abertas"] == 0


def test_contadores_ficam_gravados_quando_a_fonte_falha_e_somam_na_retomada(conn, settings):
    preparar(conn, settings)
    run_id = rodar(conn, settings, FontePaginada([vaga("p1", "Mecânico Júnior")], falha=SourceRateLimited("429")))
    assert contadores(conn, run_id)["excluidas_palavra"] == 1

    db.reopen_run(conn, run_id, ["linkedin"])
    run_service.execute_run(settings, run_id, [FontePaginada([vaga("p2", "Mecânico Júnior")])], lambda: NOW)

    assert contadores(conn, run_id)["excluidas_palavra"] == 2


def test_duplicadas_marcadas_ao_fim_ficam_na_execucao(conn, settings):
    preparar(conn, settings)
    gemea = replace(vaga("2"), empresa="E1")

    run_id = rodar(conn, settings, FontePaginada([vaga("1"), gemea]))

    assert conn.execute("SELECT duplicadas FROM runs WHERE id=?", (run_id,)).fetchone()[0] == 1
