import { useState } from "react";
import { useConjuntos, useEstatisticas, useRuns } from "../../api/hooks";
import type { Contadores, Estatisticas, Run } from "../../api/types";
import { ErrorBox } from "../../components/ErrorBox";
import { card, inputClass } from "../../components/ui";
import { sourceLabel } from "../../lib/failures";
import { formatDateTime } from "../../lib/format";
import { GraficoBarras, Indicador } from "./Graficos";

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

const MOTIVOS: { key: keyof Contadores; titulo: string }[] = [
  { key: "ja_conhecidas", titulo: "Já conhecidas" },
  { key: "excluidas_palavra", titulo: "Por palavra" },
  { key: "excluidas_local", titulo: "Por local" },
  { key: "excluidas_modalidade", titulo: "Por modalidade" },
  { key: "abaixo_pontos", titulo: "Por pontos" },
];
const FUNIL = COLUNAS.slice(0, 4);
const EXECUCOES_NO_GRAFICO = 12;

const parte = (valor: number | null, total: number | null) =>
  valor === null || !total ? "—" : `${Math.round((valor / total) * 100)}% das encontradas`;

function Indicadores({ dados }: { dados: Estatisticas }) {
  const { lidas, aprovadas, novas } = dados.total;
  return (
    <ul className="grid grid-cols-2 gap-3 lg:grid-cols-4">
      <Indicador titulo="Encontradas" valor={lidas} detalhe={`em ${dados.execucoes} execução(ões)`} />
      <Indicador titulo="Aprovadas" valor={aprovadas} detalhe={parte(aprovadas, lidas)} />
      <Indicador titulo="Novas" valor={novas} detalhe={parte(novas, lidas)} />
      <Indicador titulo="Duplicadas" valor={dados.duplicadas} detalhe="repetidas entre fontes" />
    </ul>
  );
}

function Graficos({ dados, runs }: { dados: Estatisticas; runs: Run[] }) {
  const motivos = MOTIVOS.map(({ key, titulo }) => ({ rotulo: titulo, valor: dados.total[key] }));
  motivos.sort((a, b) => (b.valor ?? -1) - (a.valor ?? -1));
  const evolucao = runs.slice(0, EXECUCOES_NO_GRAFICO).reverse().map((run) => ({
    rotulo: `#${run.id} · ${formatDateTime(run.inicio)}`,
    valor: run.fontes.reduce((soma, fonte) => soma + fonte.lidas, 0),
  }));
  return (
    <div className="grid gap-3 lg:grid-cols-2">
      <GraficoBarras titulo="Funil da busca" legenda="Quantas vagas passam por cada etapa." barras={FUNIL.map(({ key, titulo }) => ({ rotulo: titulo, valor: dados.total[key] }))} />
      <GraficoBarras titulo="Descartes por motivo" legenda="O que mais tira vagas da lista." barras={motivos} />
      <GraficoBarras titulo="Aprovadas por fonte" barras={dados.fontes.map((fonte) => ({ rotulo: sourceLabel(fonte.fonte), valor: fonte.aprovadas }))} />
      <GraficoBarras titulo="Vagas encontradas por execução" legenda={`Últimas ${EXECUCOES_NO_GRAFICO} execuções, da mais antiga para a mais nova.`} barras={evolucao} />
    </div>
  );
}

function TabelaPorFonte({ dados }: { dados: Estatisticas }) {
  return (
    <section className={`${card} overflow-x-auto p-4`}>
      <table aria-label="Resultado por fonte" className="w-full text-left text-sm">
        <thead className="text-rotulo uppercase text-grafite-500">
          <tr className="text-xs uppercase text-grafite-500">
            <th className="py-2">Fonte</th>
            {COLUNAS.map(({ key, titulo }) => (
              <th key={key} className="text-right">{titulo}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {dados.fontes.map((fonte) => (
            <tr key={fonte.fonte} className="border-t border-linha-2">
              <td className="py-2 font-medium">{sourceLabel(fonte.fonte)}</td>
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
          <Indicadores dados={dados.data} />
          <Graficos dados={dados.data} runs={runs.data ?? []} />
          <TabelaPorFonte dados={dados.data} />
        </>
      )}
    </div>
  );
}
