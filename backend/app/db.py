"""SQLite (stdlib): esquema versionado, deduplicação e consultas de execução."""
import json
import shutil
import sqlite3
from pathlib import Path

from .config import Settings
from .errors import Conflict
from .services import keywords
from .services.filters import normalize
from .services.localizacao import split_localidade
from .sources.types import Job

_SCHEMA_V1 = """
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY,
    inicio TEXT NOT NULL,
    fim TEXT,
    status TEXT NOT NULL CHECK (status IN ('executando', 'concluida'))
);
CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY,
    fonte TEXT NOT NULL,
    id_da_vaga TEXT NOT NULL,
    titulo TEXT NOT NULL,
    empresa TEXT NOT NULL,
    link TEXT NOT NULL,
    trecho TEXT NOT NULL,
    pontos INTEGER NOT NULL,
    run_id INTEGER NOT NULL REFERENCES runs(id),
    encontrada_em TEXT NOT NULL,
    visto INTEGER NOT NULL DEFAULT 0,
    UNIQUE (fonte, id_da_vaga)
);
CREATE TABLE IF NOT EXISTS keywords (
    id INTEGER PRIMARY KEY,
    termo TEXT NOT NULL,
    termo_normalizado TEXT NOT NULL,
    tipo TEXT NOT NULL CHECK (tipo IN ('busca', 'exclusao')),
    criada_em TEXT NOT NULL,
    UNIQUE (termo_normalizado, tipo)
);
CREATE TABLE IF NOT EXISTS run_sources (
    run_id INTEGER NOT NULL REFERENCES runs(id),
    fonte TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('aguardando', 'buscando', 'ok', 'falha')),
    motivo TEXT,
    detalhe TEXT,
    lidas INTEGER NOT NULL DEFAULT 0,
    aprovadas INTEGER NOT NULL DEFAULT 0,
    novas INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (run_id, fonte)
);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


_MIGRATION_V2 = "ALTER TABLE run_sources ADD COLUMN scanner_versao TEXT NOT NULL DEFAULT '';"

_MIGRATION_V3 = """
ALTER TABLE jobs ADD COLUMN localidade TEXT NOT NULL DEFAULT '';
ALTER TABLE jobs ADD COLUMN publicada_em TEXT;
"""

_MIGRATION_V4 = """
CREATE TABLE conjuntos (
    id INTEGER PRIMARY KEY,
    nome TEXT NOT NULL,
    nome_normalizado TEXT NOT NULL UNIQUE,
    ativo INTEGER NOT NULL DEFAULT 0,
    criada_em TEXT NOT NULL
);
CREATE UNIQUE INDEX um_conjunto_ativo ON conjuntos (ativo) WHERE ativo = 1;
INSERT INTO conjuntos (id, nome, nome_normalizado, ativo, criada_em) VALUES (1, 'Padrão', 'padrao', 1, '1970-01-01T00:00:00+00:00');
CREATE TABLE keywords_novo (
    id INTEGER PRIMARY KEY,
    termo TEXT NOT NULL,
    termo_normalizado TEXT NOT NULL,
    tipo TEXT NOT NULL CHECK (tipo IN ('busca', 'exclusao')),
    criada_em TEXT NOT NULL,
    conjunto_id INTEGER NOT NULL REFERENCES conjuntos(id) ON DELETE CASCADE,
    UNIQUE (conjunto_id, termo_normalizado, tipo)
);
INSERT INTO keywords_novo (id, termo, termo_normalizado, tipo, criada_em, conjunto_id)
    SELECT id, termo, termo_normalizado, tipo, criada_em, 1 FROM keywords;
