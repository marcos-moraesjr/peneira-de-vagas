import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { CONFIG, makeRun, makeSource, mockApi, renderWithClient } from "../../test/mockApi";
import { VagasPage } from "./VagasPage";
import { BuscaPage } from "./BuscaPage";

const keyword = { id: 1, termo: "Engenheiro Mecânico", tipo: "busca", criada_em: "2026-10-14T12:00:00+00:00" };

function setup(opts: { jobs?: unknown[]; runs?: unknown[] | (() => unknown[]); keywords?: unknown[]; page?: "vagas" | "parametros"; extra?: Record<string, unknown> } = {}) {
  const jobs = opts.jobs ?? [];
  const api = mockApi({
    "GET /api/config": CONFIG,
    "GET /api/keywords": opts.keywords ?? [keyword],
    "GET /api/jobs": () => ({ items: jobs, total: jobs.length }),
    "GET /api/runs": () => (typeof opts.runs === "function" ? opts.runs() : (opts.runs ?? [])),
    "POST /api/runs": { status: 202, json: { id: 5 } },
    "PATCH /api/jobs/1": () => ({ ...(jobs[0] as object), visto: true }),
    "POST /api/jobs/mark-seen": { atualizadas: 2 },
    ...opts.extra,
  });
  renderWithClient(opts.page === "parametros" ? <BuscaPage /> : <VagasPage />);
  return api;
}

