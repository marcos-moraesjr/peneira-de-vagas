import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import { apiGet, apiSend } from "./client";
import type { Atualizacao, BrowserStatus, Config, Conjunto, DescartadasPage, Estatisticas, Tempos, Health, Job, JobsPage, Keyword, KeywordType, Logs, Run, Scanner } from "./types";

export function useHealth() {
  return useQuery({ queryKey: ["health"], queryFn: () => apiGet<Health>("/api/health") });
}

export function useConfig() {
  return useQuery({ queryKey: ["config"], queryFn: () => apiGet<Config>("/api/config"), staleTime: Infinity });
}

export function useConjuntos() {
  return useQuery({ queryKey: ["conjuntos"], queryFn: () => apiGet<Conjunto[]>("/api/conjuntos") });
}

export function useSequencia() {
  return useQuery({
    queryKey: ["sequencia"],
    queryFn: async () => (await apiGet<{ conjunto_ids: number[] }>("/api/conjuntos/sequencia")).conjunto_ids,
  });
}

/** Salva a ordem da sequência; a lista na tela muda na hora (otimista) e volta ao valor do servidor se der erro. */
export function useSaveSequencia() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (ids: number[]) => apiSend<{ conjunto_ids: number[] }>("PUT", "/api/conjuntos/sequencia", { conjunto_ids: ids }),
    onMutate: (ids) => {
      client.setQueryData<number[]>(["sequencia"], ids);
    },
    onError: () => client.invalidateQueries({ queryKey: ["sequencia"] }),
  });
}

/** Criar, renomear, ativar ou excluir um conjunto muda quais palavras valem e quais vagas aparecem: recarrega conjuntos, palavras e vagas. */
function useConjuntoMutation<T>(mutationFn: (value: T) => Promise<unknown>) {
  const client = useQueryClient();
  return useMutation({
    mutationFn,
    onSuccess: () =>
      Promise.all([
        client.invalidateQueries({ queryKey: ["conjuntos"] }),
        client.invalidateQueries({ queryKey: ["keywords"] }),
        client.invalidateQueries({ queryKey: ["jobs"] }),
      ]),
  });
}

export function useAddConjunto() {
  return useConjuntoMutation((nome: string) => apiSend<Conjunto>("POST", "/api/conjuntos", { nome }));
}

export function useRenameConjunto() {
  return useConjuntoMutation(({ id, nome }: { id: number; nome: string }) => apiSend<Conjunto>("PATCH", `/api/conjuntos/${id}`, { nome }));
}

export function useSetConjuntoEstado() {
  return useConjuntoMutation(({ id, estado }: { id: number; estado: string }) => apiSend<Conjunto>("PUT", `/api/conjuntos/${id}/estado`, { estado }));
}

export function useCopyConjunto() {
  return useConjuntoMutation(({ id, nome }: { id: number; nome: string }) => apiSend<Conjunto>("POST", `/api/conjuntos/${id}/copiar`, { nome }));
}

export function useActivateConjunto() {
  return useConjuntoMutation((id: number) => apiSend<void>("POST", `/api/conjuntos/${id}/ativar`));
}

export function useDeleteConjunto() {
  return useConjuntoMutation((id: number) => apiSend<void>("DELETE", `/api/conjuntos/${id}`));
}

export function useKeywords(tipo: KeywordType) {
  return useQuery({ queryKey: ["keywords", tipo], queryFn: () => apiGet<Keyword[]>(`/api/keywords?tipo=${tipo}`) });
}

export function useAddKeyword(tipo: KeywordType) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (termo: string) => apiSend<Keyword>("POST", "/api/keywords", { termo, tipo }),
    onSuccess: () => client.invalidateQueries({ queryKey: ["keywords"] }),
  });
}

export function useDeleteKeyword() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => apiSend<void>("DELETE", `/api/keywords/${id}`),
    onSuccess: () => client.invalidateQueries({ queryKey: ["keywords"] }),
  });
}

