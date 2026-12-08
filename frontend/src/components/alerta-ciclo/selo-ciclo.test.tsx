/**
 * @vitest-environment jsdom
 *
 * Selo "Passou do ciclo" no card do quadro (H63). O selo lê a mesma leitura do grupo da fila.
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";

const estado = { abertos: new Set<string>() };
vi.mock("@/components/alerta-ciclo/use-alerta-ciclo", () => ({
  useLeadsPassouDoCiclo: () => estado.abertos,
}));
vi.mock("@/components/vendedor-select", () => ({ useVendedores: () => [], nomeDoVendedor: () => null }));

import { SeloCiclo } from "@/components/alerta-ciclo/selo-ciclo";
import { DealCard } from "@/components/deals/deal-card";
import type { Deal } from "@/lib/types";

afterEach(() => { cleanup(); estado.abertos = new Set(); });

const card = (leadId: string): Deal =>
  ({
    id: "D1", lead_id: leadId, pipeline_id: "p", stage_id: "S1", title: "Carlos", value: 0, stage: "novo",
    category: null, expected_close_date: null, assigned_to: null, closed_at: null, lost_reason: null,
    created_at: "2026-12-06T12:00:00Z", updated_at: new Date().toISOString(),
    leads: { id: leadId, name: "Carlos", company: null, phone: "5534999990000", nome_fantasia: null, notes: null },
  }) as Deal;

describe("SeloCiclo", () => {
  it("aparece para o cliente que passou do ciclo", () => {
    estado.abertos = new Set(["L1"]);
    render(<SeloCiclo leadId="L1" />);
    expect(screen.getByText("Passou do ciclo")).toBeTruthy();
  });
  it("não aparece para quem está em dia", () => {
    estado.abertos = new Set(["L2"]);
    render(<SeloCiclo leadId="L1" />);
    expect(screen.queryByText("Passou do ciclo")).toBeNull();
  });
});

describe("DealCard com o selo", () => {
  it("o card do cliente que passou do ciclo mostra o selo", () => {
    estado.abertos = new Set(["L1"]);
    render(<DealCard deal={card("L1")} onClick={vi.fn()} />);
    expect(screen.getByText("Passou do ciclo")).toBeTruthy();
  });
  it("os outros cards ficam como estão", () => {
    render(<DealCard deal={card("L9")} onClick={vi.fn()} />);
    expect(screen.queryByText("Passou do ciclo")).toBeNull();
  });
});
