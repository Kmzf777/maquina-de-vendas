/**
 * @vitest-environment jsdom
 *
 * H125 (Rafael, 18/12/2026): funil da Tati no /trafego. "Closer" vira "Qualificados" (a Valéria
 * repassou ao vendedor), coluna nova "Oportunidades" entre Qualificados e Clientes, e linhas
 * próprias para Mercado Livre e TikTok Shop.
 */
import { afterEach, describe, expect, it } from "vitest";
import { cleanup, render, screen, within } from "@testing-library/react";
import { CampaignReportTable, CHANNEL_STYLES, type CampaignRow } from "./campaign-report-table";
import { ReportSummaryPanel } from "./report-summary";
import { collapsedLine, type ReportSummary } from "@/lib/traffic-summary";

afterEach(cleanup);

const linha = (o: Partial<CampaignRow>): CampaignRow => ({
  channel: "Google Ads", campaign: "X", leads: 0, conversas: 0, closer: 0, oportunidades: 0, clientes: 0,
  pedidos: 0, receita: 0, frete: 0, investimento: 0, roas: null, ticket_medio: 0, conversao: 0, ...o,
});

const rows: CampaignRow[] = [
  linha({ campaign: "Leads-Search | Terceirização", leads: 28, conversas: 23, closer: 8, oportunidades: 2, investimento: 399.52 }),
  linha({ channel: "Mercado Livre", campaign: "(sem campanha)", clientes: 35, pedidos: 35, receita: 3386, conversao: null }),
  linha({ channel: "TikTok Shop", campaign: "(sem campanha)", clientes: 19, pedidos: 19, receita: 1424, conversao: null }),
];
const sub = { leads: 28, conversas: 23, closer: 8, oportunidades: 2, clientes: 0, pedidos: 0, receita: 0, investimento: 399.52, roas: null };
const total = { leads: 72, conversas: 62, closer: 17, oportunidades: 5, clientes: 73, pedidos: 73, receita: 59931.94, investimento: 828.36, roas: 0.62, conversao: 1.0139 };

const cabecalhos = () => screen.getAllByRole("columnheader").map((th) => th.textContent);

describe("tabela de campanhas (H125)", () => {
  it("Qualificados no lugar de Closer, e Oportunidades entre Qualificados e Clientes", () => {
    render(<CampaignReportTable rows={rows} total={total} subtotals={{ "Google Ads": sub }} onRowClick={() => {}} periodo />);
    const h = cabecalhos();
    expect(h).not.toContain("Closer");
    const q = h.indexOf("Qualificados");
    expect(q).toBeGreaterThan(0);
    expect(h[q + 1]).toBe("Oportunidades");
    expect(h[q + 2]).toBe("Clientes");
    expect(screen.getByText("Qualificados").getAttribute("title")).toMatch(/Valéria repassou/);
    expect(screen.getByText("Oportunidades").getAttribute("title")).toMatch(/lead bom/);
  });

  it("mostra as oportunidades na linha, no subtotal e no total", () => {
    render(<CampaignReportTable rows={rows} total={total} subtotals={{ "Google Ads": sub }} onRowClick={() => {}} periodo />);
    const terc = screen.getByText("Leads-Search | Terceirização").closest("tr")!;
    const celulas = within(terc).getAllByRole("cell").map((c) => c.textContent);
    expect(celulas.slice(2, 7)).toEqual(["28", "23", "8", "2", "0"]);
    const subtotal = screen.getByText("Subtotal · Google Ads").closest("tr")!;
    expect(within(subtotal).getAllByRole("cell").map((c) => c.textContent).slice(1, 6)).toEqual(["28", "23", "8", "2", "0"]);
    const rodape = screen.getByText("Total").closest("tr")!;
    expect(within(rodape).getAllByRole("cell").map((c) => c.textContent).slice(1, 6)).toEqual(["72", "62", "17", "5", "73"]);
  });

  it("backend antigo sem oportunidades: mostra —", () => {
    const antiga = { ...linha({ campaign: "Antiga", leads: 3 }) } as Partial<CampaignRow>;
    delete antiga.oportunidades;
    render(<CampaignReportTable rows={[antiga as CampaignRow]} onRowClick={() => {}} />);
    const tr = screen.getByText("Antiga").closest("tr")!;
    expect(within(tr).getAllByRole("cell")[5].textContent).toBe("—");
  });

  it("Mercado Livre e TikTok Shop têm linha e cor próprias, fora do cinza do Sem rastreio", () => {
    render(<CampaignReportTable rows={rows} total={total} onRowClick={() => {}} periodo />);
    expect(screen.getByText("Mercado Livre").closest("tr")!.textContent).toContain("35");
    expect(screen.getByText("TikTok Shop").closest("tr")!.textContent).toContain("19");
    expect(CHANNEL_STYLES["Mercado Livre"]).toBeTruthy();
    expect(CHANNEL_STYLES["TikTok Shop"]).toBeTruthy();
    expect(CHANNEL_STYLES["Mercado Livre"]).not.toBe(CHANNEL_STYLES["Sem rastreio"]);
    expect(CHANNEL_STYLES["TikTok Shop"]).not.toBe(CHANNEL_STYLES["Sem rastreio"]);
  });

  it("H133: o site (Shopify e Tray) também tem cor própria", () => {
    for (const canal of ["Site (Shopify)", "Site (Tray)"]) {
      expect(CHANNEL_STYLES[canal]).toBeTruthy();
      expect(CHANNEL_STYLES[canal]).not.toBe(CHANNEL_STYLES["Sem rastreio"]);
    }
  });
});