/** A busca em andamento, qualquer que seja o id (`null` sem nenhuma). Quando ela muda, o histórico é relido. */
export function useActiveRun() {
  const client = useQueryClient();
  const pollMs = useConfig().data?.api.poll_interval_ms;
  const query = useQuery({
    queryKey: ["runs", "ativa"],
    queryFn: () => apiGet<Run | null>("/api/runs/ativa"),
    refetchInterval: (current) => (current.state.data && pollMs ? pollMs : false),
  });
  const id = query.data?.id ?? null;
  const previous = useRef(id);
  useEffect(() => {
    if (previous.current !== id) client.invalidateQueries({ queryKey: ["runs"], exact: true });
    previous.current = id;
  }, [id, client]);
  return query;
}

/** Histórico; enquanto há busca em andamento, atualiza no intervalo da config (polling). */
export function useRuns() {
  const pollMs = useConfig().data?.api.poll_interval_ms;
  const ativa = useActiveRun().data;
  return useQuery({
    queryKey: ["runs"],
    queryFn: () => apiGet<Run[]>("/api/runs"),
    refetchInterval: (query) => ((ativa || query.state.data?.[0]?.status === "executando") && pollMs ? pollMs : false),
  });
}

export function useStartRun() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (input: { fontes?: string[] | null; retomar_run_id?: number; localidade?: string; modalidade?: string; janela_dias?: number; conjunto_ids?: number[] }) => apiSend<{ id: number }>("POST", "/api/runs", input),
    onSuccess: () => client.invalidateQueries({ queryKey: ["runs"] }),
  });
}

/** Pede a parada da execução em andamento; o polling mostra quando ela encerra. */
export function useCancelRun() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (runId: number) => apiSend<void>("POST", `/api/runs/${runId}/cancel`),
    onSettled: () => client.invalidateQueries({ queryKey: ["runs"] }),
  });
}

export function useClearRuns() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: () => apiSend<{ removidas: number }>("DELETE", "/api/runs"),
    onSuccess: () => client.invalidateQueries({ queryKey: ["runs"] }),
  });
}

export function useDeleteRun() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => apiSend<{ removidas: number }>("DELETE", `/api/runs/${id}`),
    onSuccess: () => client.invalidateQueries({ queryKey: ["runs"] }),
  });
}

export type JobFilters = {
  visto?: boolean;
  fonte?: string;
  q?: string;
  local?: string;
  conjuntoId?: number;
  todosConjuntos?: boolean;
  excluidas?: boolean;
  candidatadas?: boolean;
  resgatadas?: boolean;
  ordenar?: string;
  direcao?: "asc" | "desc";
  maxDias?: number;
  minPontos?: number;
};

/** `live`: com uma execução rodando, recarrega no intervalo da config para as vagas aparecerem conforme são gravadas. */
export function useJobs(filters: JobFilters, page: number, live = false) {
  const config = useConfig().data;
  const pageSize = config?.api.jobs_page_size;
  const pollMs = config?.api.poll_interval_ms;
  const params = new URLSearchParams();
  if (filters.visto !== undefined) params.set("visto", String(filters.visto));
  if (filters.fonte) params.set("fonte", filters.fonte);
  if (filters.q) params.set("q", filters.q);
  if (filters.local) params.set("local", filters.local);
  if (filters.conjuntoId !== undefined) params.set("conjunto_id", String(filters.conjuntoId));
  if (filters.todosConjuntos) params.set("todos_conjuntos", "true");
  if (filters.excluidas) params.set("excluidas", "true");
  if (filters.candidatadas) params.set("candidatadas", "true");
  if (filters.resgatadas) params.set("resgatadas", "true");
  if (filters.maxDias !== undefined) params.set("max_dias", String(filters.maxDias));
  if (filters.minPontos !== undefined) params.set("min_pontos", String(filters.minPontos));
  if (filters.ordenar) params.set("ordenar", filters.ordenar);
  if (filters.ordenar && filters.direcao) params.set("direcao", filters.direcao);
  if (pageSize) params.set("limit", String(pageSize));
  if (pageSize && page > 1) params.set("offset", String(pageSize * (page - 1)));
  return useQuery({
    queryKey: ["jobs", filters, page, pageSize],
    queryFn: () => apiGet<JobsPage>(`/api/jobs?${params}`),
    enabled: pageSize !== undefined,
    placeholderData: keepPreviousData,
    refetchInterval: live && pollMs ? pollMs : false,
  });
}

