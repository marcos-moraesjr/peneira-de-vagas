"""Pedido de interrupção: evento da execução, portão de verificação liberado e aba travada fechada."""
import threading

import pytest

from backend.app.sources.errors import SourceInterrupted
from backend.app.sources.parada import Parada
from backend.app.sources.verification import VerificationGate


class FakeTimer:
    """Relógio de mentira: o teste decide quando o prazo vence."""

    def __init__(self, seconds, action):
        self.seconds, self.action = seconds, action
        self.started = self.cancelled = False

    def start(self):
        self.started = True

    def cancel(self):
        self.cancelled = True


def make_parada(seconds=10):
    timers = []

    def schedule(wait_s, action):
        timers.append(FakeTimer(wait_s, action))
        return timers[-1]

    return Parada(lambda: seconds, schedule), timers


def test_pedido_faz_a_checagem_interromper_e_a_nova_execucao_zera():
    parada, _ = make_parada()
    parada.checar()
    parada.pedir()
    with pytest.raises(SourceInterrupted) as erro:
        parada.checar()
    assert erro.value.motivo == "interrompida"
    parada.iniciar()
    parada.checar()


def test_pausa_espera_no_evento_e_acaba_em_interrupcao():
    parada, _ = make_parada()
    parada.pausar(0)
    parada.pedir()
    with pytest.raises(SourceInterrupted):
        parada.pausar(60)


def test_aba_que_nao_parou_no_prazo_e_fechada():
    parada, timers = make_parada(7)
    closed = []
    with parada.aba(lambda: closed.append("aba")):
        parada.pedir()
        assert (timers[0].seconds, timers[0].started, closed) == (7, True, [])
        timers[0].action()
    assert closed == ["aba"]


def test_aba_ja_encerrada_nao_e_fechada():
    parada, timers = make_parada()
    closed = []
    with parada.aba(lambda: closed.append("aba")):
        parada.pedir()
    timers[0].action()
    assert closed == []


def test_nova_execucao_cancela_o_prazo_da_anterior():
    parada, timers = make_parada()
    parada.pedir()
    parada.iniciar()
    assert timers[0].cancelled


def test_pedido_libera_quem_espera_a_verificacao():
    parada, _ = make_parada()
    gate = VerificationGate(parada)
    waiter = threading.Thread(target=lambda: gate.wait("indeed", 60), daemon=True)
    waiter.start()
    while not gate.waiting():
        pass
    gate.interromper()
    waiter.join(2)
    assert not waiter.is_alive()


def test_espera_de_verificacao_apos_o_pedido_nao_bloqueia():
    parada, _ = make_parada()
    parada.pedir()
    VerificationGate(parada).wait("indeed", 60)