const resumo = (o: Partial<ReportSummary["funnel"]> = {}) => ({
  funnel: { leads: 72, conversas: 62, closer: 17, oportunidades: 5, clientes: 1, pedidos: 73, receita: 59931.94,
    taxa_conversa: 0.86, taxa_closer: 0.27, taxa_oportunidade: 0.29, taxa_cliente: 0.06, taxa_total: 0.01,
    gargalo: null, ...o },
  cost: { leads: 50, conversas: 42, closer: 12, oportunidades: 3, clientes: 1, investimento: 828.36, receita: 516.6,
    roas: 0.62, cpl: 16.57, custo_conversa: 19.72, custo_closer: 69.03, custo_oportunidade: 276.12, cac: 828.36 },
  channels: [],
  timing_quality: { dias_ate_compra_mediana: null, amostra_dias: 0, pedidos_por_cliente: null,
    recompra_pct: null, sem_rastreio_pct: null, nao_atribuido_pct: null },
}) as ReportSummary;

describe("resumo do funil (H125)", () => {
  it("linha recolhida fala em qualificados e oportunidades", () => {
    expect(collapsedLine(resumo(), "periodo")).toBe("72 leads → 17 qualificados → 5 oportunidades → 73 pedidos · R$ 59.931,94");
    expect(collapsedLine(resumo(), "lead")).toBe("72 leads → 62 conversas → 17 qualificados → 5 oportunidades → 1 clientes");
  });

  it("backend antigo sem oportunidades: a linha recolhida não inventa zero", () => {
    const s = resumo();
    delete (s.funnel as Partial<ReportSummary["funnel"]>).oportunidades;
    expect(collapsedLine(s, "lead")).toBe("72 leads → 62 conversas → 17 qualificados → 1 clientes");
  });

  it("o funil mostra Qualificados e Oportunidades e o custo por oportunidade", () => {
    render(<ReportSummaryPanel summary={resumo()} mode="lead" />);
    expect(screen.getAllByText("Qualificados").length).toBeGreaterThan(0);
    expect(screen.getAllByText("Oportunidades").length).toBeGreaterThan(0);
    expect(screen.queryByText("Closer")).toBeNull();
    expect(screen.getByText("Custo por oportunidade").parentElement!.textContent).toContain("R$ 276,12");
  });
});
