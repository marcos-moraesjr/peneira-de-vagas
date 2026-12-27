import { card } from "../../components/ui";

export type Barra = { rotulo: string; valor: number | null };

/** Barras horizontais de uma só série: o rótulo identifica a linha, o valor fica sempre escrito. */
export function GraficoBarras({ titulo, legenda, barras }: { titulo: string; legenda?: string; barras: Barra[] }) {
  const maximo = Math.max(1, ...barras.map((barra) => barra.valor ?? 0));
  return (
    <section className={`${card} p-4`}>
      <h2 className="text-sm font-semibold text-grafite-900">{titulo}</h2>
      {legenda && <p className="text-legenda text-grafite-500">{legenda}</p>}
      <ul aria-label={titulo} className="mt-3 space-y-2">
        {barras.map((barra) => (
          <li
            key={barra.rotulo}
            title={`${barra.rotulo}: ${barra.valor ?? "sem dados"}`}
            className="grid grid-cols-[8rem_1fr_4.5rem] items-center gap-3 rounded-botao text-dado hover:bg-linha-2"
          >
            <span className="truncate text-grafite-500">{barra.rotulo}</span>
            <span aria-hidden className="h-3 border-l border-linha">
              <span
                className="block h-3 rounded-r-selo bg-sinal-ponto"
                style={{ width: `${((barra.valor ?? 0) / maximo) * 100}%` }}
              />
            </span>
            <span className="text-right font-semibold tabular-nums text-grafite-900">{barra.valor ?? "sem dados"}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}

export function Indicador({ titulo, valor, detalhe }: { titulo: string; valor: number | null; detalhe: string }) {
  return (
    <li className={`${card} p-4`}>
      <p className="text-rotulo uppercase text-grafite-500">{titulo}</p>
      <p className="text-display text-grafite-900">{valor ?? "sem dados"}</p>
      <p className="text-legenda text-grafite-500">{detalhe}</p>
    </li>
  );
}
