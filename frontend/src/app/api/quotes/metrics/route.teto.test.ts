/**
 * GET /api/quotes/metrics — cartões de /orcamento (S14, 07/12/2026).
 * Hoje são 162 orçamentos; passando de 1.000 a soma e a taxa sairiam de uma amostra cortada.
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";

vi.mock("@/lib/supabase/api", () => ({ getServiceSupabase: vi.fn() }));
vi.mock("@/lib/quotes/quotes-scope-route", () => ({
  resolverEscopoDeOrcamentos: vi.fn(async () => ({ ok: true, escopo: null })),
}));

import { GET } from "./route";
import { getServiceSupabase } from "@/lib/supabase/api";
import { postgrestFalso, type OpcoesDoFalso } from "@/lib/testes/postgrest-falso";

function orcamentos(n: number) {
  return Array.from({ length: n }, (_, i) => ({
    id: `q-${String(i).padStart(5, "0")}`,
    total: "100.00",
    status: i % 4 === 0 ? "approved" : "sent",
    quoted_at: "2026-12-01",
  }));
}

function instalar(linhas: ReturnType<typeof orcamentos>, opcoes?: OpcoesDoFalso) {
  const falso = postgrestFalso({ quotes: linhas }, opcoes);
  vi.mocked(getServiceSupabase).mockResolvedValue(falso.cliente as never);
  return falso;
}

const chamar = (qs = "") => GET(new NextRequest(`http://localhost/api/quotes/metrics?${qs}`));

afterEach(() => vi.clearAllMocks());

describe("GET /api/quotes/metrics", () => {
  it("2.300 orçamentos: quantidade, valor total e ticket médio de todos", async () => {
    instalar(orcamentos(2300));
    const res = await chamar();
    expect(res.status).toBe(200);
    const corpo = await res.json();
    expect(corpo.count).toBe(2300);
    expect(corpo.total_value).toBe(230000);
    expect(corpo.avg_value).toBe(100);
  });

  it("o filtro de situação continua valendo em todas as páginas", async () => {
    instalar(orcamentos(4400));
    const corpo = await (await chamar("status=approved")).json();
    expect(corpo.count).toBe(1100);
  });

  it("erro numa página vira 500", async () => {
    instalar(orcamentos(1500), {
      interceptar: (p) => (p.de === 1000 ? { data: null, error: { message: "timeout" } } : undefined),
    });
    expect((await chamar()).status).toBe(500);
  });
});
