const umaCasa = new Intl.NumberFormat("pt-BR", { minimumFractionDigits: 1, maximumFractionDigits: 1 });

/** "4,2 s" até um minuto; depois "2 min 5 s". */
export function formatarDuracao(ms: number): string {
  if (ms < 60_000) return `${umaCasa.format(ms / 1000)} s`;
  const segundos = Math.round(ms / 1000);
  return `${Math.floor(segundos / 60)} min ${segundos % 60} s`;
}

const NOMES_DAS_ETAPAS: Record<string, string> = {
  conexao: "Conexão",
  abrir_busca: "Abrir busca",
  pausa_pagina: "Pausa da página",
  ler_cards: "Ler cartões",
  abrir_painel: "Abrir painel",
  pausa_ritmo: "Pausa de ritmo",
  espera_retentativa: "Espera para tentar de novo",
  ler_descricao: "Ler descrição",
  ler_data: "Ler data",
  filtrar_gravar: "Filtrar e gravar",
  requisicao: "Requisição",
};

export const nomeDaEtapa = (etapa: string) => NOMES_DAS_ETAPAS[etapa] ?? etapa;
