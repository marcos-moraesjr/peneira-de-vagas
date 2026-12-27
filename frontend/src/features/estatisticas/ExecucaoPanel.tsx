import { useState } from "react";
import { useRuns, useTempos } from "../../api/hooks";
import type { FonteTempos, Tempos } from "../../api/types";
import { ErrorBox } from "../../components/ErrorBox";
import { inputClass } from "../../components/ui";
import { sourceLabel } from "../../lib/failures";
import { formatDateTime } from "../../lib/format";
import { formatarDuracao, nomeDaEtapa } from "./duracao";
import { GraficoBarras, Indicador } from "./Graficos";
import { MaisLentas, OndeVaiOTempo, VagaAVaga } from "./GraficosTempo";

function CartaoDeMeta({ titulo, ms, naMeta, metaMs }: { titulo: string; ms: number | null; naMeta: boolean | null; metaMs: number }) {
  if (ms === null || naMeta === null) return <Indicador titulo={titulo} valor={null} detalhe="nenhuma vaga aberta" />;
  const detalhe = `${naMeta ? "dentro da" : "acima da"} meta de ${formatarDuracao(metaMs)}`;
  return <Indicador titulo={titulo} valor={formatarDuracao(ms)} detalhe={detalhe} tom={naMeta ? "bom" : "ruim"} />;
}

function Fonte({ fonte, tempos }: { fonte: FonteTempos; tempos: Tempos }) {
  const nome = sourceLabel(fonte.fonte);
  const metas = { medianaMs: tempos.meta_mediana_ms, p90Ms: tempos.meta_p90_ms };
  const etapas = fonte.etapas.map((etapa) => ({
    rotulo: nomeDaEtapa(etapa.etapa),
    valor: etapa.total_ms,
    texto: `${formatarDuracao(etapa.total_ms)} · mediana ${formatarDuracao(etapa.mediana_ms)}`,
  }));
  return (
    <section className="space-y-3">
      <h2 className="text-titulo text-grafite-900">{nome}</h2>
      <ul aria-label={`Indicadores de ${nome}`} className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <CartaoDeMeta titulo="Mediana por vaga" ms={fonte.mediana_ms} naMeta={fonte.mediana_na_meta} metaMs={metas.medianaMs} />
        <CartaoDeMeta titulo="p90 por vaga" ms={fonte.p90_ms} naMeta={fonte.p90_na_meta} metaMs={metas.p90Ms} />
        <Indicador titulo="Vagas abertas" valor={fonte.vagas} detalhe="com etapa medida além de gravar" />
        <Indicador titulo="Duração total" valor={formatarDuracao(fonte.duracao_ms)} detalhe="soma dos trechos medidos" />
      </ul>
      <OndeVaiOTempo nome={nome} categorias={fonte.categorias} />
      <GraficoBarras titulo={`Tempo por etapa em ${nome}`} legenda="Total e mediana, da maior para a menor." barras={etapas} />
      {fonte.vagas > 0 && (
        <>
          <VagaAVaga nome={nome} vagas={fonte.vaga_a_vaga} metas={metas} />
          <MaisLentas nome={nome} vagas={fonte.mais_lentas} />
        </>
      )}
    </section>
  );
}

export function ExecucaoPanel() {
  const runs = useRuns();
  const [escolha, setEscolha] = useState<number | null>(null);
  const runId = escolha ?? runs.data?.[0]?.id;
  const executando = runs.data?.some((run) => run.id === runId && run.status === "executando") ?? false;
  const tempos = useTempos(runId, executando);
  const [fonteEscolhida, setFonteEscolhida] = useState<string | null>(null);
  const fontes = tempos.data?.fontes ?? [];
  const fonte = fontes.find((medida) => medida.fonte === fonteEscolhida) ?? fontes[0];
  return (
    <div className="space-y-6">
      <label className="flex items-center gap-2 text-dado">
        Execução
        <select className={inputClass} value={runId ?? ""} onChange={(event) => setEscolha(Number(event.target.value))}>
          {runs.data?.map((run) => (
            <option key={run.id} value={run.id}>
              #{run.id} · {run.conjunto || "—"} · {formatDateTime(run.inicio)}
            </option>
          ))}
        </select>
      </label>
      {fonte && (
        <label className="flex items-center gap-2 text-dado">
          Fonte
          <select className={inputClass} value={fonte.fonte} onChange={(event) => setFonteEscolhida(event.target.value)}>
            {fontes.map((medida) => (
              <option key={medida.fonte} value={medida.fonte}>{sourceLabel(medida.fonte)}</option>
            ))}
          </select>
        </label>
      )}
      {(runs.isError || tempos.isError) && <ErrorBox message="Não foi possível carregar os tempos. Verifique se a API está rodando." />}
      {runs.data?.length === 0 && <p className="text-sm text-grafite-500">Nenhuma execução ainda.</p>}
      {tempos.data?.fontes.length === 0 && <p className="text-sm text-grafite-500">Esta execução não tem tempos medidos.</p>}
      {fonte && tempos.data && <Fonte key={fonte.fonte} fonte={fonte} tempos={tempos.data} />}
    </div>
  );
}
