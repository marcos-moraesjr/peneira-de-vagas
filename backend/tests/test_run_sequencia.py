"""Execução: sequência de conjuntos, retomada e encerramento em caso de erro."""

import pytest

from backend.app import db
from backend.app.errors import Conflict, DomainError, NotFound
from backend.app.services import conjuntos, keywords, run_service
from backend.app.sources.errors import SourceBlocked, SourceEmpty, SourceRateLimited
from backend.tests.test_run_service import (
    FakeSource, NOW, com_busca, com_pontuacao, ids_gravados, job, now, run_all, sources_of, vaga,
)


def test_vaga_reprovada_so_depois_do_detalhe_tem_a_pagina_aberta_mas_nao_e_gravada(conn, settings):
    fonte = FakeSource(jobs=[job("1", titulo="Projetista")], enriched_trecho="nada relevante")
    run_id = run_all(conn, com_pontuacao(settings, 1), [fonte])
    assert fonte.enrich_calls == [["1"]]
    assert ids_gravados(conn) == []
    linha = sources_of(conn, run_id)["fake"]
    assert (linha["lidas"], linha["aprovadas"], linha["novas"]) == (1, 0, 0)


def test_exclusao_no_card_evita_abrir_o_detalhe(conn, settings):
    keywords.add(conn, settings, "estágio", "exclusao", NOW)
    fonte = FakeSource(jobs=[job("1", titulo="Estágio em Engenharia Mecânica")])
    run_all(conn, com_pontuacao(settings, 1), [fonte])
    assert fonte.enrich_calls == [[]]


def test_localidade_fora_da_config_evita_abrir_o_detalhe(conn, settings):
    fonte = FakeSource(jobs=[vaga("1", "Campinas, SP"), vaga("2", "Recife, PE")])
    run_all(conn, com_busca(com_pontuacao(settings, 1), localidades=["Campinas, SP"]), [fonte])
    assert fonte.enrich_calls == [["1"]]


def test_vagas_ficam_atreladas_ao_conjunto_ativo_na_hora_da_busca(conn, settings):
    run_all(conn, settings, [FakeSource(jobs=[job("1")])])
    assert [row["conjunto_id"] for row in conn.execute("SELECT conjunto_id FROM jobs")] == [conjuntos.active_id(conn)]


def test_mesma_vaga_em_outro_conjunto_e_gravada_de_novo_e_o_detalhe_e_aberto(conn, settings):
    primeiro = conjuntos.active_id(conn)
    run_all(conn, settings, [FakeSource(jobs=[job("1")])])
    segundo = conjuntos.add(conn, settings, "Tecnologia", NOW)["id"]
    keywords.add(conn, settings, "Engenheiro Mecânico", "busca", NOW)
    fonte = FakeSource(jobs=[job("1")])
    run_id = run_all(conn, settings, [fonte])
    assert fonte.enrich_calls == [["1"]]
    assert sources_of(conn, run_id)["fake"]["novas"] == 1
    assert sorted(row["conjunto_id"] for row in conn.execute("SELECT conjunto_id FROM jobs")) == [primeiro, segundo]
    fonte = FakeSource(jobs=[job("1")])
    run_all(conn, settings, [fonte])
    assert fonte.enrich_calls == [[]]


def test_limitacao_de_taxa_marca_falha_mas_preserva_o_que_ja_foi_lido(conn, settings):
    class LimitadaNaSegundaPagina(FakeSource):
        def search_and_enrich(self, termos, select_jobs, on_job=None, inicio=(0, 0), on_page=None, pulados=None):
            for vaga in select_jobs(self._jobs):
                on_job(vaga)
            raise SourceRateLimited("HTTP 429", motivo="http_erro")

    fonte = LimitadaNaSegundaPagina(jobs=[job("1", trecho="engenheiro mecânico")])
    run_id = run_all(conn, settings, [fonte])
    linha = sources_of(conn, run_id)["fake"]
    assert (linha["status"], linha["motivo"]) == ("falha", "http_erro")
    assert (linha["lidas"], linha["aprovadas"], linha["novas"]) == (1, 1, 1)


