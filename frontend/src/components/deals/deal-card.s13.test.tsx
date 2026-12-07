/**
 * @vitest-environment jsdom
 *
 * S13 (H11, 07/12/2026): a frente do card mostra quem é o lead, por que chegou, o ramo e uma
 * linha do que ele respondeu. Antes mostrava o título técnico gravado pelo repasse.
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";

vi.mock("@/components/vendedor-select", () => ({
  useVendedores: () => [],
  nomeDoVendedor: () => null,
}));

import { DealCard } from "./deal-card";
import type { Deal } from "@/lib/types";

const FUNIL_ATACADO = "9706a14a-3d9a-413b-bceb-26838fc2cc45";
const TITULO_TECNICO = "João Brás - bot de botões da ValerIA: lead pediu atendimento do vendedor";
const NOTA =
  "➡️ [TRANSBORDO p/ João Brás] bot de botões da ValerIA: lead pediu atendimento do vendedor. " +
  "📋 Respondeu nos botões — Ramo: atacado · Negócio: Cafeteria. Estado: QUALIFICADO pela regra.";

const card = (campos: Partial<Deal>, lead: Record<string, unknown> = {}): Deal =>
  ({
    id: "D1", lead_id: "L1", pipeline_id: FUNIL_ATACADO, stage_id: "S1", title: TITULO_TECNICO,
    value: 0, stage: "novo", category: null, expected_close_date: null, assigned_to: null,
    closed_at: null, lost_reason: null, created_at: "2026-12-06T12:00:00Z",
    updated_at: new Date().toISOString(),
    leads: { id: "L1", name: "Maria", company: "Empório X", phone: "5534999990000", nome_fantasia: null, notes: null, ...lead },
    ...campos,
  }) as Deal;

afterEach(() => cleanup());

describe("DealCard — frente do card (S13)", () => {
  it("mostra o nome do lead e o motivo em português, não o título técnico", () => {
    render(<DealCard deal={card({})} onClick={vi.fn()} />);
    expect(screen.getByText("Maria")).toBeTruthy();
    expect(screen.getByText("Pediu para falar com o vendedor")).toBeTruthy();
    expect(screen.queryByText(/bot de botões/)).toBeNull();
  });

  it("o título gravado continua acessível na dica do card", () => {
    render(<DealCard deal={card({})} onClick={vi.fn()} />);
    expect(screen.getByRole("button").getAttribute("title")).toBe(TITULO_TECNICO);
  });

  it("mostra o ramo do lead quando o card não tem categoria", () => {
    render(<DealCard deal={card({}, { segmento: "private_label" })} onClick={vi.fn()} />);
    expect(screen.getByText("Private Label")).toBeTruthy();
  });

  it("sem ramo em lugar nenhum: 'Ramo a definir'", () => {
    render(<DealCard deal={card({}, { segmento: null, stage: "novo" })} onClick={vi.fn()} />);
    expect(screen.getByText("Ramo a definir")).toBeTruthy();
  });

  it("mostra uma linha do que o lead respondeu", () => {
    render(<DealCard deal={card({}, { segmento: "atacado", notes: NOTA })} onClick={vi.fn()} />);
    expect(screen.getByText("Ramo: atacado · Negócio: Cafeteria.")).toBeTruthy();
    expect(screen.queryByText(/TRANSBORDO|QUALIFICADO pela regra/)).toBeNull();
  });

  it("card sem nota de repasse não ganha linha vazia", () => {
    render(<DealCard deal={card({}, { notes: "Ligar na sexta." })} onClick={vi.fn()} />);
    expect(screen.queryByTestId("card-resumo")).toBeNull();
  });
});
