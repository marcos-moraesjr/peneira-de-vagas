"""Pedido de interrupção da execução em andamento (há uma por vez).

A fonte para sozinha no próximo ponto de checagem. Aba travada não chega a ele: vencido o prazo, ela é fechada."""
import threading
from collections.abc import Callable
from contextlib import contextmanager

from .errors import SourceInterrupted


class Parada:
    def __init__(self, espera_s: Callable[[], float] = lambda: 0, schedule=threading.Timer) -> None:
        self._espera_s = espera_s
        self._schedule = schedule
        self._event = threading.Event()
        self._lock = threading.Lock()
        self._tabs: dict[object, Callable[[], None]] = {}
        self._deadline = None

    def iniciar(self) -> None:
        """Zera o pedido anterior; o prazo dele não pode fechar abas da execução nova."""
        with self._lock:
            if self._deadline:
                self._deadline.cancel()
            self._deadline = None
            self._event.clear()

    def pedir(self) -> None:
        with self._lock:
            if self._event.is_set():
                return
            self._event.set()
            self._deadline = self._schedule(self._espera_s(), self._close_tabs)
            self._deadline.daemon = True
            self._deadline.start()

    def pedida(self) -> bool:
        return self._event.is_set()

    def checar(self) -> None:
        if self.pedida():
            raise SourceInterrupted("Busca interrompida a pedido do usuário")

    def pausar(self, seconds: float) -> None:
        """Pausa de ritmo humano com a mesma duração, encerrada na hora pelo pedido."""
        self._event.wait(seconds)
        self.checar()

    @contextmanager
    def aba(self, close: Callable[[], None]):
        """Registra a aba aberta enquanto a fonte a usa; `close` roda em outra thread."""
        key = object()
        with self._lock:
            self._tabs[key] = close
        try:
            yield
        finally:
            with self._lock:
                self._tabs.pop(key, None)

    def _close_tabs(self) -> None:
        with self._lock:
            tabs = list(self._tabs.values()) if self.pedida() else []
        for close in tabs:
            close()
