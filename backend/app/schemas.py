"""Contratos Pydantic da API (viram o OpenAPI de onde saem os tipos do front)."""
from pydantic import BaseModel


class HealthOut(BaseModel):
    status: str
    db: str


class RunIn(BaseModel):
    fontes: list[str] | None = None  # None = todas as fontes
    modalidade: str | None = None
    janela_dias: int | None = None
    conjunto_ids: list[int] | None = None  # sequência: uma execução por conjunto, na ordem; None = só o ativo
    retomar_run_id: int | None = None  # retoma as fontes que falharam nesta execução, da página em que pararam; ignora os demais campos, exceto `fontes`


class SequenciaIO(BaseModel):
    conjunto_ids: list[int]


class RunStarted(BaseModel):
    id: int


class RunsCleared(BaseModel):
    removidas: int


class RunSourceOut(BaseModel):
    fonte: str
    status: str
    motivo: str | None
    detalhe: str | None
    lidas: int
    aprovadas: int
    novas: int
    scanner_versao: str
    termo_atual: int | None = None
    total_termos: int | None = None
    termo: str | None = None
    progresso: int | None = None


class VerificationOut(BaseModel):
    fontes: list[str]


class ScannerOut(BaseModel):
    fonte: str
    versao: str
    explorado_em: str
    gerado_por: str
    referencia: str
    status: str
    falhas_consecutivas: int
    ultimo_motivo: str | None
    mensagem: str
    instrucao: str | None


class RunOut(BaseModel):
    id: int
    inicio: str
    fim: str | None
    status: str
    conjunto: str
    fontes: list[RunSourceOut]


class JobOut(BaseModel):
    id: int
    fonte: str
    id_da_vaga: str
    titulo: str
    empresa: str
    link: str
    trecho: str
    pontos: int
    run_id: int | None
    encontrada_em: str
    localidade: str
    cidade: str
    estado: str
    modalidade: str
    palavra_chave: str
    publicada_em: str | None
    visto: bool
    excluida: bool
    excluida_em: str | None
    candidatada: bool
    candidatada_em: str | None
    resgatada: bool


class JobsPage(BaseModel):
    items: list[JobOut]
    total: int


class SeenIn(BaseModel):
    visto: bool | None = None
    excluida: bool | None = None
    candidatada: bool | None = None


class MarkSeenIn(BaseModel):
    fonte: str | None = None
    q: str | None = None
    max_dias: int | None = None
    min_pontos: int | None = None
    local: str | None = None
    modalidade: str | None = None
    conjunto_id: int | None = None
    todos_conjuntos: bool = False
    resgatadas: bool = False


class MarkSeenOut(BaseModel):
    atualizadas: int


class RecalcularOut(BaseModel):
    atualizadas: int
    total: int
    excluidas: int


class JobsCleared(BaseModel):
    removidas: int


class ConjuntoIn(BaseModel):
    nome: str


class ConjuntoOut(BaseModel):
    id: int
    nome: str
    ativo: bool
    estado: str  # estado da busca do conjunto; "" = sem definição


class ConjuntoEstadoIn(BaseModel):
    estado: str


class KeywordIn(BaseModel):
    termo: str
    tipo: str


class KeywordOut(BaseModel):
    id: int
    termo: str
    tipo: str
    criada_em: str


class ConfigBusca(BaseModel):
    localidades: list[str]
    modalidade: list[str]
    janela_dias: int


class ConfigFiltro(BaseModel):
    peso_titulo: int
    peso_descricao: int
    min_score: int
    min_palavras_exclusao: int
    pontos_resgate: int
    trecho_max_chars: int


class ConfigLimites(BaseModel):
    max_paginas_por_termo: int


class ConfigRitmo(BaseModel):
    pausa_min_s: float
    pausa_max_s: float
    rolagem_min_s: float
    rolagem_max_s: float


class ConfigNavegador(BaseModel):
    abas_paralelas: bool
    max_tentativas_painel: int
    intervalo_tentativa_painel_s: float


class ConfigApi(BaseModel):
    jobs_page_size: int
    poll_interval_ms: int


class ConfigOut(BaseModel):
    busca: ConfigBusca
    filtro: ConfigFiltro
    limites: ConfigLimites
    ritmo: ConfigRitmo
    navegador: ConfigNavegador
    api: ConfigApi


class BrowserOut(BaseModel):
    aberto: bool


class BrowserOpenOut(BaseModel):
    estado: str


class AtualizacaoOut(BaseModel):
    estado: str  # desligado | desenvolvimento | indisponivel | atualizado | disponivel
    instalada: str | None = None
    disponivel: str | None = None
    comando: str | None = None




class LogsOut(BaseModel):
    arquivo: str
    linhas: list[str]


class LogsCleared(BaseModel):
    execucoes_removidas: int


class ContadoresOut(BaseModel):
    lidas: int | None
    abertas: int | None
    aprovadas: int | None
    novas: int | None
    ja_conhecidas: int | None
    excluidas_palavra: int | None
    excluidas_local: int | None
    excluidas_modalidade: int | None
    abaixo_pontos: int | None


class ContadoresFonteOut(ContadoresOut):
    fonte: str


class EstatisticasOut(BaseModel):
    fontes: list[ContadoresFonteOut]
    total: ContadoresOut
    duplicadas: int | None
    execucoes: int
    execucoes_sem_dados: int


class PassoOut(BaseModel):
    etapa: str
    duracao_ms: int
    resultado: str


class VagaTempoOut(BaseModel):
    id_da_vaga: str
    total_ms: int
    falhou: bool


class VagaLentaOut(VagaTempoOut):
    etapas: list[PassoOut]


class EtapaTempoOut(BaseModel):
    etapa: str
    vezes: int
    mediana_ms: int
    total_ms: int


class CategoriasTempoOut(BaseModel):
    espera_site: int
    pausa_ritmo: int
    processamento: int
    falha: int


class FonteTempoOut(BaseModel):
    fonte: str
    vagas: int
    mediana_ms: int | None
    p90_ms: int | None
    mediana_na_meta: bool | None
    p90_na_meta: bool | None
    duracao_ms: int
    categorias: CategoriasTempoOut
    etapas: list[EtapaTempoOut]
    vaga_a_vaga: list[VagaTempoOut]
    mais_lentas: list[VagaLentaOut]


class TemposOut(BaseModel):
    run_id: int | None
    meta_mediana_ms: int
    meta_p90_ms: int
    fontes: list[FonteTempoOut]


class DescartadaOut(BaseModel):
    id: int
    conjunto_id: int
    conjunto: str
    fonte: str
    id_da_vaga: str
    titulo: str
    empresa: str
    link: str
    localidade: str
    modalidade: str
    publicada_em: str | None
    termos_exclusao: str
    pontos: int
    parcial: bool
    descartada_em: str


class DescartadasPage(BaseModel):
    items: list[DescartadaOut]
    total: int
    termos: list[str]
