"""Registro em memória da busca ativa: entre um conjunto e outro da sequência não há execução 'executando' no banco."""
from ..errors import Conflict


class Ocupacao:
    def __init__(self) -> None:
        self.run_id: int | None = None  # execução atual (ou a que acabou de encerrar) da busca ativa

    def exigir_livre(self) -> None:
        if self.run_id is not None:
            raise Conflict("Já existe uma execução em andamento")

    def ocupar(self, run_id: int) -> None:
        self.run_id = run_id

    def liberar(self) -> None:
        self.run_id = None
