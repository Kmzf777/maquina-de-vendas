/**
 * GET /api/campaigns/[id]/enrollments — inscritos da campanha (S14, 07/12/2026).
 * Hoje há 0 inscrições; com a cadência ligada, campanha com mais de 1.000 inscritos viria cortada.
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";

vi.mock("@/lib/supabase/api", () => ({ getServiceSupabase: vi.fn() }));

import { GET } from "./route";
import { getServiceSupabase } from "@/lib/supabase/api";
import { postgrestFalso, type OpcoesDoFalso } from "@/lib/testes/postgrest-falso";

type Linha = { id: string; campaign_id: string; status: string; enrolled_at: string };

function inscritos(n: number, campanha: string): Linha[] {
  return Array.from({ length: n }, (_, i) => ({
    id: `${campanha}-e-${String((i * 7919) % n).padStart(5, "0")}`,
    campaign_id: campanha,
    status: i % 3 === 0 ? "completed" : "active",
    enrolled_at: new Date(Date.UTC(2026, 11, 1) + i * 1000).toISOString(),
  }));
}

function instalar(linhas: Linha[], opcoes?: OpcoesDoFalso) {
  const falso = postgrestFalso({ campaign_enrollments: linhas }, opcoes);
  vi.mocked(getServiceSupabase).mockResolvedValue(falso.cliente as never);
  return falso;
}

const chamar = (id: string, qs = "") =>
  GET(new NextRequest(`http://localhost/api/campaigns/${id}/enrollments?${qs}`), { params: Promise.resolve({ id }) });

afterEach(() => vi.clearAllMocks());

describe("GET /api/campaigns/[id]/enrollments", () => {
  it("campanha com 2.100 inscritos devolve os 2.100, só os dela, mais novo primeiro", async () => {
    instalar([...inscritos(2100, "c1"), ...inscritos(1300, "c2")]);
    const res = await chamar("c1");
    expect(res.status).toBe(200);
    const { data }: { data: Linha[] } = await res.json();
    expect(data).toHaveLength(2100);
    expect(new Set(data.map((l) => l.id)).size).toBe(2100);
    expect(data.every((l) => l.campaign_id === "c1")).toBe(true);
    const datas = data.map((l) => l.enrolled_at);
    expect(datas).toEqual([...datas].sort().reverse());
  });

  it("filtro de status vale em todas as páginas", async () => {
    instalar(inscritos(3300, "c1"));
    const { data }: { data: Linha[] } = await (await chamar("c1", "status=active")).json();
    expect(data).toHaveLength(2200);
  });

  it("erro numa página vira 500", async () => {
    instalar(inscritos(1500, "c1"), {
      interceptar: (p) => (p.de === 1000 ? { data: null, error: { message: "timeout" } } : undefined),
    });
    expect((await chamar("c1")).status).toBe(500);
  });
});
