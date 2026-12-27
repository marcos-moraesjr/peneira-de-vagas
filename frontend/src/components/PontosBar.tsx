const MAX_POINTS = 10;

/** Barra de pontuação das tabelas de vagas; `parcial` = pontuada só com o card da lista. */
export function PontosBar({ pontos, parcial = false }: { pontos: number; parcial?: boolean }) {
  return (
    <div className="flex items-center gap-2" title={parcial ? "Pontuação parcial" : undefined}>
      <div className="h-1.5 flex-1 rounded-sm bg-linha-2">
        <div
          className={`h-1.5 rounded-sm ${pontos >= 7 ? "bg-barra-alta" : "bg-barra-baixa"}`}
          style={{ width: `${Math.min(100, (pontos / MAX_POINTS) * 100)}%` }}
        />
      </div>
      <span className="min-w-4 text-right text-dado text-grafite-900">{parcial ? `${pontos}*` : pontos}</span>
    </div>
  );
}