def test_start_run_grava_o_nome_do_conjunto_ativo_na_execucao(conn, settings):
    nome = conn.execute("SELECT nome FROM conjuntos WHERE ativo=1").fetchone()["nome"]
    run_id = run_service.start_run(conn, settings, [FakeSource()], now, spawn=lambda fn: None)
    assert conn.execute("SELECT conjunto FROM runs WHERE id=?", (run_id,)).fetchone()["conjunto"] == nome


def _outro_conjunto(conn, settings, nome, termo):
    """Cria um conjunto com um termo de busca e devolve seu id, deixando o conjunto original ativo."""
    original = conjuntos.active_id(conn)
    novo = conjuntos.add(conn, settings, nome, NOW)["id"]
    keywords.add(conn, settings, termo, "busca", NOW)
    conjuntos.activate(conn, original)
    return novo


def test_execute_run_com_conjunto_usa_as_palavras_e_grava_vagas_nesse_conjunto(conn, settings):
    outro = _outro_conjunto(conn, settings, "Soldador", "soldador")
    fonte = FakeSource(jobs=[job("1", titulo="Soldador")])
    run_id = db.create_run(conn, ["fake"], NOW)
    run_service.execute_run(settings, run_id, [fonte], now, conjunto_id=outro)
    assert fonte.search_calls == [["soldador"]]
    assert conn.execute("SELECT conjunto_id FROM jobs").fetchone()["conjunto_id"] == outro


def test_start_run_com_sequencia_roda_um_conjunto_por_execucao_na_ordem_pedida(conn, settings):
    primeiro = _outro_conjunto(conn, settings, "Soldador", "soldador")
    segundo = _outro_conjunto(conn, settings, "Pintor", "pintor")
    fonte = FakeSource()
    run_id = run_service.start_run(conn, settings, [fonte], now, spawn=lambda fn: fn(), conjunto_ids=[segundo, primeiro])
    assert fonte.search_calls == [["pintor"], ["soldador"]]
    runs = conn.execute("SELECT id, conjunto, status FROM runs ORDER BY id").fetchall()
    assert [(r["conjunto"], r["status"]) for r in runs] == [("Pintor", "concluida"), ("Soldador", "concluida")]
    assert run_id == runs[0]["id"]


def test_sequencia_para_quando_uma_fonte_e_bloqueada(conn, settings):
    primeiro = _outro_conjunto(conn, settings, "Soldador", "soldador")
    segundo = _outro_conjunto(conn, settings, "Pintor", "pintor")
    fonte = FakeSource(error=SourceBlocked("captcha"))
    run_service.start_run(conn, settings, [fonte], now, spawn=lambda fn: fn(), conjunto_ids=[primeiro, segundo])
    assert fonte.search_calls == [["soldador"]]
    assert [r["conjunto"] for r in conn.execute("SELECT conjunto FROM runs")] == ["Soldador"]


def test_sequencia_segue_quando_a_falha_nao_e_bloqueio(conn, settings):
    primeiro = _outro_conjunto(conn, settings, "Soldador", "soldador")
    segundo = _outro_conjunto(conn, settings, "Pintor", "pintor")
    fonte = FakeSource(error=SourceEmpty("vazio"))
    run_service.start_run(conn, settings, [fonte], now, spawn=lambda fn: fn(), conjunto_ids=[primeiro, segundo])
    assert fonte.search_calls == [["soldador"], ["pintor"]]


