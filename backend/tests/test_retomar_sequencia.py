"""Retomada: segue a sequência pendente, e a sequência continua ocupada entre um conjunto e outro."""

import pytest

from backend.app import db
from backend.app.errors import Conflict
from backend.app.services import conjuntos, run_service
from backend.app.services.ocupacao import Ocupacao
from backend.app.sources.errors import SourceBlocked, SourceEmpty
from backend.tests.api_support import StubSource, make_client
from backend.tests.test_run_sequencia import _outro_conjunto
from backend.tests.test_run_service import FakeSource, now


class BloqueiaUmaVez(FakeSource):
    """Bloqueia na busca do termo indicado, só na primeira vez."""

    def __init__(self, termo, **kwargs):
        super().__init__(**kwargs)
        self.termo = termo

    def search(self, termos):
        jobs = super().search(termos)
        if termos == [self.termo]:
            self.termo = None
            raise SourceBlocked("captcha")
        return jobs


def _tres_conjuntos(conn, settings):
    return [_outro_conjunto(conn, settings, nome, nome.lower()) for nome in ("Soldador", "Pintor", "Torneiro")]


def _buscar(conn, settings, fonte, ids, **kwargs):
    return run_service.start_run(conn, settings, [fonte], now, spawn=lambda fn: fn(), conjunto_ids=ids, **kwargs)


def _retomar(conn, settings, fonte, run_id, **kwargs):
    run_service.resume_run(conn, settings, [fonte], now, run_id, spawn=lambda fn: fn(), **kwargs)


def _conjuntos_buscados(conn):
    return [row["conjunto"] for row in conn.execute("SELECT conjunto FROM runs ORDER BY id")]


def test_retomar_refaz_o_conjunto_que_falhou_e_segue_os_restantes(conn, settings):
    fonte = BloqueiaUmaVez("pintor")
    _buscar(conn, settings, fonte, _tres_conjuntos(conn, settings))
    assert _conjuntos_buscados(conn) == ["Soldador", "Pintor"]
    pintor = conn.execute("SELECT MAX(id) FROM runs").fetchone()[0]

    _retomar(conn, settings, fonte, pintor)

    assert fonte.search_calls == [["soldador"], ["pintor"], ["pintor"], ["torneiro"]]
    assert _conjuntos_buscados(conn) == ["Soldador", "Pintor", "Torneiro"]


def test_retomar_conjunto_cuja_sequencia_seguiu_nao_repete_os_seguintes(conn, settings):
    fonte = FakeSource(error=SourceEmpty("vazio"))
    primeira = _buscar(conn, settings, fonte, _tres_conjuntos(conn, settings)[:2])

    _retomar(conn, settings, fonte, primeira)

    assert fonte.search_calls == [["soldador"], ["pintor"], ["soldador"]]


def test_retomada_bloqueada_de_novo_guarda_os_restantes(conn, settings):
    fonte = FakeSource(error=SourceBlocked("captcha"))
    primeira = _buscar(conn, settings, fonte, _tres_conjuntos(conn, settings))
    _retomar(conn, settings, fonte, primeira)
    assert _conjuntos_buscados(conn) == ["Soldador"]
    fonte._error = None

    _retomar(conn, settings, fonte, primeira)

    assert _conjuntos_buscados(conn) == ["Soldador", "Pintor", "Torneiro"]


def test_retomar_ignora_conjunto_pendente_ja_excluido(conn, settings):
    ids = _tres_conjuntos(conn, settings)
    fonte = BloqueiaUmaVez("soldador")
    primeira = _buscar(conn, settings, fonte, ids)
    conjuntos.remove(conn, ids[1])

    _retomar(conn, settings, fonte, primeira)

    assert _conjuntos_buscados(conn) == ["Soldador", "Torneiro"]


def test_sequencia_ocupa_entre_um_conjunto_e_outro_e_libera_no_fim(conn, settings):
    ocupacao = Ocupacao()
    vistos = []

    class Espia(FakeSource):
        def search(self, termos):
            vistos.append(ocupacao.run_id)
            return super().search(termos)

    fonte = Espia()
    _buscar(conn, settings, fonte, _tres_conjuntos(conn, settings)[:2], ocupacao=ocupacao)

    assert vistos == [row["id"] for row in conn.execute("SELECT id FROM runs ORDER BY id")]
    assert ocupacao.run_id is None


def test_buscar_e_retomar_entre_conjuntos_devolvem_conflito(conn, settings):
    ocupacao = Ocupacao()
    ocupacao.ocupar(7)
    with pytest.raises(Conflict):
        run_service.start_run(conn, settings, [FakeSource()], now, spawn=lambda fn: None, ocupacao=ocupacao)
    with pytest.raises(Conflict):
        _retomar(conn, settings, FakeSource(), 7, ocupacao=ocupacao)
    assert conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 0


def test_retomar_pela_api_segue_os_conjuntos_com_todas_as_plataformas_da_execucao(settings):
    boa = FakeSource(name="gupy", error=SourceBlocked("captcha"))
    with make_client(settings, [boa]) as client:
        conn = db.connect(settings.geral.db_path)
        primeiro = conjuntos.active_id(conn)
        segundo = _outro_conjunto(conn, settings, "Pintor", "pintor")
        conn.close()
        run_id = client.post("/api/runs", json={"conjunto_ids": [primeiro, segundo]}).json()["id"]
        boa._error = None
        assert client.post("/api/runs", json={"retomar_run_id": run_id}).status_code == 202
        assert [run["conjunto"] for run in client.get("/api/runs").json()][0] == "Pintor"
        assert client.get("/api/runs/ativa").json() is None


def test_ativa_devolve_a_execucao_em_andamento_mesmo_que_nao_seja_a_de_maior_id(settings):
    with make_client(settings, [StubSource()], spawn=lambda fn: None) as client:
        assert client.get("/api/runs/ativa").json() is None
        antiga = client.post("/api/runs").json()["id"]
        conn = db.connect(settings.geral.db_path)
        conn.execute("INSERT INTO runs (inicio, status, conjunto) VALUES ('2026', 'concluida', '')")
        conn.commit()
        conn.close()
        assert client.get("/api/runs/ativa").json()["id"] == antiga


def test_ativa_e_interromper_valem_entre_um_conjunto_e_outro(settings):
    with make_client(settings, [StubSource()], spawn=lambda fn: None) as client:
        run_id = client.post("/api/runs").json()["id"]
        conn = db.connect(settings.geral.db_path)
        conn.execute("UPDATE runs SET status='concluida' WHERE id=?", (run_id,))
        conn.commit()
        conn.close()
        ativa = client.get("/api/runs/ativa").json()
        assert (ativa["id"], ativa["status"]) == (run_id, "executando")
        assert client.post("/api/runs").status_code == 409
        assert client.post(f"/api/runs/{run_id}/cancel").status_code == 202
        client.app.state.gate.parada.iniciar()