export function useSetSeen() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ id, visto }: { id: number; visto: boolean }) => apiSend<Job>("PATCH", `/api/jobs/${id}`, { visto }),
    // Atualização otimista: a linha muda na hora; a recarga (onSettled) confirma ou desfaz conforme o servidor.
    onMutate: async ({ id, visto }) => {
      await client.cancelQueries({ queryKey: ["jobs"] });
      client.setQueriesData<JobsPage>({ queryKey: ["jobs"] }, (page) =>
        page && { ...page, items: page.items.map((job) => (job.id === id ? { ...job, visto } : job)) },
      );
    },
    onSettled: () => client.invalidateQueries({ queryKey: ["jobs"] }),
  });
}

export function useSetExcluida() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ id, excluida }: { id: number; excluida: boolean }) => apiSend<Job>("PATCH", `/api/jobs/${id}`, { excluida }),
    onSettled: () => client.invalidateQueries({ queryKey: ["jobs"] }),
  });
}

export function useSetCandidatada() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ id, candidatada }: { id: number; candidatada: boolean }) => apiSend<Job>("PATCH", `/api/jobs/${id}`, { candidatada }),
    onSettled: () => client.invalidateQueries({ queryKey: ["jobs"] }),
  });
}

export function useMarkAllSeen() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (filters: { fonte?: string; q?: string; local?: string; max_dias?: number; min_pontos?: number; conjunto_id?: number; todos_conjuntos?: boolean; resgatadas?: boolean }) =>
      apiSend<{ atualizadas: number }>("POST", "/api/jobs/mark-seen", filters),
    onSuccess: () => client.invalidateQueries({ queryKey: ["jobs"] }),
  });
}

export function useRecalcularPontuacao() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: () => apiSend<{ atualizadas: number; total: number; excluidas: number }>("POST", "/api/jobs/recalcular"),
    onSuccess: () => client.invalidateQueries({ queryKey: ["jobs"] }),
  });
}

export function useClearJobs() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (conjuntoId?: number) =>
      apiSend<{ removidas: number }>("DELETE", conjuntoId === undefined ? "/api/jobs" : `/api/jobs?conjunto_id=${conjuntoId}`),
    onSuccess: () => client.invalidateQueries({ queryKey: ["jobs"] }),
  });
}

/** Há versão nova do app? Consulta uma vez por sessão (a API fala com o GitHub); falha vira "sem aviso". */
export function useAtualizacao() {
  return useQuery({
    queryKey: ["atualizacao"],
    queryFn: () => apiGet<Atualizacao>("/api/atualizacao"),
    staleTime: Infinity,
    retry: false,
  });
}

export function useScanners() {
  return useQuery({ queryKey: ["scanners"], queryFn: () => apiGet<Scanner[]>("/api/scanners") });
}

/** Chrome dedicado aberto/fechado; enquanto fechado, confere de novo no intervalo da config. */
export function useBrowser() {
  const pollMs = useConfig().data?.api.poll_interval_ms;
  return useQuery({
    queryKey: ["browser"],
    queryFn: () => apiGet<BrowserStatus>("/api/browser"),
    refetchInterval: (query) => (query.state.data?.aberto === false && pollMs ? pollMs : false),
  });
}

export function useOpenBrowser() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: () => apiSend<{ estado: string }>("POST", "/api/browser/open"),
    onSuccess: () => client.invalidateQueries({ queryKey: ["browser"] }),
  });
}

/** Grava a configuração editável; a resposta (valores em vigor) vira o cache de `useConfig`. */
export function useSaveConfig() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (config: Config) => apiSend<Config>("PUT", "/api/config", config),
    onSuccess: (config) => client.setQueryData(["config"], config),
  });
}

export function useRestaurarPadroes() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: () => apiSend<Config>("POST", "/api/config/restaurar-padroes"),
    onSuccess: (config) => client.setQueryData(["config"], config),
  });
}

/** Fontes esperando o usuário concluir uma verificação à mão; só consulta (em polling) durante uma execução. */
export function useVerification(enabled: boolean) {
  const pollMs = useConfig().data?.api.poll_interval_ms;
  return useQuery({
    queryKey: ["verificacao"],
    queryFn: () => apiGet<{ fontes: string[] }>("/api/verificacao"),
    enabled: enabled && pollMs !== undefined,
    refetchInterval: pollMs ?? false,
  });
}

