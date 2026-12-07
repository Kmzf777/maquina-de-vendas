/**
 * @vitest-environment jsdom
 *
 * /trafego por coorte (S15): kit separado de pedido, recompra à parte, cliente antigo fora da
 * conta, retorno com e sem o maior pedido, e o segmento dentro da campanha.
 */
import { afterEach, describe, expect, it } from "vitest";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { CoorteTable } from "./coorte-table";
import type { CoorteCabecalho, CoorteLinha, CoorteNumeros } from "@/lib/traffic-coorte";

afterEach(cleanup);

const zero: CoorteNumeros = {
  leads: 0, clientes_antigos: 0, repasse: 0, orcamento: 0, compradores: 0, compradores_kit: 0,
  compradores_pedido: 0, compradores_sem_tipo: 0, receita_kit: 0, receita_pedido: 0,
  receita_sem_tipo: 0, receita_primeira_compra: 0, receita_recompra: 0, receita: 0, frete: 0,
  vendas: 0, vendas_repetidas: 0, maior_pedido: 0,
};

const linha = (o: Partial<CoorteLinha>): CoorteLinha => ({
  ...zero, channel: "Google Ads", campaign: "X", investimento: 0, roas: null,
  roas_sem_maior_pedido: null, segmentos: {}, ...o,
});

const terceirizacao = linha({
  campaign: "Leads-Search | Terceirização", leads: 2, repasse: 1, orcamento: 1, compradores: 2,
  compradores_kit: 1, compradores_pedido: 1, receita_kit: 120, receita_pedido: 3900,
  receita_primeira_compra: 3020, receita_recompra: 1000, receita: 4020, vendas: 3, maior_pedido: 2900,
  investimento: 1000, roas: 4.02, roas_sem_maior_pedido: 1.12,
  segmentos: {
    atacado: { ...zero, leads: 1, compradores: 1, compradores_kit: 1, receita_kit: 120, receita: 120 },
    private_label: { ...zero, leads: 1, repasse: 1, compradores: 1, compradores_pedido: 1, receita_pedido: 3900, receita_recompra: 1000, receita: 3900 },
  },
});

const atacado = linha({
  campaign: "Leads-Search | Atacado", leads: 3, clientes_antigos: 2, compradores: 2,
  compradores_pedido: 1, compradores_sem_tipo: 1, receita_pedido: 8000, receita_sem_tipo: 500,
  receita: 8500, investimento: 2000, roas: 4.25, roas_sem_maior_pedido: 0.25, vendas_repetidas: 1,
});

const branding = linha({ channel: "Meta Ads", campaign: "Branding", investimento: 300, roas: 0, roas_sem_maior_pedido: 0 });

const cab: CoorteCabecalho = {
  de: "2026-09-01", ate: "2026-09-30", janela_dias: 90, idade_dias: 68, cedo_para_julgar: false,
  gasto_desde: { "Google Ads": "2026-07-10", "Meta Ads": "2026-07-18" },
};

const total = { ...zero, leads: 5, receita: 12520, investimento: 3300, roas: 3.79, roas_sem_maior_pedido: 1.37 };

function renderizar(c: CoorteCabecalho = cab) {
  render(<CoorteTable rows={[terceirizacao, atacado, branding]} total={total} subtotals={{}} coorte={c} />);
}

describe("CoorteTable", () => {
  it("kit e pedido em colunas separadas, recompra e retorno com e sem o maior pedido", () => {
    renderizar();
    const tr = screen.getByText("Leads-Search | Terceirização").closest("tr")!;
    expect(within(tr).getByTestId("kit").textContent).toBe("1 · R$ 120,00");
    expect(within(tr).getByTestId("pedido").textContent).toBe("1 · R$ 3.900,00");
    expect(within(tr).getByTestId("recompra").textContent).toBe("R$ 1.000,00");
    expect(within(tr).getByTestId("receita").textContent).toBe("R$ 4.020,00");
    expect(within(tr).getByTestId("roas").textContent).toBe("4,02x");
    expect(within(tr).getByTestId("roas-sem-maior").textContent).toBe("1,12x");
    expect(screen.getByText("Sem o maior pedido")).toBeTruthy();
  });

  it("cliente antigo e venda sem tipo aparecem à parte", () => {
    renderizar();
    const tr = screen.getByText("Leads-Search | Atacado").closest("tr")!;
    expect(within(tr).getByText("+2 já eram clientes (fora da conta)")).toBeTruthy();
    expect(within(tr).getByTestId("pedido").textContent).toBe("1 · R$ 8.000,00");
    expect(within(tr).getByTestId("sem-tipo").textContent).toBe("+1 sem tipo · R$ 500,00");
  });

  it("campanha só com gasto mostra retorno zero", () => {
    renderizar();
    const tr = screen.getByText("Branding").closest("tr")!;
    expect(within(tr).getByTestId("roas").textContent).toBe("0,0x");
    expect(within(tr).getByTestId("investimento").textContent).toBe("R$ 300,00");
  });

  it("um toque abre o segmento dentro da campanha", () => {
    renderizar();
    expect(screen.queryByText("Private label")).toBeNull();
    const abrir = screen.getByRole("button", { name: "Abrir segmentos de Leads-Search | Terceirização" });
    expect(abrir.getAttribute("aria-expanded")).toBe("false");
    fireEvent.click(abrir);
    expect(abrir.getAttribute("aria-expanded")).toBe("true");
    const pl = screen.getByText("Private label").closest("tr")!;
    expect(within(pl).getByTestId("pedido").textContent).toBe("1 · R$ 3.900,00");
    expect(within(pl).getByTestId("recompra").textContent).toBe("R$ 1.000,00");
    const at = screen.getByText("Atacado").closest("tr")!;
    expect(within(at).getByTestId("kit").textContent).toBe("1 · R$ 120,00");
    // campanha sem segmento não tem botão de abrir
    expect(screen.queryByRole("button", { name: "Abrir segmentos de Branding" })).toBeNull();
  });

  it("faixa da coorte, selo de coorte nova e total", () => {
    renderizar({ ...cab, de: "2026-11-01", ate: "2026-11-30", idade_dias: 7, cedo_para_julgar: true });
    expect(screen.getByTestId("faixa-coorte").textContent).toContain("de 01/11 a 30/11");
    expect(screen.getByTestId("selo-cedo").textContent).toBe("Cedo para julgar por venda");
    expect(screen.queryByTestId("aviso-gasto")).toBeNull();
    const tot = screen.getByText("Total").closest("tr")!;
    expect(within(tot).getByTestId("receita").textContent).toBe("R$ 12.520,00");
    expect(within(tot).getByTestId("roas-sem-maior").textContent).toBe("1,37x");
  });

  it("sem selo em coorte madura e com aviso de gasto parcial", () => {
    renderizar({ ...cab, de: "2026-07-01" });
    expect(screen.queryByTestId("selo-cedo")).toBeNull();
    expect(screen.getByTestId("aviso-gasto")).toBeTruthy();
  });
});
