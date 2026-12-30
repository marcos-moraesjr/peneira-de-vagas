from dataclasses import replace

import pytest

from backend.app import db
from backend.app.services import keywords
from backend.tests.api_support import NOW, StubSource, job, make_client


@pytest.fixture
def client(settings):
    vagas = [job("1"), job("2", "Engenheiro Mecânico Júnior", empresa="Zeta")]
    with make_client(settings, [StubSource(jobs=vagas)]) as test_client:
        conn = db.connect(settings.geral.db_path)
        conn.execute("DELETE FROM keywords")
        keywords.add(conn, settings, "mecanico", "busca", NOW)
        keywords.add(conn, settings, "junior", "exclusao", NOW)
        conn.close()
        assert test_client.post("/api/runs", json={}).status_code == 202
        yield test_client


def descartadas(client, **params):
    return client.get("/api/descartadas", params=params).json()


def test_lista_o_cemiterio_com_a_palavra_que_barrou_e_filtra_por_termo(client):
    pagina = descartadas(client)

    assert pagina["total"] == 1 and pagina["termos"] == ["junior"]
    vaga = pagina["items"][0]
    assert (vaga["id_da_vaga"], vaga["termos_exclusao"], vaga["pontos"], vaga["parcial"]) == ("2", "junior", 3, True)
    assert vaga["conjunto"]
    assert descartadas(client, termo="junior")["total"] == 1
    assert descartadas(client, termo="jun")["total"] == 0


def test_resgatar_move_para_a_lista_como_nova_e_nao_volta_ao_cemiterio(client):
    id_ = descartadas(client)["items"][0]["id"]

    resgatada = client.post(f"/api/descartadas/{id_}/resgatar")

    assert resgatada.status_code == 200
    assert (resgatada.json()["visto"], resgatada.json()["pontos"]) == (False, 3)
    client.post("/api/runs", json={})
    assert descartadas(client)["total"] == 0
    assert client.get("/api/jobs").json()["total"] == 2


def test_resgatar_inexistente_da_404(client):
    assert client.post("/api/descartadas/999/resgatar").status_code == 404


def test_recalcular_mantem_os_pontos_da_resgatada_e_atualiza_o_cemiterio(client):
    client.post(f"/api/descartadas/{descartadas(client)['items'][0]['id']}/resgatar")

    client.post("/api/jobs/recalcular")

    assert [v["pontos"] for v in client.get("/api/jobs").json()["items"]] == [3, 3]


def test_apagar_vagas_do_conjunto_apaga_o_cemiterio(client):
    client.delete("/api/jobs")

    assert descartadas(client)["total"] == 0


def test_estatisticas_de_uma_execucao_e_de_todas(client):
    client.post("/api/runs", json={})
    ultima = client.get("/api/runs").json()[0]["id"]

    uma = client.get("/api/estatisticas", params={"run_id": ultima}).json()
    todas = client.get("/api/estatisticas").json()

    assert (uma["total"]["lidas"], uma["total"]["excluidas_palavra"], uma["total"]["ja_conhecidas"]) == (2, 1, 1)
    assert uma["fontes"][0]["fonte"] == "stub"
    assert (todas["execucoes"], todas["total"]["lidas"], todas["total"]["excluidas_palavra"]) == (2, 4, 2)


def test_estatisticas_de_execucao_antiga_vem_sem_dados(client, settings):
    conn = db.connect(settings.geral.db_path)
    conn.execute("UPDATE run_sources SET excluidas_palavra=NULL")
    conn.commit()
    conn.close()

    todas = client.get("/api/estatisticas").json()

    assert todas["total"]["excluidas_palavra"] is None and todas["execucoes_sem_dados"] == 1
    assert client.get("/api/estatisticas", params={"run_id": 999}).status_code == 404


@pytest.mark.parametrize(
    "params, total",
    [
        ({"q": "zeta"}, 1), ({"q": "nada"}, 0), ({"fonte": "stub"}, 1), ({"fonte": "gupy"}, 0),
        ({"min_pontos": 3}, 1), ({"min_pontos": 4}, 0), ({"local": "lugar nenhum"}, 0), ({"max_dias": 1}, 1),
    ],
)
def test_cemiterio_aceita_os_filtros_da_lista_de_vagas(client, params, total):
    assert descartadas(client, **params)["total"] == total


def test_cemiterio_ordena_pela_coluna_pedida(client):
    conn = db.connect(client.app.state.settings.geral.db_path)
    conn.execute(
        "INSERT INTO descartadas (conjunto_id, fonte, id_da_vaga, titulo, empresa, link, trecho, localidade, modalidade, "
        "palavra_chave, termos_exclusao, pontos, parcial, descartada_em) "
        "SELECT conjunto_id, fonte, '3', titulo, 'Alfa', link, trecho, localidade, modalidade, palavra_chave, "
        "termos_exclusao, 1, parcial, descartada_em FROM descartadas"
    )
    conn.commit()
    conn.close()

    def empresas(**params):
        return [v["empresa"] for v in descartadas(client, **params)["items"]]

    assert empresas() == ["Zeta", "Alfa"]
    assert empresas(ordenar="empresa", direcao="asc") == ["Alfa", "Zeta"]
    assert empresas(ordenar="pontos", direcao="asc") == ["Alfa", "Zeta"]
    assert client.get("/api/descartadas", params={"ordenar": "senha"}).status_code == 422


def test_resgatada_vem_marcada_e_filtra_lista_e_marcar_como_vistas(client):
    client.post(f"/api/descartadas/{descartadas(client)['items'][0]['id']}/resgatar")

    pagina = client.get("/api/jobs", params={"resgatadas": True}).json()

    assert [(v["id_da_vaga"], v["resgatada"]) for v in pagina["items"]] == [("2", True)]
    assert client.post("/api/jobs/mark-seen", json={"resgatadas": True}).json() == {"atualizadas": 1}


def test_vaga_resgatada_por_pontos_na_busca_vem_marcada(settings):
    vagas = [job("1"), job("2", "Engenheiro Mecânico Júnior", empresa="Zeta")]
    settings = replace(settings, filtro=replace(settings.filtro, pontos_resgate=3))
    with make_client(settings, [StubSource(jobs=vagas)]) as test_client:
        conn = db.connect(settings.geral.db_path)
        conn.execute("DELETE FROM keywords")
        keywords.add(conn, settings, "mecanico", "busca", NOW)
        keywords.add(conn, settings, "junior", "exclusao", NOW)
        conn.close()
        test_client.post("/api/runs", json={})

        itens = test_client.get("/api/jobs").json()["items"]

    assert {v["id_da_vaga"]: v["resgatada"] for v in itens} == {"1": False, "2": True}
