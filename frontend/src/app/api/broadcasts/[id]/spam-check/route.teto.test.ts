/**
 * GET /api/broadcasts/[id]/spam-check — quem já recebeu outro disparo nas últimas 48 h
 * (S14, 07/12/2026).
 *
 * Com mais de 1.000 pendentes, a rota só olhava os 1.000 primeiros (e ainda montava um
 * `in (...)` com todos os ids numa URL só): quem recebeu ontem e estava além do corte não
 * aparecia como conflito e recebia de novo.
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";

vi.mock("@/lib/supabase/api", () => ({ getServiceSupabase: vi.fn() }));

import { GET } from "./route";
import { getServiceSupabase } from "@/lib/supabase/api";
import { postgrestFalso, type OpcoesDoFalso } from "@/lib/testes/postgrest-falso";

type Linha = Record<string, unknown>;
type Conflito = { lead_id: string; lead_phone: string; last_broadcast_id: string; last_broadcast_name: string };

const p5 = (i: number) => String(i).padStart(5, "0");
const horasAtras = (h: number) => new Date(Date.now() - h * 3_600_000).toISOString();

/**
 * Disparo "novo" com `n` pendentes. Receberam o disparo "ontem" há 5 h: os leads de índice em
 * `recentes`. Todo lead recebeu também o disparo "velho" há 30 dias (fora da janela).
 */
function base(n: number, recentes: number[]) {
  const leads: Linha[] = Array.from({ length: n }, (_, i) => ({
    id: `lead-${p5(i)}`,
    phone: `55349${p5(i)}000`,
    name: `Lead ${i}`,
  }));
  const broadcast_leads: Linha[] = [
    ...leads.map((l, i) => ({ id: `novo-${p5(i)}`, broadcast_id: "novo", lead_id: l.id, status: "pending", sent_at: null })),
    ...leads.map((l, i) => ({ id: `velho-${p5(i)}`, broadcast_id: "velho", lead_id: l.id, status: "delivered", sent_at: horasAtras(24 * 30) })),
    ...recentes.map((i) => ({ id: `ontem-${p5(i)}`, broadcast_id: "ontem", lead_id: `lead-${p5(i)}`, status: "sent", sent_at: horasAtras(5) })),
  ];
  const broadcasts: Linha[] = [
    { id: "novo", name: "Novo" },
    { id: "ontem", name: "Ontem" },
    { id: "velho", name: "Velho" },
  ];
  return { leads, broadcast_leads, broadcasts };
}

function instalar(tabelas: Record<string, Linha[]>, opcoes?: OpcoesDoFalso) {
  const falso = postgrestFalso(tabelas, opcoes);
  vi.mocked(getServiceSupabase).mockResolvedValue(falso.cliente as never);
  return falso;
}

const chamar = (id: string) =>
  GET(new NextRequest(`http://localhost/api/broadcasts/${id}/spam-check`), { params: Promise.resolve({ id }) });

afterEach(() => vi.clearAllMocks());

describe("GET /api/broadcasts/[id]/spam-check", () => {
  it("2.400 pendentes: acha o conflito do primeiro, do 1.001º e do último", async () => {
    instalar(base(2400, [0, 1000, 1700, 2399]));
    const res = await chamar("novo");
    expect(res.status).toBe(200);
    const { conflicts }: { conflicts: Conflito[] } = await res.json();
    expect(conflicts.map((c) => c.lead_id).sort()).toEqual(
      ["lead-00000", "lead-01000", "lead-01700", "lead-02399"],
    );
    expect(conflicts.every((c) => c.last_broadcast_id === "ontem" && c.last_broadcast_name === "Ontem")).toBe(true);
  });

  it("envio de 30 dias atrás não é conflito, mesmo com milhares de envios antigos", async () => {
    instalar(base(1800, []));
    const { conflicts } = await (await chamar("novo")).json();
    expect(conflicts).toEqual([]);
  });

  it("lead duplicado (mesmo telefone, outro id) que recebeu ontem conta como conflito", async () => {
    const b = base(1300, []);
    b.leads.push({ id: "lead-gemeo", phone: b.leads[1250].phone, name: "Gêmeo" });
    b.broadcast_leads.push({ id: "ontem-gemeo", broadcast_id: "ontem", lead_id: "lead-gemeo", status: "delivered", sent_at: horasAtras(3) });
    instalar(b);
    const { conflicts }: { conflicts: Conflito[] } = await (await chamar("novo")).json();
    expect(conflicts).toHaveLength(1);
    expect(conflicts[0].lead_id).toBe("lead-01250");
    expect(conflicts[0].lead_phone).toBe(b.leads[1250].phone);
  });

  it("erro numa página dos pendentes vira 500: checagem pela metade não libera o disparo", async () => {
    instalar(base(1500, [1400]), {
      interceptar: (p) =>
        p.tabela === "broadcast_leads" && p.de === 1000 ? { data: null, error: { message: "timeout" } } : undefined,
    });
    expect((await chamar("novo")).status).toBe(500);
  });

  it("disparo sem pendentes responde sem conflitos", async () => {
    instalar({ leads: [], broadcast_leads: [], broadcasts: [] });
    expect(await (await chamar("novo")).json()).toEqual({ conflicts: [] });
  });
});
