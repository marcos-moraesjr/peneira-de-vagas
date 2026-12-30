"""Triagem das vagas: aprovadas e descartadas por motivo (localidade, modalidade, palavra, pontos)."""
from dataclasses import dataclass, field

from ..config import Settings
from ..sources.types import Job
from .filters import Filter
from .localizacao import passes_localidade, passes_modalidade


@dataclass
class Triagem:
    aprovadas: list[Job] = field(default_factory=list)
    por_local: list[Job] = field(default_factory=list)
    por_modalidade: list[Job] = field(default_factory=list)
    por_palavra: list[Job] = field(default_factory=list)
    abaixo_pontos: list[Job] = field(default_factory=list)
    pontos: dict[str, int] = field(default_factory=dict)
    resgatadas: set[str] = field(default_factory=set)


def _barrada(job: Job, flt: Filter, settings: Settings, resultado: Triagem, *, na_lista: bool = False) -> bool:
    """Registra o primeiro motivo de descarte: localidade, modalidade e só então palavra de exclusão."""
    busca, aceitar = settings.busca, settings.filtro.aceitar_desconhecido
    if not passes_localidade(job.localidade, job.modalidade, busca.localidades, aceitar):
        resultado.por_local.append(job)
        return True
    if not passes_modalidade(job.modalidade, busca.modalidade, aceitar):
        resultado.por_modalidade.append(job)
        return True
    if flt.blocked_companies(job.empresa):  # decidida já no card e nunca salva por pontos
        resultado.por_palavra.append(job)
        return True
    # o card quase não traz texto: com resgate por pontos, só o detalhe decide a exclusão
    if not (na_lista and flt.resgata_por_pontos) and flt.excluded(job.titulo, job.trecho):
        resultado.por_palavra.append(job)
        return True
    return False


def triar_lista(jobs: list[Job], flt: Filter, settings: Settings) -> Triagem:
    """Triagem pelo card. A pontuação fica para depois do detalhe: o card quase não traz texto."""
    resultado = Triagem()
    resultado.aprovadas = [job for job in jobs if not _barrada(job, flt, settings, resultado, na_lista=True)]
    return resultado


def triar_detalhe(jobs: list[Job], flt: Filter, settings: Settings) -> Triagem:
    """Triagem completa, com pontuação mínima, sobre o detalhe da vaga."""
    resultado = Triagem()
    for job in jobs:
        if _barrada(job, flt, settings, resultado):
            continue
        avaliacao = flt.evaluate(job.titulo, job.trecho)
        if not avaliacao.approved:
            resultado.abaixo_pontos.append(job)
            continue
        resultado.aprovadas.append(job)
        resultado.pontos[job.id] = avaliacao.score
        if flt.rescued(job.titulo, job.trecho):
            resultado.resgatadas.add(job.id)
    return resultado