def test_start_run_rejeita_sequencia_invalida(conn, settings):
    ativo = conjuntos.active_id(conn)
    with pytest.raises(DomainError, match="repetido"):
        run_service.start_run(conn, settings, [FakeSource()], now, spawn=lambda fn: None, conjunto_ids=[ativo, ativo])
    with pytest.raises(NotFound):
        run_service.start_run(conn, settings, [FakeSource()], now, spawn=lambda fn: None, conjunto_ids=[ativo, 999])
    vazio = conjuntos.add(conn, settings, "Vazio", NOW)["id"]
    with pytest.raises(DomainError, match="Vazio"):
        run_service.start_run(conn, settings, [FakeSource()], now, spawn=lambda fn: None, conjunto_ids=[ativo, vazio])
    assert conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 0


def test_execute_run_grava_o_log_da_propria_execucao_em_arquivo_separado(conn, settings):
    primeira = run_all(conn, settings, [FakeSource(error=SourceEmpty("zero"))])
    segunda = run_all(conn, settings, [FakeSource(name="outra", error=SourceEmpty("zero"))])
    pasta = settings.geral.log_dir / "execucoes"
    log1 = (pasta / f"execucao-{primeira}.log").read_text(encoding="utf-8")
    log2 = (pasta / f"execucao-{segunda}.log").read_text(encoding="utf-8")
    assert "Fonte fake falhou" in log1 and "Fonte outra" not in log1
    assert "Fonte outra falhou" in log2 and "Fonte fake" not in log2


class FonteComPosicao(FakeSource):
    """Lê páginas em sequência: avisa cada página concluída e falha na página indicada (uma vez)."""

    def __init__(self, falha_em=None, **kwargs):
        super().__init__(**kwargs)
        self.falha_em = falha_em
        self.inicios = []

    def search_and_enrich(self, termos, select_jobs, on_job=None, inicio=(0, 0), on_page=None, pulados=None):
        self.inicios.append(inicio)
        termo, pagina = inicio
        while pagina < 3:
            if (termo, pagina) == self.falha_em:
                self.falha_em = None
                raise SourceRateLimited("HTTP 429", motivo="http_erro")
            for vaga in select_jobs([job(f"{termo}-{pagina}", trecho="engenheiro mecânico")]):
                on_job(vaga)
            pagina += 1
            if on_page:
                on_page(termo, pagina)
        return [job("lidas")] * 3


def test_cada_pagina_concluida_grava_a_proxima_posicao_e_ela_sobrevive_a_falha(conn, settings):
    fonte = FonteComPosicao(falha_em=(0, 2))
    run_id = run_all(conn, settings, [fonte])
    linha = sources_of(conn, run_id)["fake"]
    assert linha["status"] == "falha"
    assert (linha["termo_pos"], linha["pagina_pos"]) == (0, 2)


def _retomar(conn, settings, fontes, run_id):
    return run_service.resume_run(conn, settings, fontes, now, run_id, spawn=lambda fn: fn())


def test_retomar_continua_da_posicao_gravada_na_mesma_execucao_e_soma_os_contadores(conn, settings):
    fonte = FonteComPosicao(falha_em=(0, 2))
    run_id = run_all(conn, settings, [fonte])

    assert _retomar(conn, settings, [fonte], run_id) == run_id

    assert fonte.inicios == [(0, 0), (0, 2)]  # não recomeçou do início
    linha = sources_of(conn, run_id)["fake"]
    assert (linha["status"], linha["motivo"], linha["detalhe"]) == ("ok", None, None)
    assert (linha["aprovadas"], linha["novas"]) == (3, 3)  # 2 antes da falha + 1 depois
    assert conn.execute("SELECT status FROM runs WHERE id=?", (run_id,)).fetchone()[0] == "concluida"
    assert conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 1


def test_retomar_nao_toca_nas_fontes_que_ja_deram_certo(conn, settings):
    boa = FakeSource(name="boa", jobs=[job("9", trecho="engenheiro mecânico")])
    ruim = FonteComPosicao(falha_em=(0, 1))
    ruim.name = "ruim"
    run_id = run_all(conn, settings, [boa, ruim])

    _retomar(conn, settings, [ruim], run_id)

    assert boa.search_calls == [["Engenheiro Mecânico"]]  # só a busca original
    assert sources_of(conn, run_id)["boa"]["status"] == "ok"


