/**
 * GET /api/leads/export — exportação de /leads (S14, 07/12/2026).
 * Com 7.065 leads na base, o CSV saía com 1.000 (teto do PostgREST), sem aviso.
 */
import { afterEach, describe, expect, it, vi } from "vitest";

vi.mock("@/lib/supabase/api", () => ({ getServiceSupabase: vi.fn() }));

import { GET } from "./route";
import { getServiceSupabase } from "@/lib/supabase/api";
import { postgrestFalso, type OpcoesDoFalso } from "@/lib/testes/postgrest-falso";

function leads(n: number) {
  return Array.from({ length: n }, (_, i) => ({
    id: `lead-${String((i * 7919) % n).padStart(5, "0")}`,
    name: `Lead ${i}`,
    phone: `5534${String(i).padStart(9, "0")}`,
    stage: "triagem",
    channel: "manual",
    created_at: new Date(Date.UTC(2026, 0, 1) + i * 60_000).toISOString(),
  }));
}

function instalar(linhas: ReturnType<typeof leads>, opcoes?: OpcoesDoFalso) {
  const falso = postgrestFalso({ leads: linhas }, opcoes);
  vi.mocked(getServiceSupabase).mockResolvedValue(falso.cliente as never);
  return falso;
}

afterEach(() => vi.clearAllMocks());

describe("GET /api/leads/export", () => {
  it("exporta os 2.500 leads: cabeçalho + 2.500 linhas, cada telefone uma vez", async () => {
    instalar(leads(2500));
    const res = await GET();
    expect(res.status).toBe(200);
    const linhas = (await res.text()).split("\n");
    expect(linhas).toHaveLength(2501);
    const telefones = linhas.slice(1).map((l) => l.split(",")[1]);
    expect(new Set(telefones).size).toBe(2500);
  });

  it("mantém a ordem de antes: mais novo primeiro", async () => {
    instalar(leads(1200));
    const linhas = (await (await GET()).text()).split("\n").slice(1);
    const criados = linhas.map((l) => l.split(",").at(-1)!.replace(/"/g, ""));
    expect(criados).toEqual([...criados].sort().reverse());
  });

  it("erro numa página vira 500: não entrega CSV pela metade", async () => {
    instalar(leads(1500), {
      interceptar: (p) => (p.de === 1000 ? { data: null, error: { message: "timeout" } } : undefined),
    });
    const res = await GET();
    expect(res.status).toBe(500);
    expect(res.headers.get("Content-Type")).not.toContain("text/csv");
  });
});
