import { useState } from "react";
import { useConfig, useConjuntos, useDescartadas, useResgatar } from "../../api/hooks";
import type { DescartadasPage } from "../../api/types";
import { ErrorBox } from "../../components/ErrorBox";
import { SourceBadge } from "../../components/SourceBadge";
import { buttonSecondary, card, inputClass } from "../../components/ui";
import { formatDateTime } from "../../lib/format";

type Vaga = DescartadasPage["items"][number];

function Linha({ vaga, onResgatar, disabled }: { vaga: Vaga; onResgatar: () => void; disabled: boolean }) {
  return (
    <tr className="border-t border-linha-2">
      <td className="py-1 text-dado">{vaga.parcial ? `${vaga.pontos} (parcial)` : vaga.pontos}</td>
      <td>
        <a href={vaga.link} target="_blank" rel="noreferrer" className="font-medium underline">{vaga.titulo}</a>
      </td>
      <td>{vaga.empresa}</td>
      <td><SourceBadge fonte={vaga.fonte} /></td>
      <td>{vaga.conjunto}</td>
      <td className="text-atencao-fg">{vaga.termos_exclusao}</td>
      <td className="text-grafite-500">{formatDateTime(vaga.descartada_em)}</td>
      <td className="text-right">
        <button type="button" className={buttonSecondary} aria-label={`Resgatar ${vaga.titulo}`} disabled={disabled} onClick={onResgatar}>
          Resgatar
        </button>
      </td>
    </tr>
  );
}

export function CemiterioTable() {
  const conjuntos = useConjuntos();
  const pageSize = useConfig().data?.api.jobs_page_size;
  const [conjuntoId, setConjuntoId] = useState<number | undefined>(undefined);
  const [termo, setTermo] = useState("");
  const [page, setPage] = useState(1);
  const dados = useDescartadas(conjuntoId, termo, page);
  const resgatar = useResgatar();
  const total = dados.data?.total ?? 0;
  const paginas = pageSize ? Math.max(1, Math.ceil(total / pageSize)) : 1;
  return (
    <div className="space-y-4">
      <p className="text-sm text-grafite-500">
        Vagas barradas só por palavra de exclusão. Pontuação "parcial" considera apenas título e trecho da lista.
      </p>
      <div className="flex flex-wrap items-center gap-3">
        <label className="flex items-center gap-2 text-dado">
          Conjunto
          <select
            className={inputClass}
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
        <label className="flex items-center gap-2 text-dado">
          Palavra
          <select
            className={inputClass}
            value={termo}
            onChange={(event) => {
              setTermo(event.target.value);
              setPage(1);
            }}
          >
            <option value="">Todas</option>
            {dados.data?.termos.map((item) => <option key={item} value={item}>{item}</option>)}
          </select>
        </label>
      </div>
      {dados.isError && <ErrorBox message="Não foi possível carregar o cemitério. Verifique se a API está rodando." />}
      {resgatar.error && <ErrorBox message={resgatar.error.message} />}
      <section className={`${card} overflow-x-auto`}>
        <table aria-label="Cemitério" className="w-full text-left text-sm">
          <thead className="text-rotulo uppercase text-grafite-500">
            <tr className="text-xs uppercase text-grafite-500">
              <th className="py-1">Pontos</th>
              <th>Vaga</th>
              <th>Empresa</th>
              <th>Fonte</th>
              <th>Conjunto</th>
              <th>Barrada por</th>
              <th>Descartada em</th>
              <th><span className="sr-only">Ações</span></th>
            </tr>
          </thead>
          <tbody>
            {dados.data?.items.map((vaga) => (
              <Linha key={vaga.id} vaga={vaga} disabled={resgatar.isPending} onResgatar={() => resgatar.mutate(vaga.id)} />
            ))}
          </tbody>
        </table>
        {dados.data && total === 0 && <p className="text-sm text-grafite-500">Nenhuma vaga no cemitério.</p>}
      </section>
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
