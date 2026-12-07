/**
 * GET /api/campaigns/stats — painel de campanhas (S14, 07/12/2026).
 * Em 90 dias há 1.427 envios de disparo: com um pedido só o painel contava 1.000 e a taxa de
 * resposta saía de uma amostra cortada.
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";

vi.mock("@/lib/supabase/api", () => ({ getServiceSupabase: vi.fn() }));

import { GET } from "./route";
import { getServiceSupabase } from "@/lib/supabase/api";
import { APP_ENV } from "@/lib/env";
import { postgrestFalso, type OpcoesDoFalso } from "@/lib/testes/postgrest-falso";

type Linha = Record<string, unknown>;
const diasAtras = (d: number, i = 0) => new Date(Date.now() - d * 86_400_000 + i * 1000).toISOString();
const p5 = (i: number) => String(i).padStart(5, "0");

function base() {
  // 2.400 envios nos últimos 20 dias; 600 responderam; 300 falharam (não contam como feitos).
  const broadcast_leads: Linha[] = Array.from({ length: 2400 }, (_, i) => ({
    id: `bl-${p5(i)}`,
    sent_at: diasAtras(20, i),
    status: i < 300 ? "failed" : i % 2 ? "sent" : "delivered",
    first_replied_at: i >= 1800 ? diasAtras(19, i) : null,
  }));
  // 1.700 mensagens de cadência no período.
  const messages: Linha[] = Array.from({ length: 1700 }, (_, i) => ({
    id: `m-${p5(i)}`,
    sent_by: "cadence",
    created_at: diasAtras(10, i),
  }));
  // 1.300 inscrições ativas + 400 encerradas; 3 campanhas ativas.
  const campaign_enrollments: Linha[] = Array.from({ length: 1700 }, (_, i) => ({
    id: `e-${p5(i)}`,
    status: i < 1300 ? "active" : "completed",
    env_tag: APP_ENV,
  }));
  const campaigns: Linha[] = [1, 2, 3].map((i) => ({ id: `c-${i}`, status: "active", env_tag: APP_ENV }));
  return { broadcast_leads, messages, campaign_enrollments, campaigns };
}

function instalar(tabelas: Record<string, Linha[]>, opcoes?: OpcoesDoFalso) {
  const falso = postgrestFalso(tabelas, opcoes);
  vi.mocked(getServiceSupabase).mockResolvedValue(falso.cliente as never);
  return falso;
}

const chamar = (period = "30d") => GET(new NextRequest(`http://localhost/api/campaigns/stats?period=${period}`));

afterEach(() => vi.clearAllMocks());

describe("GET /api/campaigns/stats", () => {
  it("conta todos os envios, respostas e inscrições, não só os 1.000 primeiros", async () => {
    instalar(base());
    const res = await chamar();
    expect(res.status).toBe(200);
    const corpo = await res.json();
    expect(corpo.disparosFeitos).toBe(2100);
    expect(corpo.respondedCount).toBe(600);
    expect(corpo.responseRate).toBe(Math.round((600 / 2100) * 100));
    expect(corpo.leadsInFollowUp).toBe(1300);
    expect(corpo.activeCadences).toBe(3);
  });

  it("a série diária soma todas as mensagens de cadência e todas as respostas", async () => {
    instalar(base());
    const { trend }: { trend: Array<{ sent: number; responded: number }> } = await (await chamar()).json();
    expect(trend.reduce((s, d) => s + d.sent, 0)).toBe(1700);
    expect(trend.reduce((s, d) => s + d.responded, 0)).toBe(600);
  });

  it("inscrições e campanhas ativas saem por contagem no servidor, sem trazer linha", async () => {
    const { pedidos } = instalar(base());
    await chamar();
    const leuLinhas = pedidos.filter((p) => p.devolvidas > 0).map((p) => p.tabela);
    expect(leuLinhas).not.toContain("campaign_enrollments");
    expect(leuLinhas).not.toContain("campaigns");
  });

  it("erro numa página vira 500, não painel com número pela metade", async () => {
    instalar(base(), {
      interceptar: (p) =>
        p.tabela === "broadcast_leads" && p.de === 1000 ? { data: null, error: { message: "timeout" } } : undefined,
    });
    expect((await chamar()).status).toBe(500);
  });
});
