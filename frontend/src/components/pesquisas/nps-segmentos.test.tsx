/**
 * @vitest-environment jsdom
 */
import { afterEach, describe, expect, it } from "vitest";
import { cleanup, render, screen, within } from "@testing-library/react";
import { NpsPorSegmento } from "@/components/pesquisas/nps-segmentos";
import type { ResumoNps } from "@/lib/pesquisas";

/** Bloco do NPS (S17, H59/H60): dois NPS, atacado e private label, para a aba NPS do /trafego. */

afterEach(cleanup);

const vazio: ResumoNps = {
  enviadas: 0, respondidas: 0, nps: null, media: null, promotores: 0, neutros: 0, detratores: 0,
  poucas: true, notas_baixas: [],
};

const atacado: ResumoNps = {
  enviadas: 40, respondidas: 12, nps: 25, media: 8.1, promotores: 6, neutros: 3, detratores: 3, poucas: true,
  notas_baixas: [{ lead_id: "dddd4444-x", lead_curto: "dddd4444", nome: "Pedro", data: "2026-12-04", detalhe: "nota 4 — o frete demorou" }],
};

describe("NpsPorSegmento", () => {
  it("um bloco por segmento, com nota, média e notas baixas", () => {
    render(<NpsPorSegmento nps={{ atacado, private_label: vazio }} />);
    const a = screen.getByRole("region", { name: "NPS atacado" });
    expect(within(a).getByText("25")).toBeTruthy();
    expect(within(a).getByText("8,1")).toBeTruthy();
    expect(within(a).getByText(/o frete demorou/)).toBeTruthy();
    expect(within(a).getByText(/poucas respostas: indício, não medida/i)).toBeTruthy();
    const pl = screen.getByRole("region", { name: "NPS private label" });
    expect(within(pl).getByText(/nenhuma pesquisa enviada no período/i)).toBeTruthy();
  });

  it("diz quando cada um sai", () => {
    render(<NpsPorSegmento nps={{ atacado: vazio, private_label: vazio }} />);
    expect(screen.getByText(/14 dias depois da primeira compra/i)).toBeTruthy();
    expect(screen.getByText(/45 dias depois da primeira compra/i)).toBeTruthy();
  });
});
