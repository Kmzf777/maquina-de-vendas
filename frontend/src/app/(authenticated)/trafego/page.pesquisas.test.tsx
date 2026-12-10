/**
 * @vitest-environment jsdom
 *
 * /trafego, abas "NPS" e "Perda" (S17, H57 e H67): os dois NPS (atacado e private label) e a
 * pesquisa de perda, lidos de /api/me/pesquisas com o período da tela. A tela continua abrindo em
 * "Campanhas" e não busca as pesquisas antes de a aba abrir.
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import type { ReactNode } from "react";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));
vi.mock("@/hooks/use-current-role", () => ({ useCurrentRole: () => ({ role: "admin", loading: false }) }));
vi.mock("@/components/ui/select", () => ({
  Select: ({ children }: { children: ReactNode }) => <div>{children}</div>,
  SelectTrigger: ({ children }: { children: ReactNode }) => <div>{children}</div>,
  SelectValue: () => null,
  SelectContent: () => null,
  SelectItem: () => null,
}));
vi.mock("@/components/ui/switch", () => ({
  Switch: ({ checked, "aria-label": label }: { checked: boolean; "aria-label"?: string }) => (
    <input type="checkbox" role="switch" aria-label={label} checked={checked} readOnly />
  ),
}));
vi.mock("@/components/trafego/campaign-report-table", () => ({ CampaignReportTable: () => <div>tabela-campanhas</div> }));
vi.mock("@/components/trafego/report-summary", () => ({ ReportSummaryPanel: () => null }));

import TrafegoPage from "./page";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const nps = {
  enviadas: 4, respondidas: 2, nps: 50, media: 9, promotores: 1, neutros: 1, detratores: 0, poucas: true, notas_baixas: [],
};
const pesquisas = {
  papel: "admin", dias: 30, gerada_em: "2026-12-08T12:00:00Z",
  perda: {
    enviadas: 50, respondidas: 20, sairam: 1, sem_resposta: 10, abertas: 19, taxa_resposta: 0.42, taxa_saida: 0.02,
    saida_alta: false, poucas: true, motivos: [{ code: "frete", label: "Frete", n: 8 }], concorrentes: [],
    querem_comprar: [{ lead_id: "aaaa1111-x", lead_curto: "aaaa1111", nome: "Marina", data: "2026-12-02", detalhe: "Ainda quer comprar" }],
    chamar_em: [],
  },
  nps: { atacado: nps, private_label: { ...nps, enviadas: 0 } },
  kit: { serviu: 0, mais_ou_menos: 0, nao_serviu: 0, total: 0 },
};

function stubFetch(urls: string[]) {
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    urls.push(url);
    const body = url.startsWith("/api/me/pesquisas") ? pesquisas : { rows: [], total: {}, channel_subtotals: {} };
    return { ok: true, status: 200, json: async () => body };
  }));
}

describe("TrafegoPage — abas NPS e Perda", () => {
  it("abre em Campanhas; a aba NPS busca as pesquisas com o período e mostra os dois NPS", async () => {
    const urls: string[] = [];
    stubFetch(urls);
    render(<TrafegoPage />);
    expect(screen.getByRole("button", { name: "Campanhas" }).getAttribute("aria-pressed")).toBe("true");
    await vi.waitFor(() => expect(screen.getByText("tabela-campanhas")).toBeTruthy());
    expect(urls.some((u) => u.startsWith("/api/me/pesquisas"))).toBe(false);

    fireEvent.click(screen.getByRole("button", { name: "NPS" }));
    await vi.waitFor(() => expect(screen.getByRole("region", { name: "NPS atacado" })).toBeTruthy());
    expect(screen.getByRole("region", { name: "NPS private label" })).toBeTruthy();
    expect(urls).toContain("/api/me/pesquisas?dias=30");
    expect(screen.queryByText("tabela-campanhas")).toBeNull();
    expect(screen.queryByRole("region", { name: "Pesquisa de perda" })).toBeNull();
  });

  it("a aba Perda mostra os números da pesquisa de perda, sem as listas de quem chamar", async () => {
    const urls: string[] = [];
    stubFetch(urls);
    render(<TrafegoPage />);
    fireEvent.click(screen.getByRole("button", { name: "Perda" }));
    await vi.waitFor(() => expect(screen.getByRole("region", { name: "Pesquisa de perda" })).toBeTruthy());
    expect(screen.getByText("Frete")).toBeTruthy();
    expect(screen.queryByRole("list", { name: "Querem comprar" })).toBeNull();
    expect(screen.queryByRole("region", { name: "NPS atacado" })).toBeNull();
  });
});
