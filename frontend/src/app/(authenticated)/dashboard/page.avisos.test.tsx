/**
 * @vitest-environment jsdom
 *
 * H10 (Rafael, 07/12/2026): o bloco "esperando atendimento" aparece no Dashboard. Aqui só o
 * encaixe: a página monta a prateleira de avisos no alto do conteúdo, antes dos indicadores.
 * As seções pesadas da página são dublês; a rede nunca responde (a página fica em "carregando").
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn(), replace: vi.fn() }) }));
vi.mock("@/components/dashboard/sla-table", () => ({ SlaTable: () => null }));
vi.mock("@/components/dashboard/overdue-leads-section", () => ({ OverdueLeadsSection: () => null }));
vi.mock("@/components/dashboard/online-users-section", () => ({ OnlineUsersSection: () => null }));
vi.mock("@/components/dashboard/conversions-section", () => ({ ConversionsSection: () => null }));

import DashboardPage from "./page";
import { limparRepassesEsperando, publicarRepassesEsperando } from "@/lib/repasses-store";
import type { RepassePendente } from "@/lib/repasse-popup";

beforeEach(() => {
  vi.stubGlobal("fetch", vi.fn(() => new Promise(() => {})));
});

afterEach(() => {
  cleanup();
  limparRepassesEsperando();
  vi.unstubAllGlobals();
});

describe("Dashboard: prateleira de avisos", () => {
  it("mostra o bloco 'esperando atendimento' no alto, antes de 'O motor hoje'", () => {
    publicarRepassesEsperando(
      [{ id: "r1", lead_id: "l1", primeiro_nome: "Ana", occurred_at: "2026-12-07T09:00:00-03:00" } as RepassePendente],
      Date.parse("2026-12-07T11:00:00-03:00"),
    );
    render(<DashboardPage />);
    const bloco = screen.getByRole("button", { name: /1 esperando atendimento/ });
    const motor = screen.getByText("O motor hoje");
    expect(bloco.compareDocumentPosition(motor) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.getByText("Leads repassados ao vendedor que ainda não foram atendidos.")).toBeTruthy();
  });

  it("sem ninguém esperando o Dashboard não ganha bloco", () => {
    render(<DashboardPage />);
    expect(screen.getByText("O motor hoje")).toBeTruthy();
    expect(screen.queryByText(/esperando atendimento/)).toBeNull();
  });
});
