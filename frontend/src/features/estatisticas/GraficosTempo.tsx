import type { FonteTempos } from "../../api/types";
import { card } from "../../components/ui";
import { formatarDuracao, nomeDaEtapa } from "./duracao";

const CATEGORIAS: { key: keyof FonteTempos["categorias"]; titulo: string; cor: string }[] = [
  { key: "espera_site", titulo: "Espera do site", cor: "bg-tempo-site" },
  { key: "pausa_ritmo", titulo: "Pausa de ritmo", cor: "bg-tempo-ritmo" },
  { key: "processamento", titulo: "Processamento", cor: "bg-tempo-processamento" },
  { key: "falha", titulo: "Falha", cor: "bg-tempo-falha" },
];

export function OndeVaiOTempo({ nome, categorias }: { nome: string; categorias: FonteTempos["categorias"] }) {
  const titulo = `Onde vai o tempo em ${nome}`;
  return (
    <section className={`${card} p-4`}>
      <h3 className="text-sm font-semibold text-grafite-900">{titulo}</h3>
      <div aria-hidden className="mt-3 flex h-4 gap-0.5 overflow-hidden rounded-selo">
        {CATEGORIAS.filter(({ key }) => categorias[key] > 0).map(({ key, titulo, cor }) => (
          <span key={key} className={cor} style={{ flexGrow: categorias[key] }} title={`${titulo}: ${formatarDuracao(categorias[key])}`} />
        ))}
      </div>
      <ul aria-label={titulo} className="mt-3 flex flex-wrap gap-x-6 gap-y-1 text-dado">
        {CATEGORIAS.map(({ key, titulo, cor }) => (
          <li key={key} className="flex items-center gap-2">
            <span aria-hidden className={`h-3 w-3 rounded-selo ${cor}`} />
            <span className="text-grafite-500">{titulo}</span>
            <span className="font-semibold tabular-nums text-grafite-900">{formatarDuracao(categorias[key])}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}

const LARGURA = 600;
const ALTURA = 160;
const MARGEM = 8;

type Metas = { medianaMs: number; p90Ms: number };

/** Um ponto por vaga, na ordem de leitura; as linhas são as metas de mediana e de p90. */
export function VagaAVaga({ nome, vagas, metas }: { nome: string; vagas: FonteTempos["vaga_a_vaga"]; metas: Metas }) {
  const titulo = `Vaga a vaga em ${nome}`;
  const maximo = Math.max(metas.p90Ms, ...vagas.map((vaga) => vaga.total_ms));
  const x = (indice: number) => MARGEM + (indice / Math.max(1, vagas.length - 1)) * (LARGURA - 2 * MARGEM);
  const y = (ms: number) => ALTURA - MARGEM - (ms / maximo) * (ALTURA - 2 * MARGEM);
  return (
    <section className={`${card} p-4`}>
      <h3 className="text-sm font-semibold text-grafite-900">{titulo}</h3>
      <p className="text-legenda text-grafite-500">
        Ordem de leitura. Linhas em {formatarDuracao(metas.medianaMs)} (mediana) e {formatarDuracao(metas.p90Ms)} (p90). Maior tempo: {formatarDuracao(maximo)}. Ponto vermelho teve falha.
      </p>
      <svg role="img" aria-label={titulo} viewBox={`0 0 ${LARGURA} ${ALTURA}`} className="mt-3 w-full">
        {[metas.medianaMs, metas.p90Ms].map((ms) => (
          <line key={ms} x1={0} x2={LARGURA} y1={y(ms)} y2={y(ms)} className="stroke-grafite-400" strokeDasharray="4 4" />
        ))}
        {vagas.map((vaga, indice) => (
          <circle key={vaga.id_da_vaga} cx={x(indice)} cy={y(vaga.total_ms)} r={4} strokeWidth={2} className={`stroke-painel ${vaga.falhou ? "fill-tempo-falha" : "fill-tempo-site"}`}>
            <title>{`Vaga ${vaga.id_da_vaga}: ${formatarDuracao(vaga.total_ms)}${vaga.falhou ? " (com falha)" : ""}`}</title>
          </circle>
        ))}
      </svg>
    </section>
  );
}

const textoDoPasso = (passo: FonteTempos["mais_lentas"][number]["etapas"][number]) =>
  `${nomeDaEtapa(passo.etapa)} ${formatarDuracao(passo.duracao_ms)}${passo.resultado === "ok" ? "" : " (falha)"}`;

export function MaisLentas({ nome, vagas }: { nome: string; vagas: FonteTempos["mais_lentas"] }) {
  const titulo = `As mais lentas em ${nome}`;
  const maximo = Math.max(1, ...vagas.map((vaga) => vaga.total_ms));
  return (
    <section className={`${card} p-4`}>
      <h3 className="text-sm font-semibold text-grafite-900">{titulo}</h3>
      <ul aria-label={titulo} className="mt-3 space-y-3 text-dado">
        {vagas.map((vaga) => (
          <li key={vaga.id_da_vaga}>
            <p className="flex justify-between gap-3">
              <span className="truncate text-grafite-500">Vaga {vaga.id_da_vaga}</span>
              <span className="font-semibold tabular-nums text-grafite-900">{formatarDuracao(vaga.total_ms)}</span>
            </p>
            <div aria-hidden className="flex h-3 gap-0.5" style={{ width: `${(vaga.total_ms / maximo) * 100}%` }}>
              {vaga.etapas.map((passo, indice) => (
                <span key={indice} title={textoDoPasso(passo)} className={passo.resultado === "ok" ? "bg-tempo-site" : "bg-tempo-falha"} style={{ flexGrow: passo.duracao_ms }} />
              ))}
            </div>
            <p className="text-legenda text-grafite-500">{vaga.etapas.map(textoDoPasso).join(" · ")}</p>
          </li>
        ))}
      </ul>
    </section>
  );
}
