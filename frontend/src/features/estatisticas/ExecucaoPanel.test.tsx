import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { CONFIG, makeRun, makeSource, mockApi, renderWithClient } from "../../test/mockApi";
import { EstatisticasPage } from "./EstatisticasPage";

const LINKEDIN = {
  fonte: "linkedin", vagas: 2, mediana_ms: 4200, p90_ms: 9500, mediana_na_meta: true, p90_na_meta: false,
  duracao_ms: 125000,
  categorias: { espera_site: 8000, pausa_ritmo: 3000, processamento: 1000, falha: 2000 },
  etapas: [{ etapa: "abrir_painel", vezes: 2, mediana_ms: 4000, total_ms: 8000 }],
  vaga_a_vaga: [
    { id_da_vaga: "11", total_ms: 2000, falhou: false },
    { id_da_vaga: "22", total_ms: 9500, falhou: true },
  ],
  mais_lentas: [
    { id_da_vaga: "22", total_ms: 9500, falhou: true, etapas: [{ etapa: "abrir_painel", duracao_ms: 9500, resultado: "falha" }] },
  ],
};
const TEMPOS = { run_id: 2, meta_mediana_ms: 5000, meta_p90_ms: 7000, fontes: [LINKEDIN] };
const RUNS = [makeRun(2, "concluida", [makeSource("linkedin")]), makeRun(1, "concluida", [makeSource("linkedin")])];

async function abrirExecucao(tempos: unknown = TEMPOS) {
  const user = userEvent.setup();
  const api = mockApi({
    "GET /api/config": CONFIG,
    "GET /api/runs": RUNS,
    "GET /api/conjuntos": [],
    "GET /api/estatisticas": { fontes: [], total: {}, duplicadas: 0, execucoes: 0, execucoes_sem_dados: 0 },
    "GET /api/estatisticas/tempos": tempos,
  });
  renderWithClient(<EstatisticasPage />);
  await user.click(screen.getByRole("tab", { name: "Execução" }));
  return { user, api };
}

describe("Estatísticas > Execução", () => {
  it("mostra os cartões de cada fonte comparados com a meta", async () => {
    await abrirExecucao();

    const cartoes = await screen.findByRole("list", { name: "Indicadores de LinkedIn" });
    const textos = within(cartoes).getAllByRole("listitem").map((li) => li.textContent);
    expect(textos).toEqual([
      "Mediana por vaga4,2 sdentro da meta de 5,0 s",
      "p90 por vaga9,5 sacima da meta de 7,0 s",
      "Vagas abertas2com etapa medida além de gravar",
      "Duração total2 min 5 ssoma dos trechos medidos",
    ]);
  });

  it("mostra onde vai o tempo, as etapas, cada vaga e as mais lentas", async () => {
    await abrirExecucao();

    const categorias = await screen.findByRole("list", { name: "Onde vai o tempo em LinkedIn" });
    expect(within(categorias).getAllByRole("listitem").map((li) => li.textContent)).toEqual([
      "Espera do site8,0 s", "Pausa de ritmo3,0 s", "Processamento1,0 s", "Falha2,0 s",
    ]);
    const etapas = screen.getByRole("list", { name: "Tempo por etapa em LinkedIn" });
    expect(etapas).toHaveTextContent("Abrir painel8,0 s · mediana 4,0 s");
    const pontos = screen.getByRole("img", { name: "Vaga a vaga em LinkedIn" });
    expect([...pontos.querySelectorAll("circle title")].map((t) => t.textContent)).toEqual([
      "Vaga 11: 2,0 s", "Vaga 22: 9,5 s (com falha)",
    ]);
    const lentas = screen.getByRole("list", { name: "As mais lentas em LinkedIn" });
    expect(lentas).toHaveTextContent("Vaga 22");
    expect(lentas).toHaveTextContent("Abrir painel 9,5 s (falha)");
  });

  it("consulta a última execução e troca pelo seletor", async () => {
    const { user, api } = await abrirExecucao();
    await screen.findByRole("list", { name: "Indicadores de LinkedIn" });
    expect(api.calls.some((c) => c.path === "/api/estatisticas/tempos?run_id=2")).toBe(true);

    await user.selectOptions(screen.getByLabelText("Execução"), "1");

    await vi.waitFor(() => expect(api.calls.some((c) => c.path === "/api/estatisticas/tempos?run_id=1")).toBe(true));
  });

  it("exibe uma fonte por vez e troca pelo seletor de fonte", async () => {
    const { user } = await abrirExecucao({ ...TEMPOS, fontes: [LINKEDIN, { ...LINKEDIN, fonte: "indeed" }] });
    await screen.findByRole("list", { name: "Indicadores de LinkedIn" });
    expect(screen.queryByRole("list", { name: "Indicadores de Indeed" })).not.toBeInTheDocument();

    await user.selectOptions(screen.getByLabelText("Fonte"), "indeed");

    expect(screen.getByRole("list", { name: "Indicadores de Indeed" })).toBeInTheDocument();
    expect(screen.queryByRole("list", { name: "Indicadores de LinkedIn" })).not.toBeInTheDocument();
  });

  it("avisa quando a execução não tem tempos medidos", async () => {
    await abrirExecucao({ ...TEMPOS, fontes: [] });

    expect(await screen.findByText("Esta execução não tem tempos medidos.")).toBeInTheDocument();
  });
});
