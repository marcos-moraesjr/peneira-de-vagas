import type { ReactNode } from "react";
import { SOURCES, sourceLabel } from "../lib/failures";
import { inputClass } from "./ui";

export type FiltrosDeVaga = { fonte: string; q: string; local: string; maxDias: string; minPontos: string };
export const SEM_FILTROS: FiltrosDeVaga = { fonte: "", q: "", local: "", maxDias: "", minPontos: "" };
export const campoFiltro = "flex min-w-0 flex-col gap-1 text-legenda font-medium text-grafite-500";

type Props = {
  filtros: FiltrosDeVaga;
  onChange: (mudanca: Partial<FiltrosDeVaga>) => void;
  /** Seletores próprios da tela (conjunto, palavra), antes dos comuns. */
  children?: ReactNode;
};

/** Filtros de lista de vagas, iguais em Buscar vagas e no Cemitério. */
export function FiltrosVaga({ filtros, onChange, children }: Props) {
  const entrada = `${inputClass} w-full`;
  return (
    <>
      <div className="grid grid-cols-[repeat(auto-fit,minmax(11rem,1fr))] gap-3">
        {children}
        <label className={campoFiltro}>
          Fonte
          <select value={filtros.fonte} onChange={(event) => onChange({ fonte: event.target.value })} className={entrada}>
            <option value="">Todas as fontes</option>
            {SOURCES.map((source) => (
              <option key={source} value={source}>{sourceLabel(source)}</option>
            ))}
          </select>
        </label>
        <label className={campoFiltro}>
          Publicadas há no máximo (dias)
          <input type="number" min={1} value={filtros.maxDias} onChange={(event) => onChange({ maxDias: event.target.value })} className={entrada} />
        </label>
        <label className={campoFiltro}>
          Pontuação mínima
          <input type="number" min={0} value={filtros.minPontos} onChange={(event) => onChange({ minPontos: event.target.value })} className={entrada} />
        </label>
      </div>
      <div className="grid grid-cols-[repeat(auto-fit,minmax(16rem,1fr))] gap-3">
        <input aria-label="Buscar vagas" placeholder="Título ou empresa" value={filtros.q} onChange={(event) => onChange({ q: event.target.value })} className={entrada} />
        <input
          aria-label="Filtrar por cidade, estado ou modalidade"
          placeholder="Cidade, estado ou modalidade"
          value={filtros.local}
          onChange={(event) => onChange({ local: event.target.value })}
          className={entrada}
        />
      </div>
    </>
  );
}
