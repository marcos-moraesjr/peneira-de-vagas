"""Exclusão de vagas pelo nome da empresa (tipo de palavra `empresa`)."""
from backend.app import db
from backend.app.services import keywords
from backend.app.services.filters import Filter
from backend.app.services.triagem import triar_detalhe, triar_lista
from backend.tests.api_support import NOW, StubSource, job, make_client


def test_empresa_casa_por_palavras_inteiras_seguidas_no_nome():
    flt = Filter([], [], 3, 1, 0, empresas=["Elgin", "Grupo HTB"])

    assert flt.blocked_companies("Elgin Brasil") == ["elgin"]
    assert flt.blocked_companies("GRUPO HTB S.A.") == ["grupo htb"]
    assert flt.blocked_companies("Elginx") == []
    assert flt.blocked_companies("HTB") == []


def test_empresa_excluida_cai_na_lista_e_no_detalhe_mesmo_com_pontos_de_resgate(settings):
    flt = Filter(["mecanico"], [], 3, 1, 3, pontos_resgate=1, empresas=["acme"])
    vagas = [job("1", empresa="ACME")]

    assert triar_lista(vagas, flt, settings).por_palavra == vagas
    assert triar_detalhe(vagas, flt, settings).por_palavra == vagas


def test_busca_manda_a_empresa_excluida_para_o_cemiterio(settings):
    vagas = [job("1"), job("2", empresa="Zeta Ltda")]
    with make_client(settings, [StubSource(jobs=vagas)]) as client:
        conn = db.connect(settings.geral.db_path)
        conn.execute("DELETE FROM keywords")
        keywords.add(conn, settings, "mecanico", "busca", NOW)
        conn.close()
        assert client.post("/api/keywords", json={"termo": "Zeta", "tipo": "empresa"}).status_code == 201
        client.post("/api/runs", json={})

        lista = client.get("/api/jobs").json()["items"]
        mortas = client.get("/api/descartadas").json()["items"]

    assert [v["id_da_vaga"] for v in lista] == ["1"]
    assert [(v["id_da_vaga"], v["termos_exclusao"]) for v in mortas] == [("2", "empresa: zeta")]


def test_migracao_preserva_as_palavras_existentes(tmp_path):
    conn = db.connect(tmp_path / "v22.db")
    for versao in range(1, 23):
        conn.executescript(db.MIGRATIONS[versao])
    conjunto = conn.execute("SELECT MIN(id) FROM conjuntos").fetchone()[0]
    conn.execute("INSERT INTO keywords (termo, termo_normalizado, tipo, criada_em, conjunto_id) VALUES ('CLT','clt','exclusao',?,?)", (NOW, conjunto))

    conn.executescript(db.MIGRATIONS[23])

    assert [tuple(r) for r in conn.execute("SELECT termo, tipo FROM keywords WHERE termo='CLT'")] == [("CLT", "exclusao")]
    conn.close()


def test_recalcular_manda_para_excluidas_as_vagas_de_empresa_excluida_menos_candidaturas(settings):
    vagas = [job("1"), job("2", empresa="Zeta"), job("3", "Engenheiro Mecânico Pleno", empresa="Zeta SA")]
    with make_client(settings, [StubSource(jobs=vagas)]) as client:
        conn = db.connect(settings.geral.db_path)
        conn.execute("DELETE FROM keywords")
        keywords.add(conn, settings, "mecanico", "busca", NOW)
        conn.close()
        client.post("/api/runs", json={})
        ids = {v["id_da_vaga"]: v["id"] for v in client.get("/api/jobs").json()["items"]}
        client.patch(f"/api/jobs/{ids['3']}", json={"candidatada": True})
        client.post("/api/keywords", json={"termo": "Zeta", "tipo": "empresa"})

        resposta = client.post("/api/jobs/recalcular").json()

        def lidas(**params):
            return [v["id_da_vaga"] for v in client.get("/api/jobs", params=params).json()["items"]]

        assert resposta["excluidas"] == 1
        assert (lidas(), lidas(excluidas=True), lidas(candidatadas=True)) == (["1"], ["2"], ["3"])
