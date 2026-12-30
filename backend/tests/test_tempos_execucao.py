"""Gravação dos tempos por etapa de uma execução."""
from backend.app import db
from backend.app.sources.cronometro import Cronometro
from backend.tests.test_run_service import FakeSource, job, run_all


class FonteCronometrada(FakeSource):
    """Cada detalhe lido gasta 2 s no relógio simulado."""

    def __init__(self, conn=None, **campos):
        super().__init__(**campos)
        self.agora = 100.0
        self.cronometro = Cronometro(lambda: self.agora)
        self.gravados_antes_da_proxima = []
        self._conn = conn

    def enrich(self, jobs, on_job=None):
        for vaga in jobs:
            with self.cronometro.medir("ler_descricao", vaga.id):
                self.agora += 2
            on_job(vaga)
            if self._conn:
                self.gravados_antes_da_proxima.append(len(tempos(self._conn)))
        return jobs


def tempos(conn):
    return [tuple(linha) for linha in conn.execute(
        "SELECT run_id, fonte, id_da_vaga, etapa, inicio_ms, duracao_ms, resultado FROM tempos_execucao ORDER BY rowid"
    )]


def test_execucao_grava_os_tempos_da_fonte_e_o_de_filtrar_e_gravar(conn, settings):
    fonte = FonteCronometrada(jobs=[job("1")])
    fonte.agora = 500.0  # o relógio andou entre a criação da fonte e a execução
    run_id = run_all(conn, settings, [fonte])
    assert tempos(conn) == [
        (run_id, "fake", None, "filtrar_gravar", 0, 0, "ok"),
        (run_id, "fake", "1", "ler_descricao", 0, 2000, "ok"),
        (run_id, "fake", "1", "filtrar_gravar", 2000, 0, "ok"),
    ]


def test_tempos_sao_gravados_a_cada_vaga_para_acompanhar_a_execucao(conn, settings):
    fonte = FonteCronometrada(conn, jobs=[job("1"), job("2")])
    run_all(conn, settings, [fonte])
    assert fonte.gravados_antes_da_proxima == [3, 5]


def test_migracao_22_so_cria_a_tabela_de_tempos(conn):
    assert db.MIGRATIONS[22].strip().startswith("CREATE TABLE tempos_execucao")
    assert db.SCHEMA_VERSION == 23
