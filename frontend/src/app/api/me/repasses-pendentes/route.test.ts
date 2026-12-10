import { afterEach, describe, expect, it, vi } from "vitest";

const sessao = vi.hoisted(() => ({ user: null as null | { id: string; app_metadata?: { role?: string } }, erro: null as unknown }));
const buscar = vi.hoisted(() => vi.fn(async () => ({ user_id: "u", papel: "vendedor", recebe_repasse: true, janelas: [], repasses: [] })));

vi.mock("@/lib/supabase/server", () => ({
  createClient: async () => ({ auth: { getUser: async () => ({ data: { user: sessao.user }, error: sessao.erro }) } }),
}));
vi.mock("@/lib/supabase/api", () => ({ getServiceSupabase: async () => ({ falso: true }) }));
vi.mock("@/lib/repasses-pendentes", () => ({ buscarRepassesPendentes: buscar }));

import { GET } from "./route";

afterEach(() => {
  vi.clearAllMocks();
  sessao.user = null;
  sessao.erro = null;
});

describe("GET /api/me/repasses-pendentes", () => {
  it("sem login → 401, sem tocar no banco", async () => {
    const res = await GET();
    expect(res.status).toBe(401);
    expect(buscar).not.toHaveBeenCalled();
  });

  it("vendedor: busca com o id do login e admin=false", async () => {
    sessao.user = { id: "joao", app_metadata: { role: "vendedor" } };
    const res = await GET();
    expect(res.status).toBe(200);
    expect(buscar).toHaveBeenCalledWith({ falso: true }, expect.objectContaining({ userId: "joao", admin: false }));
    expect(res.headers.get("cache-control")).toContain("no-store");
  });

  it("admin: admin=true", async () => {
    sessao.user = { id: "rafa", app_metadata: { role: "admin" } };
    await GET();
    expect(buscar).toHaveBeenCalledWith({ falso: true }, expect.objectContaining({ userId: "rafa", admin: true }));
  });

  it("erro na leitura → 500 sem detalhe do banco", async () => {
    sessao.user = { id: "joao" };
    buscar.mockRejectedValueOnce(new Error("relation lead_events ..."));
    const res = await GET();
    expect(res.status).toBe(500);
    expect(JSON.stringify(await res.json())).not.toContain("lead_events");
  });
});
