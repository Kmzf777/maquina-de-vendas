/**
 * GET /api/broadcasts/[id]/leads — destinatários do disparo (S14, 07/12/2026).
 * Disparo com mais de 1.000 destinatários mostrava só 1.000 na tela de detalhe.
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";

vi.mock("@/lib/supabase/api", () => ({ getServiceSupabase: vi.fn() }));

import { GET } from "./route";
import { getServiceSupabase } from "@/lib/supabase/api";
import { postgrestFalso, type OpcoesDoFalso } from "@/lib/testes/postgrest-falso";

type Linha = { id: string; broadcast_id: string; lead_id: string; sent_at: string | null };

function destinatarios(n: number, broadcastId: string): Linha[] {
  return Array.from({ length: n }, (_, i) => ({
    id: `${broadcastId}-bl-${String(i).padStart(5, "0")}`,
    broadcast_id: broadcastId,
    lead_id: `lead-${i}`,
    // um terço ainda não enviado; os enviados fora da ordem do id
    sent_at: i % 3 === 0 ? null : new Date(Date.UTC(2026, 11, 1) + ((i * 7919) % n) * 1000).toISOString(),
  }));
}

function instalar(linhas: Linha[], opcoes?: OpcoesDoFalso) {
  const falso = postgrestFalso({ broadcast_leads: linhas }, opcoes);
  vi.mocked(getServiceSupabase).mockResolvedValue(falso.cliente as never);
  return falso;
}

const chamar = (id: string) =>
  GET(new NextRequest(`http://localhost/api/broadcasts/${id}/leads`), { params: Promise.resolve({ id }) });

afterEach(() => vi.clearAllMocks());

describe("GET /api/broadcasts/[id]/leads", () => {
  it("disparo com 2.300 destinatários devolve os 2.300, só os dele, sem repetir", async () => {
    instalar([...destinatarios(2300, "b1"), ...destinatarios(1200, "b2")]);
    const res = await chamar("b1");
    expect(res.status).toBe(200);
    const corpo: Linha[] = await res.json();
    expect(corpo).toHaveLength(2300);
    expect(new Set(corpo.map((l) => l.id)).size).toBe(2300);
    expect(corpo.every((l) => l.broadcast_id === "b1")).toBe(true);
  });

  it("mantém a ordem da tela: não enviados primeiro, depois os enviados mais recentes", async () => {
    instalar(destinatarios(1500, "b1"));
    const corpo: Linha[] = await (await chamar("b1")).json();
    const primeiroEnviado = corpo.findIndex((l) => l.sent_at !== null);
    expect(primeiroEnviado).toBe(500);
    expect(corpo.slice(0, primeiroEnviado).every((l) => l.sent_at === null)).toBe(true);
    const datas = corpo.slice(primeiroEnviado).map((l) => Date.parse(l.sent_at!));
    expect(datas).toEqual([...datas].sort((a, b) => b - a));
  });

  it("erro numa página vira 500, não lista pela metade", async () => {
    instalar(destinatarios(1500, "b1"), {
      interceptar: (p) => (p.de === 1000 ? { data: null, error: { message: "timeout" } } : undefined),
    });
    expect((await chamar("b1")).status).toBe(500);
  });
});
