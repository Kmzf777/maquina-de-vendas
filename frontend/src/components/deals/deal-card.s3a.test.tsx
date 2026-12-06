/**
 * @vitest-environment jsdom
 *
 * S3a (K8, E17): no funil "João - Degustação" o card sem segmento mostra "A definir".
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";

vi.mock("@/components/vendedor-select", () => ({
  useVendedores: () => [],
  nomeDoVendedor: () => null,
}));

import { DealCard } from "./deal-card";
import { PIPELINE_DEGUSTACAO } from "@/lib/degustacao";
import type { Deal } from "@/lib/types";

const card = (campos: Partial<Deal>): Deal =>
  ({
    id: "D1", lead_id: "L1", pipeline_id: PIPELINE_DEGUSTACAO, stage_id: "S1", title: "Empório X - Degustação",
    value: 0, stage: "kit_enviado", category: null, expected_close_date: null, assigned_to: null,
    closed_at: null, lost_reason: null, created_at: "2026-12-06T12:00:00Z",
    updated_at: new Date().toISOString(), ...campos,
  }) as Deal;

afterEach(() => cleanup());

describe("DealCard — segmento no funil de Degustação", () => {
  it("o id do funil é o mesmo do backend", () => {
    expect(PIPELINE_DEGUSTACAO).toBe("28512569-84d4-4319-ac3d-d4eef6843027");
  });

  it("sem segmento mostra 'A definir'", () => {
    render(<DealCard deal={card({})} onClick={vi.fn()} />);
    expect(screen.getByText("A definir")).toBeTruthy();
  });

  it("com segmento mostra o segmento, e não 'A definir'", () => {
    render(<DealCard deal={card({ category: "private_label" })} onClick={vi.fn()} />);
    expect(screen.getByText("Private Label")).toBeTruthy();
    expect(screen.queryByText("A definir")).toBeNull();
  });

  it("fora da Degustação, card sem categoria continua sem etiqueta", () => {
    render(<DealCard deal={card({ pipeline_id: "9706a14a-3d9a-413b-bceb-26838fc2cc45" })} onClick={vi.fn()} />);
    expect(screen.queryByText("A definir")).toBeNull();
  });
});
