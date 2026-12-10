/**
 * @vitest-environment jsdom
 *
 * /trafego por coorte (S15, H43): aba nova ao lado de "Campanhas". A tela abre em "Campanhas" como
 * hoje; a aba "Por coorte" busca /api/traffic/coorte com o mesmo período e não mexe na tabela atual.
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
vi.mock("@/components/trafego/coorte-table", () => ({
  CoorteTable: ({ rows }: { rows: { campaign: string }[] }) => <div>tabela-coorte {rows.map((r) => r.campaign).join(",")}</div>,
}));

import TrafegoPage from "./page";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const parte = (campaign: string) => ({ rows: [{ campaign }], total: {}, channel_subtotals: {} });

describe("TrafegoPage — aba Por coorte", () => {
  it("abre em Campanhas e a aba Por coorte busca a coorte pela última origem (H47)", async () => {
    const urls: string[] = [];
    vi.stubGlobal("fetch", vi.fn(async (url: string) => {
      urls.push(url);
      const body = url.startsWith("/api/traffic/coorte")
        ? { coorte: { de: "2026-11-08", ate: "2026-12-07", janela_dias: 90, idade_dias: 0, cedo_para_julgar: true, gasto_desde: {} },
            atribuicao: "ultima", por_atribuicao: { primeira: parte("Pela primeira"), ultima: parte("Pela ultima") } }
        : { rows: [], total: {}, channel_subtotals: {} };
      return { ok: true, status: 200, json: async () => body };
    }));
    render(<TrafegoPage />);
    const coorte = screen.getByRole("button", { name: "Por coorte" });
    expect(coorte.getAttribute("type")).toBe("button");
    expect(coorte.getAttribute("aria-pressed")).toBe("false");
    expect(screen.getByRole("button", { name: "Campanhas" }).getAttribute("aria-pressed")).toBe("true");
    await vi.waitFor(() => expect(screen.getByText("tabela-campanhas")).toBeTruthy());
    expect(urls.some((u) => u.startsWith("/api/traffic/coorte"))).toBe(false);

    fireEvent.click(coorte);
    await vi.waitFor(() => expect(screen.getByText("tabela-coorte Pela ultima")).toBeTruthy());
    expect(urls).toContain("/api/traffic/coorte?period=30d");
    expect(screen.queryByText("tabela-campanhas")).toBeNull();
    // a chave "Por turma" é da tabela de campanhas: some na coorte
    expect(screen.queryByRole("switch", { name: "Por turma" })).toBeNull();

    // o seletor de atribuição troca sem nova consulta
    const n = urls.length;
    fireEvent.click(screen.getByRole("button", { name: "Primeira origem" }));
    expect(screen.getByText("tabela-coorte Pela primeira")).toBeTruthy();
    expect(urls.length).toBe(n);
  });
});
