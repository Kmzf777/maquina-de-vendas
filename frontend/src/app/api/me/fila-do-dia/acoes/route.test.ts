import { afterEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";

/** POST /api/me/fila-do-dia/acoes — fatia 2 (H2): Adiar, Liguei, Encerrar. Permissão: N53. */

const sessao = vi.hoisted(() => ({ user: null as null | { id: string; app_metadata?: { role?: string } } }));
const banco = vi.hoisted(() => ({
  inseridas: [] as Array<Record<string, unknown>>,
  erroInsert: null as null | { message: string },
  janela: [{ user_id: "joao", window_start_minute: 600, window_end_minute: 960, active_weekdays: [1, 2, 3, 4, 5] }],
}));

vi.mock("@/lib/supabase/server", () => ({
  createClient: async () => ({ auth: { getUser: async () => ({ data: { user: sessao.user }, error: null }) } }),
}));
vi.mock("@/lib/supabase/api", () => ({
  getServiceSupabase: async () => ({
    from(tabela: string) {
      const q = {
        select: () => q,
        eq: () => q,
        insert(linha: Record<string, unknown>) {
          if (!banco.erroInsert) banco.inseridas.push(linha);
          return { select: () => ({ single: async () => (banco.erroInsert ? { data: null, error: banco.erroInsert } : { data: { id: "acao-1", ...linha }, error: null }) }) };
        },
        then: (resolve: (r: { data: unknown[]; error: null }) => unknown) =>
          Promise.resolve({ data: tabela === "sla_seller_config" ? banco.janela : [], error: null }).then(resolve),
      };
      return q;
    },
  }),
}));

import { POST } from "./route";

const LEAD = "11111111-2222-4333-8444-555555555555";
const postar = (corpo: unknown) =>
  POST(new NextRequest("http://crm.local/api/me/fila-do-dia/acoes", { method: "POST", body: JSON.stringify(corpo) }));

afterEach(() => {
  sessao.user = null;
  banco.inseridas = [];
  banco.erroInsert = null;
  vi.useRealTimers();
});

describe("POST /api/me/fila-do-dia/acoes", () => {
  it("sem login → 401, nada gravado", async () => {
    const res = await postar({ lead_id: LEAD, tipo: "encerrado", motivo_codigo: "frete" });
    expect(res.status).toBe(401);
    expect(banco.inseridas).toHaveLength(0);
  });

  it("vendedor encerra item da própria fila: grava com ele como vendedor e como autor", async () => {
    sessao.user = { id: "joao", app_metadata: { role: "vendedor" } };
    const res = await postar({ lead_id: LEAD, tipo: "encerrado", motivo_codigo: "frete", grupo: "proposta" });
    expect(res.status).toBe(201);
    expect(banco.inseridas).toEqual([
      expect.objectContaining({ lead_id: LEAD, vendedor_id: "joao", feito_por: "joao", tipo: "encerrado", motivo_codigo: "frete" }),
    ]);
  });

  it("vendedor não age na fila de outro vendedor → 403, nada gravado", async () => {
    sessao.user = { id: "joao", app_metadata: { role: "vendedor" } };
    const res = await postar({ lead_id: LEAD, vendedor_id: "arthur", tipo: "encerrado", motivo_codigo: "frete" });
    expect(res.status).toBe(403);
    expect(banco.inseridas).toHaveLength(0);
  });

  it("papel desconhecido é tratado como vendedor", async () => {
    sessao.user = { id: "x", app_metadata: { role: "gerente" } };
    const res = await postar({ lead_id: LEAD, vendedor_id: "joao", tipo: "encerrado", motivo_codigo: "frete" });
    expect(res.status).toBe(403);
  });

  it("admin age pelo vendedor do item: vendedor_id é o do item, feito_por é o admin", async () => {
    sessao.user = { id: "rafa", app_metadata: { role: "admin" } };
    const res = await postar({ lead_id: LEAD, vendedor_id: "joao", tipo: "nao_atendeu", grupo: "proposta" });
    expect(res.status).toBe(201);
    expect(banco.inseridas[0]).toMatchObject({ vendedor_id: "joao", feito_por: "rafa", tipo: "nao_atendeu", por_ligacao: true });
  });

  it("admin sem dizer o vendedor → 400", async () => {
    sessao.user = { id: "rafa", app_metadata: { role: "admin" } };
    expect((await postar({ lead_id: LEAD, tipo: "encerrado", motivo_codigo: "frete" })).status).toBe(400);
  });

  it("adiar usa o horário do vendedor (sla_seller_config) para a hora da volta", async () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date("2026-12-07T14:00:00Z"));
    sessao.user = { id: "joao", app_metadata: { role: "vendedor" } };
    banco.janela = [{ user_id: "joao", window_start_minute: 480, window_end_minute: 960, active_weekdays: [1, 2, 3, 4, 5] }];
    const res = await postar({ lead_id: LEAD, tipo: "adiado", retornar_dia: "2026-12-10" });
    expect(res.status).toBe(201);
    expect(banco.inseridas[0].retornar_em).toBe("2026-12-10T11:00:00.000Z");
  });

  it("corpo inválido → 400 com a mensagem, nada gravado", async () => {
    sessao.user = { id: "joao", app_metadata: { role: "vendedor" } };
    const res = await postar({ lead_id: LEAD, tipo: "encerrado" });
    expect(res.status).toBe(400);
    expect((await res.json()).error).toMatch(/motivo/i);
    expect(banco.inseridas).toHaveLength(0);
  });

  it("JSON quebrado → 400", async () => {
    sessao.user = { id: "joao", app_metadata: { role: "vendedor" } };
    const res = await POST(new NextRequest("http://crm.local/api/me/fila-do-dia/acoes", { method: "POST", body: "{" }));
    expect(res.status).toBe(400);
  });

  it("erro do banco → 500 sem detalhe", async () => {
    sessao.user = { id: "joao", app_metadata: { role: "vendedor" } };
    banco.erroInsert = { message: 'relation "fila_do_dia_acoes" does not exist' };
    const res = await postar({ lead_id: LEAD, tipo: "encerrado", motivo_codigo: "frete" });
    expect(res.status).toBe(500);
    expect(JSON.stringify(await res.json())).not.toContain("fila_do_dia_acoes");
  });
});
