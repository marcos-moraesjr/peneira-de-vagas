import { useState } from "react";
import { CemiterioTable } from "./CemiterioTable";
import { ResumoPanel } from "./ResumoPanel";

const SUBTABS = [
  { id: "resumo", label: "Resumo" },
  { id: "cemiterio", label: "Cemitério" },
] as const;

export function EstatisticasPage() {
  const [subtab, setSubtab] = useState<(typeof SUBTABS)[number]["id"]>("resumo");
  return (
    <div className="space-y-4">
      <div role="tablist" aria-label="Estatísticas" className="flex gap-1 border-b border-linha">
        {SUBTABS.map((item) => (
          <button
            key={item.id}
            role="tab"
            type="button"
            aria-selected={subtab === item.id}
            onClick={() => setSubtab(item.id)}
            className={`border-b-2 px-3 py-2 text-corpo font-medium ${subtab === item.id ? "border-grafite-900 text-grafite-900" : "border-transparent text-grafite-500 hover:text-grafite-900"}`}
          >
            {item.label}
          </button>
        ))}
      </div>
      {subtab === "resumo" ? <ResumoPanel /> : <CemiterioTable />}
    </div>
  );
}