describe("BuscaPage", () => {
  it("depois de uma busca mostra a data da última busca", async () => {
    setup({ runs: [makeRun(1, "concluida", [makeSource("gupy", { novas: 0 })])] });
    expect(await screen.findByText(/última busca/i)).toBeInTheDocument();
  });

  it("sem palavra-chave desabilita Buscar agora e explica", async () => {
    setup({ keywords: [] });
    expect(await screen.findByRole("button", { name: "Buscar agora" })).toBeDisabled();
    expect((await screen.findAllByText(/adicione ao menos uma palavra-chave/i)).length).toBeGreaterThan(0);
  });

  it("Buscar agora dispara POST /api/runs", async () => {
    const user = userEvent.setup();
    const { calls } = setup({ jobs: [] });
    const button = await screen.findByRole("button", { name: "Buscar agora" });
    await waitFor(() => expect(button).toBeEnabled());
    await user.click(button);
    await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.path === "/api/runs")).toBe(true));
  });

  it("a barra de busca não tem estado: ele vem do conjunto", async () => {
    setup({ jobs: [] });
    await screen.findByRole("button", { name: "Buscar agora" });
    expect(screen.queryByRole("combobox", { name: "Estado da busca" })).not.toBeInTheDocument();
  });

  it("vem com todas as plataformas marcadas e Buscar agora busca em todas", async () => {
    const user = userEvent.setup();
    const { calls } = setup({ jobs: [] });
    const button = await screen.findByRole("button", { name: "Buscar agora" });
    await waitFor(() => expect(button).toBeEnabled());
    for (const nome of ["LinkedIn", "Indeed", "Gupy"]) expect(screen.getByRole("checkbox", { name: nome })).toBeChecked();
    await user.click(button);
    await waitFor(() => expect(calls.find((c) => c.method === "POST" && c.path === "/api/runs")?.body).toEqual({ fontes: null }));
  });

  it("desmarcar plataformas busca só nas marcadas (mais de uma)", async () => {
    const user = userEvent.setup();
    const { calls } = setup({ jobs: [] });
    const button = await screen.findByRole("button", { name: "Buscar agora" });
    await waitFor(() => expect(button).toBeEnabled());
    await user.click(screen.getByRole("checkbox", { name: "Indeed" }));
    await user.click(button);
    await waitFor(() => expect(calls.find((c) => c.method === "POST" && c.path === "/api/runs")?.body).toEqual({ fontes: ["linkedin", "gupy"] }));
  });

  it("sem nenhuma plataforma marcada o botão fica desabilitado", async () => {
    const user = userEvent.setup();
    setup({ jobs: [] });
    const button = await screen.findByRole("button", { name: "Buscar agora" });
    await waitFor(() => expect(button).toBeEnabled());
    for (const nome of ["LinkedIn", "Indeed", "Gupy"]) await user.click(screen.getByRole("checkbox", { name: nome }));
    expect(button).toBeDisabled();
  });

  it("durante a execução mostra o andamento por fonte e bloqueia novo clique", async () => {
    setup({
      runs: [
        makeRun(5, "executando", [
          makeSource("linkedin", { status: "ok" }),
          makeSource("indeed", { status: "buscando" }),
          makeSource("gupy", { status: "aguardando" }),
        ]),
      ],
    });
    const button = await screen.findByRole("button", { name: "Buscando…" });
    expect(button).toBeDisabled();
    const progress = screen.getByRole("status");
    expect(within(progress).getByText(/LinkedIn/)).toBeInTheDocument();
    expect(within(progress).getByText(/buscando/i)).toBeInTheDocument();
    expect(within(progress).getByText(/aguardando/i)).toBeInTheDocument();
    const card = progress.parentElement?.parentElement;
    expect(card).toHaveClass("border", "border-linha", "bg-painel");
    expect(card).not.toContainElement(screen.getByRole("button", { name: "Marcar todas como vistas" }));
    expect(screen.getByRole("region", { name: "Filtros da lista" })).toContainElement(screen.getByRole("button", { name: "Marcar todas como vistas" }));
    expect(within(progress).getByText(/LinkedIn/)).toHaveClass("text-sinal-fg");
    expect(within(progress).getByText(/buscando/i)).toHaveClass("text-atencao-fg");
    expect(within(progress).getByText(/aguardando/i)).toHaveClass("text-atencao-fg");
  });

  it("Interromper pede a parada da execução em andamento", async () => {
    const user = userEvent.setup();
    const { calls } = setup({
      runs: [makeRun(5, "executando", [makeSource("linkedin", { status: "buscando" })])],
      extra: { "POST /api/runs/5/cancel": { status: 202, json: null } },
    });
    await user.click(await screen.findByRole("button", { name: "Interromper" }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.path === "/api/runs/5/cancel")).toBe(true));
  });

  it("sem execução em andamento não há botão Interromper", async () => {
    setup({ runs: [makeRun(5, "concluida", [makeSource("linkedin")])] });
    await screen.findByText(/última busca/i);
    expect(screen.queryByRole("button", { name: /interromp/i })).not.toBeInTheDocument();
  });

  it("falha de fonte aparece em destaque com motivo e ação, não como lista vazia", async () => {
    setup({
      jobs: [],
      runs: [makeRun(5, "concluida", [makeSource("linkedin", { status: "falha", motivo: "captcha", novas: 0 }), makeSource("gupy")])],
    });
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("LinkedIn");
    expect(alert).toHaveTextContent(/verificação de segurança/i);
    expect(alert).toHaveTextContent(/Chrome dedicado/);
    expect(alert).not.toHaveTextContent("Gupy");
  });

  it("falha de fonte abre um card com o detalhe retornado pela API", async () => {
    const user = userEvent.setup();
    setup({
      runs: [
        makeRun(5, "concluida", [
          makeSource("indeed", { status: "falha", motivo: "http_erro", detalhe: "Page.goto: Navigation interrupted" }),
        ]),
      ],
    });

    await user.click(await screen.findByRole("button", { name: "Ver detalhes do Indeed" }));

    const dialog = await screen.findByRole("dialog", { name: /erro no indeed/i });
    expect(dialog).toHaveTextContent("Page.goto: Navigation interrupted");
  });

  it("falha de fonte oferece retomada, que pede ao backend para continuar a mesma execução de onde parou", async () => {
    const user = userEvent.setup();
    const { calls } = setup({
      runs: [
        makeRun(5, "concluida", [
          makeSource("linkedin", { status: "falha", motivo: "interrompida", novas: 0 }),
          makeSource("indeed", { status: "falha", motivo: "interrompida", novas: 0 }),
          makeSource("gupy"),
        ]),
      ],
    });
    await user.click(await screen.findByRole("button", { name: "Retomar de onde parou" }));
    await waitFor(() => expect(calls.find((c) => c.method === "POST" && c.path === "/api/runs")?.body).toEqual({ retomar_run_id: 5 }));
  });

  it("sem falha ou com busca em andamento não há botão de retomada", async () => {
    setup({ runs: [makeRun(5, "concluida", [makeSource("gupy")])] });
    await screen.findByRole("button", { name: "Buscar agora" });
    expect(screen.queryByRole("button", { name: "Retomar de onde parou" })).not.toBeInTheDocument();
  });

  it("exibe os painéis de palavras-chave e de exclusões", async () => {
    setup({ page: "parametros" });
    expect(await screen.findByLabelText("Nova palavra-chave")).toBeInTheDocument();
    expect(screen.getByLabelText("Nova exclusão")).toBeInTheDocument();
  });

  it("deixa explícito o limite fixo de seis palavras-chave de busca", async () => {
    setup({ page: "parametros" });
    expect(await screen.findByText("Máximo de 6 palavras-chave de busca por conjunto.")).toBeInTheDocument();
  });

  it("separa as palavras da busca (query) das de ranking (pontuação) e das exclusões", async () => {
    setup({ page: "parametros" });
    expect(await screen.findByRole("region", { name: "Palavras-chave da busca" })).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Palavras-chave de ranking" })).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Exclusões" })).toBeInTheDocument();
    expect(screen.getByLabelText("Nova palavra de ranking")).toBeInTheDocument();
  });

  it("separa as palavras da busca (query) das de ranking (pontuação) e das exclusões", async () => {
    setup({ page: "parametros" });
    expect(await screen.findByRole("region", { name: "Palavras-chave da busca" })).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Palavras-chave de ranking" })).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Exclusões" })).toBeInTheDocument();
    expect(screen.getByLabelText("Nova palavra de ranking")).toBeInTheDocument();
  });
});
