import { useState } from "react";
import { useConjuntos, useEstatisticas, useRuns } from "../../api/hooks";
import type { Contadores, Estatisticas } from "../../api/types";
import { ErrorBox } from "../../components/ErrorBox";
import { card, inputClass, label } from "../../components/ui";
import { sourceLabel } from "../../lib/failures";
import { formatDateTime } from "../../lib/format";

const COLUNAS: { key: keyof Contadores; titulo: string }[] = [
  { key: "lidas", titulo: "Encontradas" },
  { key: "abertas", titulo: "Abertas" },
  { key: "aprovadas", titulo: "Aprovadas" },
  { key: "novas", titulo: "Novas" },
  { key: "ja_conhecidas", titulo: "Já conhecidas" },
  { key: "excluidas_palavra", titulo: "Por palavra" },
  { key: "excluidas_local", titulo: "Por local" },
  { key: "excluidas_modalidade", titulo: "Por modalidade" },
  { key: "abaixo_pontos", titulo: "Por pontos" },
];

const numero = (valor: number | null) => valor ?? "sem dados";

function Cartoes({ dados }: { dados: Estatisticas }) {
  const cartoes = [
    ...COLUNAS.map(({ key, titulo }) => ({ titulo, valor: dados.total[key] })),
    { titulo: "Duplicadas", valor: dados.duplicadas },
  ];
  return (
    <ul className="grid grid-cols-2 gap-3 sm:grid-cols-5">
      {cartoes.map((cartao) => (
        <li key={cartao.titulo} className={card}>
          <p className={label}>{cartao.titulo}</p>
          <p className="text-titulo text-grafite-900">{numero(cartao.valor)}</p>
        </li>
      ))}
    </ul>
  );
}

function TabelaPorFonte({ dados }: { dados: Estatisticas }) {
  return (
    <section className={`${card} overflow-x-auto`}>
      <table aria-label="Resultado por fonte" className="w-full text-left text-sm">
        <thead className="text-rotulo uppercase text-grafite-500">
          <tr className="text-xs uppercase text-grafite-500">
            <th className="py-1">Fonte</th>
            {COLUNAS.map(({ key, titulo }) => (
              <th key={key} className="text-right">{titulo}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {dados.fontes.map((fonte) => (
            <tr key={fonte.fonte} className="border-t border-linha-2">
              <td className="py-1 font-medium">{sourceLabel(fonte.fonte)}</td>
              {COLUNAS.map(({ key }) => (
                <td key={key} className="text-right text-dado">{numero(fonte[key])}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

export function ResumoPanel() {
  const runs = useRuns();
  const conjuntos = useConjuntos();
  const [escolha, setEscolha] = useState<number | "todas" | null>(null);
  const [conjuntoId, setConjuntoId] = useState<number | undefined>(undefined);
  const todas = escolha === "todas";
  const runId = todas ? undefined : (escolha ?? runs.data?.[0]?.id);
  const executando = runs.data?.some((run) => run.status === "executando") ?? false;
  const dados = useEstatisticas(runId, todas ? conjuntoId : undefined, executando, todas || runId !== undefined);
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <label className="flex items-center gap-2 text-dado">
          Execução
          <select
            className={inputClass}
            value={todas ? "todas" : (runId ?? "")}
            onChange={(event) => setEscolha(event.target.value === "todas" ? "todas" : Number(event.target.value))}
          >
            <option value="todas">Todas</option>
            {runs.data?.map((run) => (
              <option key={run.id} value={run.id}>
                #{run.id} · {run.conjunto || "—"} · {formatDateTime(run.inicio)}
              </option>
            ))}
          </select>
        </label>
        {todas && (
          <label className="flex items-center gap-2 text-dado">
            Conjunto
            <select
              className={inputClass}
              value={conjuntoId ?? ""}
              onChange={(event) => setConjuntoId(event.target.value ? Number(event.target.value) : undefined)}
            >
              <option value="">Todos</option>
              {conjuntos.data?.map((conjunto) => (
                <option key={conjunto.id} value={conjunto.id}>{conjunto.nome}</option>
              ))}
            </select>
          </label>
        )}
      </div>
      {(runs.isError || dados.isError) && <ErrorBox message="Não foi possível carregar as estatísticas. Verifique se a API está rodando." />}
      {runs.data?.length === 0 && <p className="text-sm text-grafite-500">Nenhuma execução ainda.</p>}
      {dados.data && (
        <>
          {dados.data.execucoes_sem_dados > 0 && (
            <p className="text-sm text-grafite-500">
              {dados.data.execucoes_sem_dados} execução(ões) anterior(es) a esta tela não registraram os descartes.
            </p>
          )}
          <Cartoes dados={dados.data} />
          <TabelaPorFonte dados={dados.data} />
        </>
      )}
    </div>
  );
}
