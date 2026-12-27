"""Portão de verificação: a fonte bloqueada espera o usuário concluir a verificação à mão e confirmar.

Nada aqui resolve nem contorna o bloqueio: quem o resolve é o usuário, no Chrome dedicado."""
import threading

from .parada import Parada


class VerificationGate:
    def __init__(self, parada: Parada | None = None) -> None:
        self.parada = parada or Parada()
        self._lock = threading.Lock()
        self._waiting: dict[str, threading.Event] = {}

    def wait(self, fonte: str, timeout_s: float) -> bool:
        """Bloqueia até o usuário confirmar (True) ou o tempo esgotar (False)."""
        released = threading.Event()
        with self._lock:
            self._waiting[fonte] = released
            # pedido feito antes do registro: `interromper` não a veria e a espera iria até o prazo
            if self.parada.pedida():
                released.set()
        try:
            confirmed = released.wait(timeout_s)
        finally:
            with self._lock:
                self._waiting.pop(fonte, None)
        return confirmed

    def confirm(self, fonte: str) -> bool:
        with self._lock:
            released = self._waiting.get(fonte)
        if released is None:
            return False
        released.set()
        return True

    def interromper(self) -> None:
        """Acorda todas as esperas; a fonte vê o pedido de interrupção e para."""
        with self._lock:
            for released in self._waiting.values():
                released.set()

    def waiting(self) -> list[str]:
        with self._lock:
            return sorted(self._waiting)

