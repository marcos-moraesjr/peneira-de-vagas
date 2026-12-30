import json

import pytest

from backend.app.services import runs


def _run(**fonte):
    base = {"fonte": "linkedin", "status": "buscando", "termo_pos": 0, "pagina_pos": 0}
    return {"termos": json.dumps(["a", "b", "c", "d"]), "fontes": [{**base, **fonte}]}


@pytest.mark.parametrize("fonte,esperado", [
    ({}, (1, "a", 0)),
    ({"termo_pos": 2, "pagina_pos": 3}, (3, "c", 65)),
    ({"termo_pos": 4}, (4, "d", 100)),
    ({"status": "ok", "termo_pos": 1}, (4, "d", 100)),
])
def test_progresso_conta_termos_concluidos_e_paginas_do_termo_atual(fonte, esperado):
    source = runs.com_progresso(_run(**fonte), max_paginas=5)["fontes"][0]

    assert (source["termo_atual"], source["termo"], source["progresso"]) == esperado
    assert source["total_termos"] == 4


def test_execucao_sem_termos_gravados_nao_tem_progresso():
    source = runs.com_progresso({**_run(), "termos": None}, max_paginas=5)["fontes"][0]

    assert "progresso" not in source