DROP TABLE keywords;
ALTER TABLE keywords_novo RENAME TO keywords;
"""

# V5: a vaga sobrevive à execução que a originou (limpar o histórico não apaga vagas): run_id passa a aceitar vazio.
_MIGRATION_V5 = """
CREATE TABLE jobs_novo (
    id INTEGER PRIMARY KEY,
    fonte TEXT NOT NULL,
    id_da_vaga TEXT NOT NULL,
    titulo TEXT NOT NULL,
    empresa TEXT NOT NULL,
    link TEXT NOT NULL,
    trecho TEXT NOT NULL,
    pontos INTEGER NOT NULL,
    run_id INTEGER REFERENCES runs(id) ON DELETE SET NULL,
    encontrada_em TEXT NOT NULL,
    visto INTEGER NOT NULL DEFAULT 0,
    localidade TEXT NOT NULL DEFAULT '',
    publicada_em TEXT,
    UNIQUE (fonte, id_da_vaga)
);
INSERT INTO jobs_novo (id, fonte, id_da_vaga, titulo, empresa, link, trecho, pontos, run_id, encontrada_em, visto, localidade, publicada_em)
    SELECT id, fonte, id_da_vaga, titulo, empresa, link, trecho, pontos, run_id, encontrada_em, visto, localidade, publicada_em FROM jobs;
DROP TABLE jobs;
ALTER TABLE jobs_novo RENAME TO jobs;
"""

_MIGRATION_V6 = "ALTER TABLE jobs ADD COLUMN modalidade TEXT NOT NULL DEFAULT '';"

_MIGRATION_V7 = "ALTER TABLE jobs ADD COLUMN palavra_chave TEXT NOT NULL DEFAULT '';"

# V8: `keywords` ganha o tipo `ranking` (palavras que só pontuam; `busca` passa a ser só a query). As palavras `busca`
# antigas valiam para os dois usos e são apagadas a pedido do usuário (recriadas do zero); exclusões e vagas ficam.
_MIGRATION_V8 = """
CREATE TABLE keywords_novo (
    id INTEGER PRIMARY KEY,
    termo TEXT NOT NULL,
    termo_normalizado TEXT NOT NULL,
    tipo TEXT NOT NULL CHECK (tipo IN ('busca', 'ranking', 'exclusao')),
    criada_em TEXT NOT NULL,
    conjunto_id INTEGER NOT NULL REFERENCES conjuntos(id) ON DELETE CASCADE,
    UNIQUE (conjunto_id, termo_normalizado, tipo)
);
INSERT INTO keywords_novo (id, termo, termo_normalizado, tipo, criada_em, conjunto_id)
    SELECT id, termo, termo_normalizado, tipo, criada_em, conjunto_id FROM keywords WHERE tipo = 'exclusao';
DROP TABLE keywords;
ALTER TABLE keywords_novo RENAME TO keywords;
"""

# V9: a vaga pertence a um conjunto (uma linha por conjunto) e some junto com ele. As vagas existentes ficam com o
# primeiro conjunto (não havia a informação); a unicidade passa a incluir o conjunto.
_MIGRATION_V9 = """
CREATE TABLE jobs_novo (
    id INTEGER PRIMARY KEY,
    fonte TEXT NOT NULL,
    id_da_vaga TEXT NOT NULL,
    titulo TEXT NOT NULL,
    empresa TEXT NOT NULL,
    link TEXT NOT NULL,
    trecho TEXT NOT NULL,
    pontos INTEGER NOT NULL,
    run_id INTEGER REFERENCES runs(id) ON DELETE SET NULL,
    encontrada_em TEXT NOT NULL,
    visto INTEGER NOT NULL DEFAULT 0,
    localidade TEXT NOT NULL DEFAULT '',
    publicada_em TEXT,
    modalidade TEXT NOT NULL DEFAULT '',
    palavra_chave TEXT NOT NULL DEFAULT '',
    conjunto_id INTEGER NOT NULL REFERENCES conjuntos(id) ON DELETE CASCADE,
    UNIQUE (conjunto_id, fonte, id_da_vaga)
);
INSERT INTO jobs_novo (id, fonte, id_da_vaga, titulo, empresa, link, trecho, pontos, run_id, encontrada_em, visto,
                       localidade, publicada_em, modalidade, palavra_chave, conjunto_id)
    SELECT id, fonte, id_da_vaga, titulo, empresa, link, trecho, pontos, run_id, encontrada_em, visto,
           localidade, publicada_em, modalidade, palavra_chave, (SELECT MIN(id) FROM conjuntos) FROM jobs;
