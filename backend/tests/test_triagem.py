from dataclasses import replace

from backend.app.services.filters import Filter
from backend.app.services.triagem import triar_detalhe, triar_lista
from backend.app.sources.types import Job


def vaga(id_da_vaga, titulo="Engenheiro Mecanico", localidade="", trecho=""):
    return Job(id=id_da_vaga, titulo=titulo, empresa="ACME", link="https://x", trecho=trecho, fonte="fake", localidade=localidade)


def so_em_pernambuco(settings):
    return replace(settings, busca=replace(settings.busca, localidades=["Pernambuco"]))


def filtro():
    return Filter(["mecanico"], ["junior"], 3, 1, 3)


def test_triagem_da_lista_separa_por_motivo_e_local_vem_antes_da_palavra(settings):
    vagas = [
        vaga("ok"),
        vaga("palavra", "Engenheiro Mecanico Junior"),
        vaga("local", "Engenheiro Mecanico Junior", localidade="Curitiba, PR"),
        vaga("sem_pontos", "Pintor"),
    ]

    r = triar_lista(vagas, filtro(), so_em_pernambuco(settings))

    assert [j.id for j in r.aprovadas] == ["ok", "sem_pontos"]
    assert [j.id for j in r.por_palavra] == ["palavra"]
    assert [j.id for j in r.por_local] == ["local"]
    assert r.por_modalidade == [] and r.abaixo_pontos == []


def test_triagem_do_detalhe_pontua_e_separa_abaixo_do_minimo(settings):
    r = triar_detalhe([vaga("ok"), vaga("sem_pontos", "Pintor"), vaga("palavra", trecho="junior")], filtro(), settings)

    assert [j.id for j in r.aprovadas] == ["ok"]
    assert r.pontos == {"ok": 3}
    assert [j.id for j in r.abaixo_pontos] == ["sem_pontos"]
    assert [j.id for j in r.por_palavra] == ["palavra"]


def test_com_resgate_por_pontos_a_palavra_so_decide_depois_do_detalhe(settings):
    flt = Filter(["mecanico"], ["junior"], 3, 1, 3, pontos_resgate=4)
    card = [vaga("x", "Mecânico Júnior")]

    assert triar_lista(card, flt, settings).aprovadas == card
    assert triar_detalhe(card, flt, settings).por_palavra == card
