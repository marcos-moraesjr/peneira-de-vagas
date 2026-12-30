import type { components } from "./schema";

type Schemas = components["schemas"];

export type Job = Schemas["JobOut"];
export type JobsPage = Schemas["JobsPage"];
export type Run = Schemas["RunOut"];
export type RunSource = Schemas["RunSourceOut"];
export type Keyword = Schemas["KeywordOut"];
export type Conjunto = Schemas["ConjuntoOut"];
export type Config = Schemas["ConfigOut"];
export type Health = Schemas["HealthOut"];

export type KeywordType = "busca" | "ranking" | "exclusao" | "empresa";
export type SeenFilter = "novas" | "todas" | "excluidas" | "candidatadas" | "resgatadas";
export type Scanner = Schemas["ScannerOut"];
export type Atualizacao = Schemas["AtualizacaoOut"];
export type Logs = Schemas["LogsOut"];
export type BrowserStatus = Schemas["BrowserOut"];
export type Estatisticas = Schemas["EstatisticasOut"];
export type Contadores = Schemas["ContadoresOut"];
export type Tempos = Schemas["TemposOut"];
export type FonteTempos = Schemas["FonteTempoOut"];
export type DescartadasPage = Schemas["DescartadasPage"];