DROP TABLE jobs;
ALTER TABLE jobs_novo RENAME TO jobs;
"""

_MIGRATION_V10 = "ALTER TABLE jobs ADD COLUMN excluida INTEGER NOT NULL DEFAULT 0;"

_MIGRATION_V11 = "ALTER TABLE jobs ADD COLUMN candidatada INTEGER NOT NULL DEFAULT 0;"

_MIGRATION_V12 = "ALTER TABLE jobs ADD COLUMN candidatada_em TEXT;"

# V13: a execução guarda o nome do conjunto usado na busca (cópia: o conjunto pode ser renomeado ou apagado depois).
_MIGRATION_V13 = "ALTER TABLE runs ADD COLUMN conjunto TEXT NOT NULL DEFAULT '';"

# V14: ordem salva da sequência de buscas por conjunto (some junto com o conjunto apagado).
_MIGRATION_V14 = """
CREATE TABLE sequencia_conjuntos (
    posicao INTEGER PRIMARY KEY,
    conjunto_id INTEGER NOT NULL UNIQUE REFERENCES conjuntos(id) ON DELETE CASCADE
);
"""

# V15: retomada de onde parou. A execução guarda os parâmetros da busca (a retomada refaz a mesma busca, mesmo que a
# barra mude depois; nulo = valor da config) e cada fonte guarda a próxima posição a abrir (termo e página, base 0).
_MIGRATION_V15 = """
ALTER TABLE runs ADD COLUMN conjunto_id INTEGER;
ALTER TABLE runs ADD COLUMN localidade TEXT;
ALTER TABLE runs ADD COLUMN modalidade TEXT;
ALTER TABLE runs ADD COLUMN janela_dias INTEGER;
ALTER TABLE run_sources ADD COLUMN termo_pos INTEGER NOT NULL DEFAULT 0;
ALTER TABLE run_sources ADD COLUMN pagina_pos INTEGER NOT NULL DEFAULT 0;
"""

# V16: data/hora em que a vaga foi excluída (nula nas já excluídas antes da coluna e nas não excluídas).
_MIGRATION_V16 = "ALTER TABLE jobs ADD COLUMN excluida_em TEXT;"

# V17: estado (localização) da busca por conjunto; vazio = sem definição (vale a config).
_MIGRATION_V17 = "ALTER TABLE conjuntos ADD COLUMN estado TEXT NOT NULL DEFAULT '';"

# V18: cemitério (vagas barradas por palavra de exclusão) e contadores de descarte por execução. Os contadores são
# nulos nas execuções anteriores ("sem dados"); `create_run` grava zero nas novas.
_MIGRATION_V18 = """
CREATE TABLE descartadas (
    id INTEGER PRIMARY KEY,
    conjunto_id INTEGER NOT NULL REFERENCES conjuntos(id) ON DELETE CASCADE,
    fonte TEXT NOT NULL,
    id_da_vaga TEXT NOT NULL,
    titulo TEXT NOT NULL,
    empresa TEXT NOT NULL,
    link TEXT NOT NULL,
    trecho TEXT NOT NULL,
    localidade TEXT NOT NULL,
    modalidade TEXT NOT NULL,
    publicada_em TEXT,
    palavra_chave TEXT NOT NULL,
    termos_exclusao TEXT NOT NULL,
    pontos INTEGER NOT NULL,
    parcial INTEGER NOT NULL,
    run_id INTEGER REFERENCES runs(id) ON DELETE SET NULL,
    descartada_em TEXT NOT NULL,
    UNIQUE (conjunto_id, fonte, id_da_vaga)
);
ALTER TABLE run_sources ADD COLUMN abertas INTEGER;
ALTER TABLE run_sources ADD COLUMN ja_conhecidas INTEGER;
ALTER TABLE run_sources ADD COLUMN excluidas_palavra INTEGER;
ALTER TABLE run_sources ADD COLUMN excluidas_local INTEGER;
ALTER TABLE run_sources ADD COLUMN excluidas_modalidade INTEGER;
ALTER TABLE run_sources ADD COLUMN abaixo_pontos INTEGER;
ALTER TABLE runs ADD COLUMN duplicadas INTEGER;
ALTER TABLE jobs ADD COLUMN resgatada INTEGER NOT NULL DEFAULT 0;
"""

# V19: conjuntos que a sequência ainda não buscou (lista JSON de ids), gravados na execução: a retomada os segue.
_MIGRATION_V19 = "ALTER TABLE runs ADD COLUMN sequencia_pendente TEXT;"

# V20: posição confiável. A execução guarda os termos buscados (lista JSON; a retomada usa esta, não a atual) e cada
# fonte os termos pulados por falha transitória (JSON `[[índice, página]]`), refeitos na retomada.
_MIGRATION_V20 = """
ALTER TABLE runs ADD COLUMN termos TEXT;
ALTER TABLE run_sources ADD COLUMN termos_pulados TEXT;
"""

# V21: descrições já lidas no detalhe, para reavaliar a vaga sem reabrir a página. Não depende de conjunto.
_MIGRATION_V21 = """
CREATE TABLE lidas_detalhe (
    fonte TEXT NOT NULL,
    id_da_vaga TEXT NOT NULL,
    trecho TEXT NOT NULL,
    publicada_em TEXT,
    lida_em TEXT NOT NULL,
    PRIMARY KEY (fonte, id_da_vaga)
);
"""

# V22: duração de cada etapa da busca. `inicio_ms` é relativo ao começo da execução (na retomada, ao dela).
_MIGRATION_V22 = """
CREATE TABLE tempos_execucao (
    run_id INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    fonte TEXT NOT NULL,
    id_da_vaga TEXT,
    etapa TEXT NOT NULL,
    inicio_ms INTEGER NOT NULL,
    duracao_ms INTEGER NOT NULL,
    resultado TEXT NOT NULL CHECK (resultado IN ('ok', 'nova_tentativa', 'falha'))
);
CREATE INDEX idx_tempos_execucao ON tempos_execucao (run_id, fonte);
"""

# V23: `keywords` ganha o tipo `empresa` (nomes de empresa cujas vagas são descartadas). O CHECK exige recriar a tabela.
_MIGRATION_V23 = """
CREATE TABLE keywords_novo (
    id INTEGER PRIMARY KEY,
    termo TEXT NOT NULL,
    termo_normalizado TEXT NOT NULL,
    tipo TEXT NOT NULL CHECK (tipo IN ('busca', 'ranking', 'exclusao', 'empresa')),
    criada_em TEXT NOT NULL,
    conjunto_id INTEGER NOT NULL REFERENCES conjuntos(id) ON DELETE CASCADE,
    UNIQUE (conjunto_id, termo_normalizado, tipo)
);
INSERT INTO keywords_novo (id, termo, termo_normalizado, tipo, criada_em, conjunto_id)
    SELECT id, termo, termo_normalizado, tipo, criada_em, conjunto_id FROM keywords;
