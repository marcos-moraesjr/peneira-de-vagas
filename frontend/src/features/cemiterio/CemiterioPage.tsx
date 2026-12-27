import { useState } from "react";
import { useConfig, useConjuntos, useDescartadas, useResgatar } from "../../api/hooks";
import type { DescartadasPage } from "../../api/types";
import { CabecalhoOrdenavel } from "../../components/CabecalhoOrdenavel";
import { ErrorBox } from "../../components/ErrorBox";
import { FiltrosVaga, SEM_FILTROS, campoFiltro, type FiltrosDeVaga } from "../../components/FiltrosVaga";
import { nextSort, type Direction, type SortState } from "../../lib/sort";
import { PontosBar } from "../../components/PontosBar";
import { SourceBadge } from "../../components/SourceBadge";
import { buttonSecondary, inputClass } from "../../components/ui";
import { formatDateTime, timeAgo } from "../../lib/format";

type Vaga = DescartadasPage["items"][number];

// Mesma tabela de Buscar vagas: layout fixo, larguras somam 100%.
type Coluna = "titulo" | "empresa" | "conjunto" | "termos_exclusao" | "descartada_em" | "fonte" | "pontos";

const COLUNAS: { label: string; column: Coluna; width: string; first: Direction }[] = [
  { label: "Vaga", column: "titulo", width: "w-[24%]", first: "asc" },
  { label: "Empresa", column: "empresa", width: "w-[15%]", first: "asc" },
  { label: "Conjunto", column: "conjunto", width: "w-[12%]", first: "asc" },
  { label: "Barrada por", column: "termos_exclusao", width: "w-[14%]", first: "asc" },
  { label: "Descartada", column: "descartada_em", width: "w-[11%]", first: "desc" },
  { label: "Plataforma", column: "fonte", width: "w-[9%]", first: "asc" },
  { label: "Pontos", column: "pontos", width: "w-[9%]", first: "desc" },
];
const cell = "px-3 py-2 align-middle break-words";

function Linha({ vaga, onResgatar, disabled }: { vaga: Vaga; onResgatar: () => void; disabled: boolean }) {
  return (
    <tr className="text-[13px] text-grafite-700">
      <td className={`${cell} text-center`}>
        <button
          type="button"
          aria-label={`Resgatar ${vaga.titulo}`}
          title="Resgatar para a lista"
          disabled={disabled}
          onClick={onResgatar}
          className="rounded-botao px-2 py-1 text-grafite-500 hover:bg-linha-2 hover:text-grafite-900"
        >
          ↩
        </button>
      </td>
      <td className={cell}>
        <a href={vaga.link} target="_blank" rel="noopener noreferrer" className="line-clamp-2 font-semibold text-grafite-900 hover:underline">
          {vaga.titulo}
        </a>
      </td>
      <td className={cell}>{vaga.empresa || "—"}</td>
      <td className={cell}>{vaga.conjunto}</td>
      <td className={cell}>
        <div className="flex flex-wrap gap-1">
          {vaga.termos_exclusao.split(", ").map((termo) => (
            <span key={termo} className="rounded-selo bg-atencao-bg px-1.5 py-0.5 text-legenda text-atencao-fg">{termo}</span>
          ))}
        </div>
      </td>
      <td className={`${cell} whitespace-nowrap text-legenda`} title={formatDateTime(vaga.descartada_em)}>{timeAgo(vaga.descartada_em)}</td>
      <td className={cell}><SourceBadge fonte={vaga.fonte} /></td>
      <td className={cell}><PontosBar pontos={vaga.pontos} parcial={vaga.parcial} /></td>
    </tr>
  );
}

type TabelaProps = {
  vagas: Vaga[];
  onResgatar: (id: number) => void;
  disabled: boolean;
  sort: SortState<Coluna>;
  onSort: (column: Coluna) => void;
};

