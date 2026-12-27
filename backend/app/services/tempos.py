"""Tempos por etapa de cada execução: gravação e resumo."""
import math
import sqlite3
from itertools import groupby
from statistics import median

from ..sources.cronometro import Tempo
from . import runs

CATEGORIA_DA_ETAPA = {
    "conexao": "espera_site", "abrir_busca": "espera_site", "abrir_painel": "espera_site",
    "requisicao": "espera_site", "pausa_pagina": "pausa_ritmo", "pausa_ritmo": "pausa_ritmo",
    "ler_cards": "processamento", "ler_descricao": "processamento", "ler_data": "processamento",
    "filtrar_gravar": "processamento", "espera_retentativa": "falha",
}
MAIS_LENTAS = 10


def gravar(conn: sqlite3.Connection, run_id: int, fonte: str, tempos: list[Tempo]) -> None:
    conn.executemany(
        "INSERT INTO tempos_execucao (run_id, fonte, id_da_vaga, etapa, inicio_ms, duracao_ms, resultado)"
        " VALUES (?,?,?,?,?,?,?)",
        [(run_id, fonte, t.id_da_vaga, t.etapa, t.inicio_ms, t.duracao_ms, t.resultado) for t in tempos],
    )
    conn.commit()


def resumo(conn: sqlite3.Connection, run_id: int | None, meta_mediana_s: float, meta_p90_s: float) -> dict:
    """Agregados por fonte de uma execução (404 se não existe); sem `run_id`, da última que tem tempos."""
    if run_id is None:
        run_id = conn.execute("SELECT MAX(run_id) FROM tempos_execucao").fetchone()[0]
    else:
        runs.get_run(conn, run_id)
    linhas = conn.execute(
        "SELECT fonte, id_da_vaga, etapa, inicio_ms, duracao_ms, resultado FROM tempos_execucao"
        " WHERE run_id=? ORDER BY fonte, rowid", (run_id,),
    ).fetchall()
    metas = (round(meta_mediana_s * 1000), round(meta_p90_s * 1000))
    fontes = [_resumo_da_fonte(fonte, list(grupo), *metas) for fonte, grupo in groupby(linhas, lambda l: l["fonte"])]
    return {"run_id": run_id, "meta_mediana_ms": metas[0], "meta_p90_ms": metas[1], "fontes": fontes}


def _resumo_da_fonte(fonte: str, linhas: list[sqlite3.Row], meta_mediana_ms: int, meta_p90_ms: int) -> dict:
    vagas = _vagas_abertas(linhas)
    totais = sorted(v["total_ms"] for v in vagas)
    mediana = round(median(totais)) if totais else None
    # p90 pelo posto mais próximo: é sempre o tempo de uma vaga que de fato ocorreu.
    p90 = totais[math.ceil(len(totais) * 9 / 10) - 1] if totais else None
    lentas = sorted(vagas, key=lambda v: v["total_ms"], reverse=True)[:MAIS_LENTAS]
    return {
        "fonte": fonte, "vagas": len(vagas), "mediana_ms": mediana, "p90_ms": p90,
        "mediana_na_meta": None if mediana is None else mediana <= meta_mediana_ms,
        "p90_na_meta": None if p90 is None else p90 <= meta_p90_ms,
        "duracao_ms": _duracao_total(linhas), "categorias": _categorias(linhas), "etapas": _etapas(linhas),
        "vaga_a_vaga": [{k: v[k] for k in ("id_da_vaga", "total_ms", "falhou")} for v in vagas],
        "mais_lentas": lentas,
    }


def _vagas_abertas(linhas: list[sqlite3.Row]) -> list[dict]:
    """Na ordem de leitura. Vaga só filtrada (cache ou Gupy) não foi aberta e não entra na meta."""
    por_vaga: dict[str, list[sqlite3.Row]] = {}
    for linha in linhas:
        if linha["id_da_vaga"] is not None:
            por_vaga.setdefault(linha["id_da_vaga"], []).append(linha)
    return [
        {
            "id_da_vaga": id_da_vaga,
            "total_ms": sum(p["duracao_ms"] for p in passos),
            "falhou": any(p["resultado"] != "ok" for p in passos),
            "etapas": [{k: p[k] for k in ("etapa", "duracao_ms", "resultado")} for p in passos],
        }
        for id_da_vaga, passos in por_vaga.items()
        if any(p["etapa"] != "filtrar_gravar" for p in passos)
    ]


def _duracao_total(linhas: list[sqlite3.Row]) -> int:
    """Na retomada `inicio_ms` volta a zero: soma cada trecho, sem contar o tempo parado entre eles."""
    total = comeco = fim = anterior = 0
    for linha in linhas:
        if linha["inicio_ms"] < anterior:
            total += fim - comeco
            comeco = fim = linha["inicio_ms"]
        anterior = linha["inicio_ms"]
        fim = max(fim, anterior + linha["duracao_ms"])
    return total + fim - comeco


def _categorias(linhas: list[sqlite3.Row]) -> dict[str, int]:
    """Etapa que não deu certo conta como falha, qualquer que seja a categoria dela."""
    somas = dict.fromkeys(("espera_site", "pausa_ritmo", "processamento", "falha"), 0)
    for linha in linhas:
        categoria = CATEGORIA_DA_ETAPA[linha["etapa"]] if linha["resultado"] == "ok" else "falha"
        somas[categoria] += linha["duracao_ms"]
    return somas


def _etapas(linhas: list[sqlite3.Row]) -> list[dict]:
    duracoes: dict[str, list[int]] = {}
    for linha in linhas:
        duracoes.setdefault(linha["etapa"], []).append(linha["duracao_ms"])
    etapas = [
        {"etapa": etapa, "vezes": len(ms), "mediana_ms": round(median(ms)), "total_ms": sum(ms)}
        for etapa, ms in duracoes.items()
    ]
    return sorted(etapas, key=lambda e: e["total_ms"], reverse=True)