DROP TABLE keywords;
ALTER TABLE keywords_novo RENAME TO keywords;
"""

# Versão do esquema → script. Banco existente é copiado para backup_dir antes de qualquer migração.
MIGRATIONS = {
    1: _SCHEMA_V1, 2: _MIGRATION_V2, 3: _MIGRATION_V3, 4: _MIGRATION_V4,
    5: _MIGRATION_V5, 6: _MIGRATION_V6, 7: _MIGRATION_V7, 8: _MIGRATION_V8, 9: _MIGRATION_V9,
    10: _MIGRATION_V10, 11: _MIGRATION_V11, 12: _MIGRATION_V12, 13: _MIGRATION_V13, 14: _MIGRATION_V14, 15: _MIGRATION_V15, 16: _MIGRATION_V16, 17: _MIGRATION_V17,
    18: _MIGRATION_V18, 19: _MIGRATION_V19, 20: _MIGRATION_V20, 21: _MIGRATION_V21,
    22: _MIGRATION_V22, 23: _MIGRATION_V23,
}
SCHEMA_VERSION = max(MIGRATIONS)


def migrate_legacy_database(path: Path) -> bool:
    """Copia o banco do nome anterior apenas na primeira abertura com a nova marca."""
    path = Path(path)
    legacy_path = path.with_name("jobscanner.db")
    if path.name != "peneira-de-vagas.db" or path.exists() or not legacy_path.exists():
        return False
    shutil.copy2(legacy_path, path)
    return True


def connect(path: Path) -> sqlite3.Connection:
    """Conexão própria por requisição; linhas acessíveis por nome. Usada por uma thread de cada vez (dependência e rota podem cair em threads diferentes do pool)."""
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=30, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.create_function("norm", 1, normalize, deterministic=True)
    conn.create_function("cidade_de", 1, lambda texto: normalize(split_localidade(texto)[0]), deterministic=True)
    conn.create_function("estado_de", 1, lambda texto: split_localidade(texto)[1], deterministic=True)
    return conn


def _current_version(conn: sqlite3.Connection) -> int | None:
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='schema_version'").fetchone():
        return None
    row = conn.execute("SELECT version FROM schema_version").fetchone()
    return row[0] if row else 0


def _backup_database(settings: Settings) -> None:
    settings.geral.backup_dir.mkdir(parents=True, exist_ok=True)
    count = len(list(settings.geral.backup_dir.glob("*.db")))
    shutil.copy2(settings.geral.db_path, settings.geral.backup_dir / f"peneira-de-vagas-pre-migracao-{count + 1}.db")


def _seed_keywords(conn: sqlite3.Connection, settings: Settings, now: str) -> None:
    """Semeia com o padrão da config uma única vez (apagar tudo depois não ressemeia)."""
    if conn.execute("SELECT 1 FROM meta WHERE key='seeded'").fetchone():
        return
    for termo in settings.padrao.palavras_chave:
        keywords.add(conn, settings, termo, "busca", now)
    for termo in settings.padrao.exclusoes:
        keywords.add(conn, settings, termo, "exclusao", now)
    conn.execute("INSERT INTO meta (key, value) VALUES ('seeded', '1')")
    conn.commit()


def init_db(conn: sqlite3.Connection, settings: Settings, now: str = "1970-01-01T00:00:00+00:00") -> None:
    """Cria/atualiza o esquema (com cópia do .db antes de migrar) e semeia as palavras-chave."""
    version = _current_version(conn)
    if version is None:
        conn.execute("CREATE TABLE schema_version (version INTEGER NOT NULL)")
        conn.execute("INSERT INTO schema_version VALUES (0)")
        version = 0
    elif version < SCHEMA_VERSION:
        _backup_database(settings)
    for target in range(version + 1, SCHEMA_VERSION + 1):
        conn.executescript(MIGRATIONS[target])
        conn.execute("UPDATE schema_version SET version=?", (target,))
    conn.commit()
    _seed_keywords(conn, settings, now)


def create_run(
    conn: sqlite3.Connection, fontes: list[str], now: str, versions: dict[str, str] | None = None,
    conjunto: str = "", parametros: dict | None = None,
) -> int:
    """Abre uma execução (uma por vez), gravando o nome do conjunto, a versão do scanner de cada fonte e os
    parâmetros da busca (`conjunto_id`, `localidade`, `modalidade`, `janela_dias`) para a retomada."""
    parametros = parametros or {}
    versions = versions or {}
    conn.execute("BEGIN IMMEDIATE")
    try:
        if conn.execute("SELECT 1 FROM runs WHERE status='executando'").fetchone():
            raise Conflict("Já existe uma execução em andamento")
        run_id = conn.execute(
            "INSERT INTO runs (inicio, status, conjunto, conjunto_id, localidade, modalidade, janela_dias, duplicadas) "
            "VALUES (?, 'executando', ?, ?, ?, ?, ?, 0)",
            (now, conjunto, *(parametros.get(k) for k in ("conjunto_id", "localidade", "modalidade", "janela_dias"))),
        ).lastrowid
        conn.executemany(
            "INSERT INTO run_sources (run_id, fonte, status, scanner_versao, abertas, ja_conhecidas, excluidas_palavra, "
            "excluidas_local, excluidas_modalidade, abaixo_pontos) VALUES (?, ?, 'aguardando', ?, 0, 0, 0, 0, 0, 0)",
            [(run_id, fonte, versions.get(fonte, "")) for fonte in fontes],
        )
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    return run_id


def reopen_run(conn: sqlite3.Connection, run_id: int, fontes: list[str]) -> None:
    """Reabre a execução para retomar as fontes que falharam (uma execução por vez): elas voltam a 'aguardando', sem o
    motivo da falha e **com** os contadores e a posição gravados."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        if conn.execute("SELECT 1 FROM runs WHERE status='executando'").fetchone():
            raise Conflict("Já existe uma execução em andamento")
        conn.execute("UPDATE runs SET status='executando', fim=NULL WHERE id=?", (run_id,))
        conn.executemany(
            "UPDATE run_sources SET status='aguardando', motivo=NULL, detalhe=NULL WHERE run_id=? AND fonte=?",
            [(run_id, fonte) for fonte in fontes],
        )
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


