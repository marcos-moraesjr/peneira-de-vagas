from backend.app import db
from backend.app.services import duplicadas
from backend.app.sources.types import Job
from backend.tests.test_run_service import FakeSource, run_all

NOW = "2026-10-14T12:00:00+00:00"


def _job(id_da_vaga: str, titulo: str = "Engenheiro Mecânico", empresa: str = "ACME", fonte: str = "linkedin") -> Job:
    return Job(id=id_da_vaga, titulo=titulo, empresa=empresa, link=f"https://x/{id_da_vaga}", trecho="t", fonte=fonte)


def _gravar(conn, jobs: list[Job]) -> None:
    run_id = db.create_run(conn, ["linkedin"], NOW)
    db.insert_new_jobs(conn, jobs, {}, run_id, NOW, 1)


def _excluidas(conn) -> list[str]:
    return [r["id_da_vaga"] for r in conn.execute("SELECT id_da_vaga FROM jobs WHERE excluida=1 ORDER BY id")]


def test_mesmo_titulo_e_empresa_na_mesma_fonte_marca_a_mais_nova_como_excluida(conn):
    _gravar(conn, [_job("1"), _job("2", titulo="engenheiro  mecanico", empresa="acme"), _job("3", titulo="Outro")])
    assert duplicadas.excluir_duplicadas(conn, 1, NOW) == 1
    assert _excluidas(conn) == ["2"]
    assert conn.execute("SELECT excluida_em FROM jobs WHERE id_da_vaga='2'").fetchone()[0] == NOW


def test_mesma_vaga_em_fontes_diferentes_tambem_e_duplicada(conn):
    _gravar(conn, [_job("1"), _job("2", titulo="Engenheiro Mecânico", fonte="indeed")])
    assert duplicadas.excluir_duplicadas(conn, 1, NOW) == 1
    assert _excluidas(conn) == ["2"]


def test_duplicada_de_vaga_ja_excluida_tambem_sai(conn):
    _gravar(conn, [_job("1"), _job("2")])
    conn.execute("UPDATE jobs SET excluida=1 WHERE id_da_vaga='1'")
    assert duplicadas.excluir_duplicadas(conn, 1, NOW) == 1
    assert _excluidas(conn) == ["1", "2"]


def test_outro_conjunto_nao_e_afetado(conn):
    _gravar(conn, [_job("1"), _job("2")])
    assert duplicadas.excluir_duplicadas(conn, 2, NOW) == 0


def test_execucao_concluida_exclui_as_duplicadas_achadas_por_termos_diferentes(conn, settings):
    fonte = FakeSource(jobs=[_job("10", fonte="fake"), _job("11", titulo="ENGENHEIRO MECÂNICO", fonte="fake")])
    run_all(conn, settings, [fonte])
    assert _excluidas(conn) == ["11"]


def _gravar_no_conjunto(conn, jobs: list[Job], conjunto_id: int) -> None:
    conn.execute(
        "INSERT OR IGNORE INTO conjuntos (id, nome, nome_normalizado, criada_em) VALUES (?, ?, ?, ?)",
        (conjunto_id, f"c{conjunto_id}", f"c{conjunto_id}", NOW),
    )
    conn.commit()
    run_id = db.create_run(conn, ["linkedin"], NOW)
    db.insert_new_jobs(conn, jobs, {}, run_id, NOW, conjunto_id)
    conn.execute("UPDATE runs SET status='concluida' WHERE id=?", (run_id,))
    conn.commit()


def test_vaga_ja_exibida_em_outro_conjunto_sai_como_duplicada(conn):
    _gravar_no_conjunto(conn, [_job("1"), _job("2", titulo="Outra")], 2)
    conn.execute("UPDATE jobs SET candidatada=1 WHERE id_da_vaga='1'")
    conn.commit()
    _gravar(conn, [_job("1"), _job("9", titulo="Nova")])
    assert duplicadas.excluir_duplicadas(conn, 1, NOW) == 1
    assert _excluidas(conn) == ["1"]
    assert conn.execute("SELECT conjunto_id FROM jobs WHERE excluida=1").fetchone()[0] == 1
