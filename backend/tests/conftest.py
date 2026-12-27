from dataclasses import replace
from pathlib import Path

import pytest

from backend.app.config import Settings, load_settings
from backend.app.db import connect, init_db
from backend.tests.api_support import StubSource, job, make_client

CONFIG_PATH = Path(__file__).resolve().parents[1] / "config.default.toml"  # linha de base fixa; o config.toml é do usuário


@pytest.fixture
def settings(tmp_path) -> Settings:
    """Config real do projeto, com banco e pastas apontados para um diretório temporário."""
    base = load_settings(CONFIG_PATH)
    geral = base.geral.__class__(
        **{
            **base.geral.__dict__,
            "db_path": tmp_path / "test.db",
            "backup_dir": tmp_path / "backups",
            "frontend_dist": tmp_path / "dist",
            "log_dir": tmp_path / "logs",
        }
    )
    # Linha de base fixa: os testes não dependem do que o usuário ajustou no config.toml.
    busca = replace(base.busca, janela_dias=1)
    filtro = replace(base.filtro, min_score=3, trecho_max_chars=4000)
    api = replace(base.api, poll_interval_ms=2000)
    ritmo = replace(base.ritmo, pausa_min_s=2.5, pausa_max_s=5.0)
    navegador = replace(base.navegador, intervalo_tentativa_painel_s=15.0)
    return base.__class__(**{**base.__dict__, "geral": geral, "busca": busca, "filtro": filtro, "api": api, "ritmo": ritmo, "navegador": navegador})


@pytest.fixture
def conn(settings):
    connection = connect(settings.geral.db_path)
    init_db(connection, settings)
    yield connection
    connection.close()


@pytest.fixture
def abrir_conexao():
    """`connect` para testes que abrem o próprio banco; fecha todas as conexões ao final."""
    abertas = []

    def _abrir(path):
        connection = connect(path)
        abertas.append(connection)
        return connection

    yield _abrir
    for connection in abertas:
        connection.close()


@pytest.fixture
def client(settings):
    sources = [StubSource(jobs=[job("1"), job("2", "Engenheiro Mecânico Sênior", empresa="Zeta Indústria")])]
    with make_client(settings, sources) as test_client:
        yield test_client