def set_sequencia_pendente(conn: sqlite3.Connection, run_id: int, conjunto_ids: list[int]) -> None:
    pendentes = json.dumps(conjunto_ids) if conjunto_ids else None
    conn.execute("UPDATE runs SET sequencia_pendente=? WHERE id=?", (pendentes, run_id))
    conn.commit()


def sequencia_pendente(conn: sqlite3.Connection, run_id: int) -> list[int]:
    row = conn.execute("SELECT sequencia_pendente FROM runs WHERE id=?", (run_id,)).fetchone()
    return json.loads(row[0]) if row and row[0] else []


def termos_da_execucao(conn: sqlite3.Connection, run_id: int, atuais: list[str]) -> list[str]:
    """Os termos gravados na execução; na primeira vez grava e devolve os `atuais`."""
    conn.execute("UPDATE runs SET termos=? WHERE id=? AND termos IS NULL", (json.dumps(atuais), run_id))
    conn.commit()
    return json.loads(conn.execute("SELECT termos FROM runs WHERE id=?", (run_id,)).fetchone()[0])


def close_stale_runs(conn: sqlite3.Connection, now: str) -> None:
    """Execução que ficou 'executando' (processo caiu) vira concluída com falha 'interrompida'."""
    conn.execute(
        "UPDATE run_sources SET status='falha', motivo='interrompida' "
        "WHERE status IN ('aguardando','buscando') AND run_id IN (SELECT id FROM runs WHERE status='executando')"
    )
    conn.execute("UPDATE runs SET status='concluida', fim=? WHERE status='executando'", (now,))
    conn.commit()


