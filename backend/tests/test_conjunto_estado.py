"""Estado (localização) da busca definido por conjunto: gravação, validação e aplicação em cada execução da sequência."""
import pytest

from backend.app.errors import DomainError, NotFound
from backend.app.services import conjuntos, keywords, run_service
from backend.tests.api_support import StubSource, make_client
from backend.tests.test_run_service import FakeSource, now, NOW


def _conjunto_com_termo(conn, settings, nome, termo, estado=""):
    """Cria um conjunto com um termo de busca (e estado, se pedido), mantendo o original ativo."""
    original = conjuntos.active_id(conn)
    novo = conjuntos.add(conn, settings, nome, NOW)["id"]
    keywords.add(conn, settings, termo, "busca", NOW)
    if estado:
        conjuntos.set_estado(conn, novo, estado)
    conjuntos.activate(conn, original)
    return novo


def test_conjunto_novo_nasce_sem_estado(conn, settings):
    assert conjuntos.list_all(conn)[0]["estado"] == ""
    assert conjuntos.add(conn, settings, "Novo", NOW)["estado"] == ""


def test_define_e_limpa_o_estado_do_conjunto(conn):
    ativo = conjuntos.active_id(conn)
    assert conjuntos.set_estado(conn, ativo, "São Paulo")["estado"] == "São Paulo"
    assert conjuntos.estado_of(conn, ativo) == "São Paulo"
    assert conjuntos.set_estado(conn, ativo, "")["estado"] == ""
    assert conjuntos.estado_of(conn, ativo) == ""


def test_estado_fora_da_lista_oficial_e_rejeitado_com_o_valor(conn):
    with pytest.raises(DomainError, match="Atlantida"):
        conjuntos.set_estado(conn, conjuntos.active_id(conn), "Atlantida")


def test_estado_de_conjunto_inexistente_levanta_nao_encontrado(conn):
    with pytest.raises(NotFound):
        conjuntos.set_estado(conn, 999, "São Paulo")


def test_copiar_conjunto_leva_o_estado_junto(conn, settings):
    ativo = conjuntos.active_id(conn)
    conjuntos.set_estado(conn, ativo, "Bahia")
    copia = conjuntos.duplicate(conn, settings, ativo, "Cópia", NOW)
    assert copia["estado"] == "Bahia"


def test_sequencia_aplica_o_estado_so_no_conjunto_que_o_define(conn, settings):
    com_estado = _conjunto_com_termo(conn, settings, "Projetos", "projetos", estado="São Paulo")
    sem_estado = _conjunto_com_termo(conn, settings, "Dados", "dados")
    padrao = FakeSource()
    reconstruida = FakeSource()  # mesmo nome: a plataforma é a mesma, só a config muda
    configs = []

    def fontes_para(config):
        configs.append(config.busca.localidades)
        return [reconstruida]

    run_service.start_run(
        conn, settings, [padrao], now, spawn=lambda fn: fn(), conjunto_ids=[com_estado, sem_estado], sources_for=fontes_para
    )
    assert configs == [["São Paulo"]]
    assert reconstruida.search_calls == [["projetos"]]
    assert padrao.search_calls == [["dados"]]
    gravadas = [r["localidade"] for r in conn.execute("SELECT localidade FROM runs ORDER BY id")]
    assert gravadas == ["São Paulo", None]


def test_api_define_o_estado_do_conjunto(settings):
    with make_client(settings, [StubSource()]) as client:
        conjunto_id = client.get("/api/conjuntos").json()[0]["id"]
        resposta = client.put(f"/api/conjuntos/{conjunto_id}/estado", json={"estado": "São Paulo"})
        assert resposta.status_code == 200 and resposta.json()["estado"] == "São Paulo"
        assert client.get("/api/conjuntos").json()[0]["estado"] == "São Paulo"
        assert client.put(f"/api/conjuntos/{conjunto_id}/estado", json={"estado": "Atlantida"}).status_code == 422
        assert client.put("/api/conjuntos/999/estado", json={"estado": ""}).status_code == 404
