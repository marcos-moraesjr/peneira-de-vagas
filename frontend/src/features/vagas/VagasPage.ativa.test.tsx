import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { CONFIG, makeRun, makeSource, mockApi, renderWithClient } from "../../test/mockApi";
import { VagasPage } from "./VagasPage";

const keyword = { id: 1, termo: "Engenheiro Mecânico", tipo: "busca", criada_em: "2026-10-14T12:00:00+00:00" };

function setup(extra: Record<string, unknown>) {
  const api = mockApi({
    "GET /api/config": CONFIG,
    "GET /api/keywords": [keyword],
    "GET /api/jobs": { items: [], total: 0 },
    "POST /api/runs/3/cancel": { status: 202, json: null },
    ...extra,
  });
  renderWithClient(<VagasPage />);
  return api;
}

const antiga = makeRun(3, "executando", [makeSource("gupy", { status: "buscando" })], "Mecânica");
const recente = makeRun(4, "concluida", [makeSource("gupy")], "Tecnologia");

describe("execução ativa", () => {
  it("mostra o andamento e permite interromper mesmo sem ser a execução mais recente", async () => {
    const user = userEvent.setup();
    const { calls } = setup({ "GET /api/runs": [recente, antiga], "GET /api/runs/ativa": antiga });

    expect(await screen.findByRole("button", { name: "Buscando…" })).toBeDisabled();
    expect(screen.getByText("Buscando agora: Mecânica")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Interromper" }));

    await waitFor(() => expect(calls.some((c) => c.path === "/api/runs/3/cancel")).toBe(true));
  });

  it("mostra em cada fonte o termo atual e o percentual concluído", async () => {
    const fonte = makeSource("linkedin", { status: "buscando", termo_atual: 3, total_termos: 4, termo: "Analista de Projetos", progresso: 68 });
    const run = makeRun(3, "executando", [fonte], "Mecânica");
    setup({ "GET /api/runs": [run], "GET /api/runs/ativa": run });

    const item = await screen.findByText("LinkedIn: buscando termo 3 de 4 · 68%");
    expect(item).toHaveAttribute("title", "Analista de Projetos");
  });

  it("quando a busca termina, recarrega o histórico e libera Buscar", async () => {
    let consultas = 0;
    let acabou = false;
    setup({
      "GET /api/runs": () => [acabou ? { ...antiga, status: "concluida" } : recente],
      "GET /api/runs/ativa": () => {
        acabou = consultas++ > 0;
        return acabou ? null : antiga;
      },
    });

    expect(await screen.findByRole("button", { name: "Buscando…" })).toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole("button", { name: "Buscar agora" })).toBeEnabled());
    await waitFor(() => expect(screen.getByRole("region", { name: "Controles da busca" })).toHaveTextContent("Última busca"));
  });

  it("com o Chrome fechado, o Retomar do aviso de falha fica desabilitado", async () => {
    setup({
      "GET /api/runs": [makeRun(5, "concluida", [makeSource("linkedin", { status: "falha", motivo: "cdp_indisponivel" })])],
      "GET /api/browser": { aberto: false },
    });

    const aviso = within(await screen.findByRole("alert"));
    await waitFor(() => expect(aviso.getByRole("button", { name: "Retomar de onde parou" })).toBeDisabled());
  });
});