function Tabela({ vagas, onResgatar, disabled, sort, onSort }: TabelaProps) {
  return (
    <div className="max-h-[65vh] overflow-y-auto rounded-painel border border-linha bg-painel">
      <table aria-label="Cemitério" className="w-full table-fixed text-left text-sm">
        <thead className="sticky top-0 z-10 border-b border-linha bg-linha-2 text-rotulo uppercase text-grafite-700">
          <tr>
            <th scope="col" className="w-[6%] px-3 py-3"><span className="sr-only">Ações</span></th>
            {COLUNAS.map(({ first: _, ...coluna }) => (
              <CabecalhoOrdenavel key={coluna.column} {...coluna} sort={sort} onSort={onSort} />
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-linha-2">
          {vagas.map((vaga) => (
            <Linha key={vaga.id} vaga={vaga} disabled={disabled} onResgatar={() => onResgatar(vaga.id)} />
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function CemiterioPage() {
  const conjuntos = useConjuntos();
  const pageSize = useConfig().data?.api.jobs_page_size;
  const [conjuntoId, setConjuntoId] = useState<number | undefined>(undefined);
  const [termo, setTermo] = useState("");
  const [filtros, setFiltros] = useState(SEM_FILTROS);
  const [sort, setSort] = useState<SortState<Coluna>>(null);
  const [page, setPage] = useState(1);
  const dados = useDescartadas({ conjuntoId, termo, ...filtros, ordenar: sort?.column, direcao: sort?.direction }, page);
  const resgatar = useResgatar();
  const total = dados.data?.total ?? 0;
  const paginas = pageSize ? Math.max(1, Math.ceil(total / pageSize)) : 1;
  function filtrar(mudanca: Partial<FiltrosDeVaga>) {
    setFiltros((atual) => ({ ...atual, ...mudanca }));
    setPage(1);
  }
  function ordenar(column: Coluna) {
    const first = COLUNAS.find((coluna) => coluna.column === column)?.first ?? "asc";
    setSort((atual) => nextSort(atual, column, first));
    setPage(1);
  }
  return (
    <div className="space-y-4">
      <p className="text-sm text-grafite-500">
        Vagas barradas só por palavra de exclusão. Pontos com * são parciais: consideram apenas título e trecho da lista.
      </p>
      <section aria-label="Filtros do cemitério" className="space-y-2 rounded-painel border border-linha bg-painel px-4 py-3">
        <FiltrosVaga filtros={filtros} onChange={filtrar}>
        <label className={campoFiltro}>
          Conjunto
          <select
            className={`${inputClass} w-full`}
            value={conjuntoId ?? ""}
            onChange={(event) => {
              setConjuntoId(event.target.value ? Number(event.target.value) : undefined);
              setTermo("");
              setPage(1);
            }}
          >
            <option value="">Todos</option>
            {conjuntos.data?.map((conjunto) => (
              <option key={conjunto.id} value={conjunto.id}>{conjunto.nome}</option>
            ))}
          </select>
        </label>
        <label className={campoFiltro}>
          Palavra
          <select
            className={`${inputClass} w-full`}
            value={termo}
            onChange={(event) => {
              setTermo(event.target.value);
              setPage(1);
            }}
          >
            <option value="">Todas</option>
            {dados.data?.termos.map((opcao) => <option key={opcao} value={opcao}>{opcao}</option>)}
          </select>
        </label>
        </FiltrosVaga>
      </section>
      {dados.data && <p className="text-dado text-grafite-500">{total} vaga(s)</p>}
      {dados.isError && <ErrorBox message="Não foi possível carregar o cemitério. Verifique se a API está rodando." />}
      {resgatar.error && <ErrorBox message={resgatar.error.message} />}
      <Tabela vagas={dados.data?.items ?? []} disabled={resgatar.isPending} sort={sort} onSort={ordenar} onResgatar={(id) => resgatar.mutate(id)} />
      {dados.data && total === 0 && <p className="text-sm text-grafite-500">Nenhuma vaga no cemitério.</p>}
      {paginas > 1 && (
        <div className="flex items-center gap-3 text-dado">
          <button type="button" className={buttonSecondary} disabled={page <= 1} onClick={() => setPage(page - 1)}>Anterior</button>
          <span>{page} de {paginas}</span>
          <button type="button" className={buttonSecondary} disabled={page >= paginas} onClick={() => setPage(page + 1)}>Próxima</button>
        </div>
      )}
    </div>
  );
}