export function useConfirmVerification() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (fonte: string) => apiSend<void>("POST", `/api/verificacao/${fonte}/confirmar`),
    onSuccess: () => client.invalidateQueries({ queryKey: ["verificacao"] }),
  });
}

/** Fim do log da aplicação (ou o da execução `execucaoId`); só relê quando a tela pede (abrir a aba ou Atualizar). */
export function useLogs(execucaoId?: number) {
  return useQuery({
    queryKey: ["logs", execucaoId ?? "geral"],
    queryFn: () => apiGet<Logs>(execucaoId === undefined ? "/api/logs" : `/api/logs?execucao_id=${execucaoId}`),
    gcTime: 0,
  });
}

/** Esvazia o log da aplicação e apaga os logs das execuções. */
export function useClearLogs() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: () => apiSend<{ execucoes_removidas: number }>("DELETE", "/api/logs"),
    onSuccess: () => client.invalidateQueries({ queryKey: ["logs"] }),
  });
}

/** Contadores de uma execução (`runId`) ou somados de todas (de um conjunto, se `conjuntoId`). */
export function useEstatisticas(runId: number | undefined, conjuntoId: number | undefined, live: boolean, enabled: boolean) {
  const pollMs = useConfig().data?.api.poll_interval_ms;
  const params = new URLSearchParams();
  if (runId !== undefined) params.set("run_id", String(runId));
  if (conjuntoId !== undefined) params.set("conjunto_id", String(conjuntoId));
  const query = params.toString();
  return useQuery({
    queryKey: ["estatisticas", runId ?? "todas", conjuntoId ?? "todos"],
    queryFn: () => apiGet<Estatisticas>(query ? `/api/estatisticas?${query}` : "/api/estatisticas"),
    enabled,
    refetchInterval: live && pollMs ? pollMs : false,
  });
}

/** Tempos por etapa de uma execução; `live` atualiza enquanto ela roda. */
export function useTempos(runId: number | undefined, live: boolean) {
  const pollMs = useConfig().data?.api.poll_interval_ms;
  return useQuery({
    queryKey: ["tempos", runId],
    queryFn: () => apiGet<Tempos>(`/api/estatisticas/tempos?run_id=${runId}`),
    enabled: runId !== undefined,
    refetchInterval: live && pollMs ? pollMs : false,
  });
}

export type FiltroCemiterio = {
  conjuntoId?: number;
  termo: string;
  fonte?: string;
  q?: string;
  local?: string;
  maxDias?: string;
  minPontos?: string;
  ordenar?: string;
  direcao?: string;
};

export function useDescartadas(filtro: FiltroCemiterio, page: number) {
  const pageSize = useConfig().data?.api.jobs_page_size;
  const params = new URLSearchParams();
  const campos = {
    conjunto_id: filtro.conjuntoId, termo: filtro.termo, fonte: filtro.fonte, q: filtro.q, local: filtro.local,
    max_dias: filtro.maxDias, min_pontos: filtro.minPontos, ordenar: filtro.ordenar, direcao: filtro.direcao,
  };
  for (const [nome, valor] of Object.entries(campos)) if (valor !== undefined && valor !== "") params.set(nome, String(valor));
  if (pageSize) params.set("limit", String(pageSize));
  if (pageSize && page > 1) params.set("offset", String(pageSize * (page - 1)));
  return useQuery({
    queryKey: ["descartadas", filtro, page, pageSize],
    queryFn: () => apiGet<DescartadasPage>(`/api/descartadas?${params}`),
    enabled: pageSize !== undefined,
    placeholderData: keepPreviousData,
  });
}

/** Tira a vaga do cemitério e a devolve à lista como nova. */
export function useResgatar() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => apiSend<Job>("POST", `/api/descartadas/${id}/resgatar`),
    onSettled: () =>
      Promise.all([client.invalidateQueries({ queryKey: ["descartadas"] }), client.invalidateQueries({ queryKey: ["jobs"] })]),
  });
}
