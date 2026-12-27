import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import App from "../../App";
import { CONFIG, makeRun, makeSource, mockApi, renderWithClient } from "../../test/mockApi";
import { EstatisticasPage } from "./EstatisticasPage";

const CONTADORES = {
  lidas: 40, abertas: 12, aprovadas: 7, novas: 5, ja_conhecidas: 9,
  excluidas_palavra: 8, excluidas_local: 6, excluidas_modalidade: 4, abaixo_pontos: 3,
};
const ESTATISTICAS = { fontes: [{ fonte: "linkedin", ...CONTADORES }], total: CONTADORES, duplicadas: 2, execucoes: 1, execucoes_sem_dados: 0 };
const VAGA = {
  id: 7, conjunto_id: 1, conjunto: "Padrão", fonte: "linkedin", id_da_vaga: "x", titulo: "Mecânico Júnior", empresa: "Zeta",
  link: "https://x/7", localidade: "", modalidade: "", publicada_em: null, termos_exclusao: "junior", pontos: 9, parcial: true,
  descartada_em: "2026-10-14T12:00:00+00:00",
};
const RUNS = [makeRun(2, "concluida", [makeSource("linkedin")]), makeRun(1, "concluida", [makeSource("linkedin")])];

function rotas(extra: Record<string, unknown> = {}) {
  return mockApi({
    "GET /api/config": CONFIG,
    "GET /api/runs": RUNS,
    "GET /api/conjuntos": [{ id: 1, nome: "Padrão", ativo: true, estado: "" }],
    "GET /api/estatisticas": ESTATISTICAS,
    "GET /api/descartadas": { items: [VAGA], total: 1, termos: ["junior"] },
    "POST /api/descartadas/7/resgatar": {},
    ...extra,
  });
}

describe("EstatisticasPage", () => {
  it("abre no resumo da última execução e permite somar todas", async () => {
    const user = userEvent.setup();
    const api = rotas();
    renderWithClient(<EstatisticasPage />);

    const tabela = await screen.findByRole("table", { name: "Resultado por fonte" });
    expect(within(tabela).getByRole("row", { name: /LinkedIn/ })).toHaveTextContent(/40.*12.*7.*5.*9.*8.*6.*4.*3/);
    expect(api.calls.some((c) => c.path === "/api/estatisticas?run_id=2")).toBe(true);

    await user.selectOptions(screen.getByLabelText("Execução"), "Todas");
    await waitFor(() => expect(api.calls.some((c) => c.path === "/api/estatisticas")).toBe(true));
  });

  it("mostra 'sem dados' nos contadores de execuções antigas", async () => {
    const antigos = { ...CONTADORES, excluidas_palavra: null };
    rotas({ "GET /api/estatisticas": { ...ESTATISTICAS, total: antigos, fontes: [{ fonte: "linkedin", ...antigos }] } });
    renderWithClient(<EstatisticasPage />);

    const tabela = await screen.findByRole("table", { name: "Resultado por fonte" });
    expect(tabela).toHaveTextContent("sem dados");
  });

  it("no cemitério mostra a palavra que barrou e resgata a vaga", async () => {
    const user = userEvent.setup();
    const api = rotas();
    renderWithClient(<EstatisticasPage />);

    await user.click(screen.getByRole("tab", { name: "Cemitério" }));
    const tabela = await screen.findByRole("table", { name: "Cemitério" });
    const linha = await within(tabela).findByRole("row", { name: /Mecânico Júnior/ });
    expect(linha).toHaveTextContent("junior");
    expect(linha).toHaveTextContent("9 (parcial)");

    await user.selectOptions(screen.getByLabelText("Palavra"), "junior");
    await waitFor(() => expect(api.calls.some((c) => c.path.includes("termo=junior"))).toBe(true));
    await user.click(await screen.findByRole("button", { name: "Resgatar Mecânico Júnior" }));
    await waitFor(() => expect(api.calls.some((c) => c.method === "POST" && c.path === "/api/descartadas/7/resgatar")).toBe(true));
  });

  it("é uma aba do app", async () => {
    const user = userEvent.setup();
    rotas();
    renderWithClient(<App />);

    await user.click(screen.getByRole("tab", { name: "Estatísticas" }));

    expect(await screen.findByRole("tab", { name: "Resumo" })).toBeInTheDocument();
  });
});