def test_retomar_rejeita_execucao_inexistente_sem_falha_ou_com_outra_em_andamento(conn, settings):
    boa = FakeSource(jobs=[job("1", trecho="engenheiro mecânico")])
    run_ok = run_all(conn, settings, [boa])
    with pytest.raises(NotFound):
        _retomar(conn, settings, [boa], 999)
    with pytest.raises(DomainError):  # a fonte não falhou: nada a retomar
        _retomar(conn, settings, [boa], run_ok)

    ruim = FonteComPosicao(falha_em=(0, 1))
    run_ruim = run_all(conn, settings, [ruim])
    aberta = db.create_run(conn, ["fake"], NOW)
    with pytest.raises(Conflict):
        _retomar(conn, settings, [ruim], run_ruim)
    assert conn.execute("SELECT status FROM runs WHERE id=?", (run_ruim,)).fetchone()[0] == "concluida"
    assert aberta


def test_erro_inesperado_nao_perde_os_contadores_do_que_ja_foi_lido(conn, settings):
    class QuebraNoDetalhe(FakeSource):
        def enrich(self, jobs, on_job=None):
            raise RuntimeError("bug")

    run_id = run_all(conn, settings, [QuebraNoDetalhe(jobs=[job("1"), job("2")])])
    linha = sources_of(conn, run_id)["fake"]
    assert (linha["motivo"], linha["lidas"]) == ("erro_interno", 2)


def test_contadores_sao_gravados_a_cada_pagina_concluida(conn, settings):
    gravadas = []

    class Paginada(FakeSource):
        def search_and_enrich(self, termos, select_jobs, on_job=None, inicio=(0, 0), on_page=None, pulados=None):
            for vaga in select_jobs(self._jobs):
                on_job(vaga)
            on_page(0, 1)
            gravadas.append(dict(conn.execute("SELECT lidas, novas FROM run_sources").fetchone()))
            return self._jobs

    run_all(conn, settings, [Paginada(jobs=[job("1")])])
    assert gravadas == [{"lidas": 1, "novas": 1}]


def _falhar(*args, **kwargs):
    raise RuntimeError("banco travado")


def _estado_da_execucao(conn):
    run = conn.execute("SELECT status, fim FROM runs").fetchone()
    fonte = conn.execute("SELECT status, motivo FROM run_sources").fetchone()
    return (run["status"], run["fim"], fonte["status"], fonte["motivo"])


@pytest.mark.parametrize("modulo, nome, fonte_esperada", [
    ("filtro", "build_filter", ("falha", "erro_interno")),
    ("duplicadas", "excluir_duplicadas", ("ok", None)),
])
def test_erro_fora_das_fontes_nunca_deixa_a_execucao_presa(conn, settings, monkeypatch, modulo, nome, fonte_esperada):
    alvo = run_service if modulo == "filtro" else run_service.duplicadas
    monkeypatch.setattr(alvo, nome, _falhar)
    with pytest.raises(RuntimeError):
        run_all(conn, settings, [FakeSource(jobs=[job("1")])])
    assert _estado_da_execucao(conn) == ("concluida", NOW, *fonte_esperada)


def test_erro_antes_de_o_conjunto_comecar_nao_deixa_a_execucao_presa(conn, settings, monkeypatch):
    run_id = db.create_run(conn, ["fake"], NOW)
    monkeypatch.setattr(run_service.conjuntos, "estado_of", _falhar)
    with pytest.raises(RuntimeError):
        run_service.execute_sequence(settings, run_id, [conjuntos.active_id(conn)], [FakeSource()], now)
    assert _estado_da_execucao(conn) == ("concluida", NOW, "falha", "erro_interno")
