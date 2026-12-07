/**
 * POST /api/broadcasts/[id]/leads — gravação dos destinatários (S14, 07/12/2026).
 *
 * Inseria um lead por vez e ignorava erro de insert. Com o público lido por inteiro, "selecionar
 * todos" manda milhares de ids: milhares de idas ao banco e falha parcial calada. Agora grava em
 * lotes de 500 e qualquer lote que falha vira erro explícito, com quantos entraram.
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";

vi.mock("@/lib/supabase/api", () => ({ getServiceSupabase: vi.fn() }));

import { POST } from "./route";
import { getServiceSupabase } from "@/lib/supabase/api";
import { postgrestFalso, type OpcoesDoFalso } from "@/lib/testes/postgrest-falso";

type Linha = Record<string, unknown>;
const ids = (n: number) => Array.from({ length: n }, (_, i) => `lead-${String(i).padStart(5, "0")}`);

function instalar(tabelas: Record<string, Linha[]>, opcoes?: OpcoesDoFalso) {
  const todas: Record<string, Linha[]> = {
    broadcasts: [{ id: "b1", total_leads: 0 }],
    broadcast_leads: [],
    leads: [],
    deals: [],
    ...tabelas,
  };
  const falso = postgrestFalso(todas, opcoes);
  vi.mocked(getServiceSupabase).mockResolvedValue(falso.cliente as never);
  return { ...falso, tabelas: todas };
}

const chamar = (leadIds: string[]) =>
  POST(
    new NextRequest("http://localhost/api/broadcasts/b1/leads", {
      method: "POST",
      body: JSON.stringify({ lead_ids: leadIds }),
    }),
    { params: Promise.resolve({ id: "b1" }) },
  );

afterEach(() => vi.clearAllMocks());

describe("POST /api/broadcasts/[id]/leads", () => {
  it("2.300 leads entram todos, em 5 lotes (não em 2.300 idas ao banco)", async () => {
    const { pedidos, tabelas } = instalar({});
    const res = await chamar(ids(2300));
    expect(res.status).toBe(200);
    expect(await res.json()).toMatchObject({ assigned: 2300, skipped_blacklist: 0 });
    expect(tabelas.broadcast_leads).toHaveLength(2300);
    expect(new Set(tabelas.broadcast_leads.map((l) => l.lead_id)).size).toBe(2300);
    const gravacoes = pedidos.filter((p) => p.tabela === "broadcast_leads" && p.enviadas > 0);
    expect(gravacoes.map((p) => p.enviadas)).toEqual([500, 500, 500, 500, 300]);
    expect(tabelas.broadcasts[0].total_leads).toBe(2300);
  });

  it("id repetido no pedido e lead que já estava no disparo entram uma vez só", async () => {
    const { tabelas } = instalar({
      broadcast_leads: [{ id: "ja", broadcast_id: "b1", lead_id: "lead-00007" }],
    });
    const res = await chamar([...ids(1200), "lead-00003", "lead-00003"]);
    expect(await res.json()).toMatchObject({ assigned: 1199 });
    expect(tabelas.broadcast_leads).toHaveLength(1200);
    expect(tabelas.broadcasts[0].total_leads).toBe(1200);
  });

  it("quem pediu para sair (opt_out) fica de fora e é contado", async () => {
    const { tabelas } = instalar({
      leads: [
        { id: "lead-00010", opt_out: true },
        { id: "lead-01500", opt_out: true },
      ],
    });
    const res = await chamar(ids(1600));
    expect(await res.json()).toMatchObject({ assigned: 1598, skipped_blacklist: 2 });
    expect(tabelas.broadcast_leads.some((l) => l.lead_id === "lead-01500")).toBe(false);
  });

  it("lote que falha vira 500 com quantos entraram; o total do disparo reflete o que foi gravado", async () => {
    let lote = 0;
    const { tabelas } = instalar(
      {},
      {
        interceptar: (p) =>
          p.tabela === "broadcast_leads" && p.enviadas > 0 && ++lote === 3
            ? { data: null, error: { message: "violates foreign key" } }
            : undefined,
      },
    );
    const res = await chamar(ids(2300));
    expect(res.status).toBe(500);
    const corpo = await res.json();
    expect(corpo.assigned).toBe(1000);
    expect(corpo.error).toMatch(/1\.?000 de 2\.?300/);
    expect(corpo.error).toContain("violates foreign key");
    expect(tabelas.broadcasts[0].total_leads).toBe(1000);
  });
});
