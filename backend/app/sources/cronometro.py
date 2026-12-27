"""Tempo de cada etapa da busca, guardado em memória até a execução gravar."""
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass


@dataclass
class Tempo:
    etapa: str
    id_da_vaga: str | None
    inicio_ms: int
    duracao_ms: int = 0
    resultado: str = "ok"  # `ok`, `nova_tentativa` ou `falha`


class Cronometro:
    """Um por fonte: cada fonte roda numa única thread, então a lista não precisa de trava."""

    def __init__(self, monotonic: Callable[[], float] = time.monotonic):
        self._monotonic = monotonic
        self._origem = monotonic()
        self._tempos: list[Tempo] = []

    def iniciar(self) -> None:
        """Marca o início da execução e descarta o que sobrou da anterior."""
        self._origem = self._monotonic()
        self._tempos = []

    @contextmanager
    def medir(self, etapa: str, id_da_vaga: str | None = None) -> Iterator[Tempo]:
        """Registra a duração do bloco; erro vira `falha`, e quem mede pode trocar o `resultado`."""
        inicio = self._monotonic()
        tempo = Tempo(etapa, id_da_vaga, round((inicio - self._origem) * 1000))
        try:
            yield tempo
        except BaseException:
            tempo.resultado = "falha"
            raise
        finally:
            tempo.duracao_ms = round((self._monotonic() - inicio) * 1000)
            self._tempos.append(tempo)

    def drenar(self) -> list[Tempo]:
        tempos, self._tempos = self._tempos, []
        return tempos
