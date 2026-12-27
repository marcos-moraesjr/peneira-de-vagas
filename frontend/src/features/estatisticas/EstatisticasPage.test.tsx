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
const RUNS = [makeRun(2, "concluida", [makeSource("linkedin")]), makeRun(1, "concluida", [makeSource("linkedin")])];

function rotas(extra: Record<string, unknown> = {}) {
  return mockApi({
    "GET /api/config": CONFIG,
    "GET /api/runs": RUNS,
    "GET /api/conjuntos": [{ id: 1, nome: "Padrão", ativo: true, estado: "" }],
    "GET /api/estatisticas": ESTATISTICAS,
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

  it("desenha o funil, os descartes por motivo e a evolução por execução", async () => {
    rotas();
    renderWithClient(<EstatisticasPage />);

    const funil = await screen.findByRole("list", { name: "Funil da busca" });
    expect(within(funil).getAllByRole("listitem").map((li) => li.textContent)).toEqual([
      "Encontradas40", "Abertas12", "Aprovadas7", "Novas5",
    ]);
    const motivos = screen.getByRole("list", { name: "Descartes por motivo" });
    expect(within(motivos).getAllByRole("listitem")[0]).toHaveTextContent("Já conhecidas9");
    const evolucao = screen.getByRole("list", { name: "Vagas encontradas por execução" });
    expect(within(evolucao).getAllByRole("listitem")).toHaveLength(2);
  });

  it("é uma aba do app, sem a sub-aba de cemitério", async () => {
    const user = userEvent.setup();
    rotas();
    renderWithClient(<App />);

    await user.click(screen.getByRole("tab", { name: "Estatísticas" }));

    expect(await screen.findByRole("list", { name: "Funil da busca" })).toBeInTheDocument();
    expect(screen.queryByRole("tab", { name: "Resumo" })).not.toBeInTheDocument();
  });
});
