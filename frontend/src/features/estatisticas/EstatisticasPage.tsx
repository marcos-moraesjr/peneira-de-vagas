import { useState } from "react";
import { ExecucaoPanel } from "./ExecucaoPanel";
import { ResumoPanel } from "./ResumoPanel";

const SUB_ABAS = [
  { id: "geral", label: "Geral" },
  { id: "execucao", label: "Execução" },
] as const;

export function EstatisticasPage() {
  const [aba, setAba] = useState<(typeof SUB_ABAS)[number]["id"]>("geral");
  return (
    <div className="space-y-4">
      <div role="tablist" aria-label="Estatísticas" className="flex w-fit overflow-hidden rounded-botao border border-linha bg-painel">
        {SUB_ABAS.map((item) => (
          <button
            key={item.id}
            role="tab"
            type="button"
            aria-selected={aba === item.id}
            onClick={() => setAba(item.id)}
            className={`px-3.5 py-1.5 text-dado font-semibold ${aba === item.id ? "bg-grafite-900 text-painel" : "text-grafite-500"}`}
          >
            {item.label}
          </button>
        ))}
      </div>
      {aba === "geral" ? <ResumoPanel /> : <ExecucaoPanel />}
    </div>
  );
}
