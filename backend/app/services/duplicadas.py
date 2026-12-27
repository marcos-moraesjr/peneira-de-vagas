"""Análise de vagas duplicadas ao fim da execução.

A deduplicação na gravação usa (fonte, id_da_vaga); a mesma vaga pode voltar com outro ID (repostagem ou
outro termo de busca). Aqui, título + empresa normalizados no mesmo conjunto identificam a duplicada,
em qualquer fonte (a mesma vaga publicada no LinkedIn e no Indeed aparece uma vez só); a primeira gravada fica e as demais são marcadas como excluídas (restauráveis)."""
import sqlite3

from .filters import normalize


def excluir_duplicadas(conn: sqlite3.Connection, conjunto_id: int, agora: str) -> int:
    """Marca `excluida=1` nas duplicadas e devolve quantas foram marcadas agora."""
    vistas: set[tuple[str, str]] = set()
    marcar: list[int] = []
    # Todos os conjuntos: vaga já exibida em qualquer conjunto (analisada ou em espera) não volta como nova.
    rows = conn.execute("SELECT id, titulo, empresa, excluida, conjunto_id FROM jobs ORDER BY id")
    for row in rows:
        chave = (normalize(row["titulo"]), normalize(row["empresa"]))
        if chave not in vistas:
            vistas.add(chave)
            continue
        if not row["excluida"] and row["conjunto_id"] == conjunto_id:
            marcar.append(row["id"])
    conn.executemany("UPDATE jobs SET excluida=1, excluida_em=? WHERE id=?", [(agora, i) for i in marcar])
    conn.commit()
    return len(marcar)
