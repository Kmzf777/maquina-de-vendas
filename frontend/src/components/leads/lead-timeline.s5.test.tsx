/**
 * @vitest-environment jsdom
 *
 * S5 (05/12/2026): os eventos novos do histórico ("lead bom" e troca de segmento) aparecem com
 * rótulo, não com o nome cru do evento.
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { LeadTimeline } from "./lead-timeline";

function mostrar(items: unknown[]) {
  global.fetch = vi.fn(() =>
    Promise.resolve({ ok: true, status: 200, json: async () => ({ partial: [], items }) } as Response),
  ) as unknown as typeof fetch;
  return render(<LeadTimeline leadId="lead-1" />);
}

const evento = (id: string, event_type: string, old_value: string | null, new_value: string | null, metadata = {}) => ({
  kind: "evento", id, event_type, at: "2026-12-05T17:10:00Z", source: "crm", old_value, new_value, metadata,
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe("LeadTimeline — eventos da S5", () => {
  it("lead bom marcado e desmarcado, com quem fez", async () => {
    mostrar([
      evento("b2", "lead_bom", "marcado", "desmarcado", { por: "admin@cafecanastra.com" }),
      evento("b1", "lead_bom", "desmarcado", "marcado", { por: "joao@cafecanastra.com" }),
    ]);
    expect(await screen.findByText("Lead bom marcado")).toBeTruthy();
    expect(screen.getByText("Lead bom desmarcado")).toBeTruthy();
    expect(screen.getByText("por joao@cafecanastra.com")).toBeTruthy();
    expect(screen.queryByText("lead_bom")).toBeNull();
  });

  it("troca de segmento mostra de → para com rótulo, quem trocou e o card movido", async () => {
    mostrar([
      evento("s1", "segmento", "atacado", "private_label", {
        por: "joao@cafecanastra.com", fonte: "manual",
        cards: [
          { deal_id: "d1", acao: "mover", destino: "João - Private Label", feito: true },
          { deal_id: "d2", acao: "manter", destino: null, feito: true },
        ],
      }),
    ]);
    expect(await screen.findByText("Segmento alterado")).toBeTruthy();
    expect(
      screen.getByText("Atacado → Private Label · por joao@cafecanastra.com · card movido para João - Private Label"),
    ).toBeTruthy();
    expect(screen.getByText("manual")).toBeTruthy();
    expect(screen.queryByText("segmento")).toBeNull();
  });

  it("primeira classificação (sem segmento antes) e evento sem metadata", async () => {
    mostrar([evento("s2", "segmento", null, "exportacao")]);
    expect(await screen.findByText("A definir → Exportação")).toBeTruthy();
  });
});