def close_run(conn: sqlite3.Connection, run_id: int, now: str, detalhe: str) -> None:
    """Encerra uma execução que quebrou: as fontes sem resultado viram falha; a já concluída não é tocada."""
    conn.execute(
        "UPDATE run_sources SET status='falha', motivo='erro_interno', detalhe=? "
        "WHERE run_id=? AND status IN ('aguardando','buscando')",
        (detalhe, run_id),
    )
    conn.execute("UPDATE runs SET status='concluida', fim=? WHERE id=? AND status='executando'", (now, run_id))
    conn.commit()


def filter_unknown(conn: sqlite3.Connection, jobs: list[Job], conjunto_id: int) -> list[Job]:
    """Mantém só as vagas cujo (fonte, id_da_vaga) ainda não está gravado **neste conjunto**."""
    known = {
        (row["fonte"], row["id_da_vaga"])
        for row in conn.execute("SELECT fonte, id_da_vaga FROM jobs WHERE conjunto_id=?", (conjunto_id,))
    }
    return [job for job in jobs if (job.fonte, job.id) not in known]


def insert_new_jobs(
    conn: sqlite3.Connection, jobs: list[Job], scores: dict[str, int], run_id: int, now: str, conjunto_id: int,
    resgatadas: set[str] = frozenset(),
) -> int:
    """Grava, no conjunto, só as vagas desconhecidas (fonte, id_da_vaga); devolve quantas eram novas."""
    inserted = 0
    for job in jobs:
        cursor = conn.execute(
            "INSERT OR IGNORE INTO jobs (fonte, id_da_vaga, titulo, empresa, link, trecho, pontos, run_id, encontrada_em, localidade, publicada_em, modalidade, palavra_chave, conjunto_id, resgatada) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                job.fonte, job.id, job.titulo, job.empresa, job.link, job.trecho,
                scores.get(job.id, 0), run_id, now, job.localidade, job.publicada_em, job.modalidade, job.palavra_chave, conjunto_id,
                int(job.id in resgatadas),
            ),
        )
        inserted += cursor.rowcount
    conn.commit()
    return inserted
