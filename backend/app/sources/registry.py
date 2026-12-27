"""Fontes ativas, na ordem de execução (navegador primeiro, API por último)."""
import random

from ..config import Settings
from .browser import BrowserSource
from .navigator import make_pause, playwright_session
from .gupy import GupySource
from .indeed import IndeedSite
from .linkedin import LinkedInSite
from .parada import Parada
from .verification import VerificationGate


def build_sources(settings: Settings, gate: VerificationGate | None = None) -> list:
    ritmo = settings.ritmo
    parada = gate.parada if gate else Parada()
    stop = {"parada": parada, "sleep": parada.pausar}
    pause = make_pause(ritmo.pausa_min_s, ritmo.pausa_max_s, parada.pausar)
    scroll_pause = make_pause(ritmo.rolagem_min_s, ritmo.rolagem_max_s, parada.pausar)

    def detail_interval() -> float:
        return random.uniform(ritmo.pausa_detalhe_min_s, ritmo.pausa_detalhe_max_s)

    def session():
        return playwright_session(settings, parada)

    return [
        BrowserSource(LinkedInSite(settings), settings, session, pause, scroll_pause, gate, detail_interval=detail_interval, **stop),
        BrowserSource(IndeedSite(settings), settings, session, pause, scroll_pause, gate, detail_interval=detail_interval, **stop),
        GupySource(settings, parada=parada),
    ]
