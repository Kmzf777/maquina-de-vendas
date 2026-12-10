import { afterEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";

/** GET /api/me/fila-do-dia/cards — cards abertos do lead que "Encerrar" leva a Perdido. */

const sessao = vi.hoisted(() => ({ user: null as null | { id: string; app_metadata?: { role?: string } } }));
const buscar = vi.hoisted(() => vi.fn(async () => [{ deal_id: "d1", pipeline_id: "p1", perdido_stage_id: "s9" }]));

vi.mock("@/lib/supabase/server", () => ({
  createClient: async () => ({ auth: { getUser: async () => ({ data: { user: sessao.user }, error: null }) } }),
}));
vi.mock("@/lib/supabase/api", () => ({ getServiceSupabase: async () => ({ falso: true }) }));
vi.mock("@/lib/fila-do-dia-acao", async (original) => ({
  ...(await original<typeof import("@/lib/fila-do-dia-acao")>()),
  buscarCardsAbertos: buscar,
}));

import { GET } from "./route";

const LEAD = "11111111-2222-4333-8444-555555555555";
const pedir = (q: string) => GET(new NextRequest(`http://crm.local/api/me/fila-do-dia/cards${q}`));

afterEach(() => {
  sessao.user = null;
  vi.clearAllMocks();
});

describe("GET /api/me/fila-do-dia/cards", () => {
  it("sem login → 401", async () => {
    expect((await pedir(`?lead_id=${LEAD}`)).status).toBe(401);
    expect(buscar).not.toHaveBeenCalled();
  });

  it("vendedor: busca nos funis dele", async () => {
    sessao.user = { id: "joao", app_metadata: { role: "vendedor" } };
    const res = await pedir(`?lead_id=${LEAD}`);
    expect(res.status).toBe(200);
    expect(buscar).toHaveBeenCalledWith({ falso: true }, { leadId: LEAD, vendedorId: "joao" });
    expect(await res.json()).toEqual({ cards: [{ deal_id: "d1", pipeline_id: "p1", perdido_stage_id: "s9" }] });
  });

  it("vendedor pedindo os cards de outro vendedor → 403", async () => {
    sessao.user = { id: "joao", app_metadata: { role: "vendedor" } };
    expect((await pedir(`?lead_id=${LEAD}&vendedor=arthur`)).status).toBe(403);
    expect(buscar).not.toHaveBeenCalled();
  });

  it("admin: busca nos funis do vendedor do item", async () => {
    sessao.user = { id: "rafa", app_metadata: { role: "admin" } };
    await pedir(`?lead_id=${LEAD}&vendedor=joao`);
    expect(buscar).toHaveBeenCalledWith({ falso: true }, { leadId: LEAD, vendedorId: "joao" });
  });

  it("lead que não é id → 400", async () => {
    sessao.user = { id: "joao", app_metadata: { role: "vendedor" } };
    expect((await pedir("?lead_id=abc")).status).toBe(400);
  });
});
