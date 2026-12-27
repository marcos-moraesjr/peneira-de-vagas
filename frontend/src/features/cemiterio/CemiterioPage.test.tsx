import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import App from "../../App";
import { CemiterioPage } from "./CemiterioPage";
import { CONFIG, mockApi, renderWithClient } from "../../test/mockApi";

const VAGA = {
  id: 7, conjunto_id: 1, conjunto: "Padrão", fonte: "linkedin", id_da_vaga: "x", titulo: "Mecânico Júnior", empresa: "Zeta",
  link: "https://x/7", localidade: "", modalidade: "", publicada_em: null, termos_exclusao: "junior", pontos: 9, parcial: true,
  descartada_em: "2026-10-14T12:00:00+00:00",
};

describe("aba Cemitério", () => {
  it("é uma aba da barra lateral que mostra a palavra que barrou e resgata a vaga", async () => {
    const user = userEvent.setup();
    const api = mockApi({
      "GET /api/config": CONFIG,
      "GET /api/conjuntos": [{ id: 1, nome: "Padrão", ativo: true, estado: "" }],
      "GET /api/descartadas": { items: [VAGA], total: 1, termos: ["junior"] },
      "POST /api/descartadas/7/resgatar": {},
    });
    renderWithClient(<App />);

    await user.click(screen.getByRole("tab", { name: "Cemitério" }));
    const tabela = await screen.findByRole("table", { name: "Cemitério" });
    const linha = await within(tabela).findByRole("row", { name: /Mecânico Júnior/ });
    expect(linha).toHaveTextContent("junior");
    expect(within(linha).getByTitle("Pontuação parcial")).toHaveTextContent("9*");

    await user.selectOptions(screen.getByLabelText("Palavra"), "junior");
    await waitFor(() => expect(api.calls.some((c) => c.path.includes("termo=junior"))).toBe(true));
    await user.click(await screen.findByRole("button", { name: "Resgatar Mecânico Júnior" }));
    await waitFor(() => expect(api.calls.some((c) => c.method === "POST" && c.path === "/api/descartadas/7/resgatar")).toBe(true));
  });

  it("ordena pelo cabeçalho e filtra como em Buscar vagas", async () => {
    const user = userEvent.setup();
    const api = mockApi({
      "GET /api/config": CONFIG,
      "GET /api/conjuntos": [],
      "GET /api/descartadas": { items: [VAGA], total: 1, termos: [] },
    });
    renderWithClient(<CemiterioPage />);
    const chamou = (trecho: string) => waitFor(() => expect(api.calls.some((c) => c.path.includes(trecho))).toBe(true));

    await user.click(await screen.findByRole("button", { name: "Empresa" }));
    await chamou("ordenar=empresa&direcao=asc");
    await user.click(screen.getByRole("button", { name: "Empresa" }));
    await chamou("ordenar=empresa&direcao=desc");

    await user.selectOptions(screen.getByLabelText("Fonte"), "gupy");
    await chamou("fonte=gupy");
    await user.type(screen.getByLabelText("Publicadas há no máximo (dias)"), "5");
    await chamou("max_dias=5");
    await user.type(screen.getByLabelText("Pontuação mínima"), "4");
    await chamou("min_pontos=4");
    await user.type(screen.getByLabelText("Buscar vagas"), "zeta");
    await chamou("q=zeta");
    await user.type(screen.getByLabelText("Filtrar por cidade, estado ou modalidade"), "sp");
    await chamou("local=sp");
  });
});
