import { afterEach, describe, expect, it, vi } from "vitest";

const sessao = vi.hoisted(() => ({ user: null as null | { id: string; email?: string; app_metadata?: { role?: string } } }));
const srv = vi.hoisted(() => ({
  lerFila: vi.fn(async () => ({ total: 2, itens: [{ id: "p1" }] })),
  responder: vi.fn(async () => ({ status: 200, corpo: { ok: true, estado: "resolvida" } })),
  desfazer: vi.fn(async () => ({ status: 200, corpo: { ok: true } })),
  resumoAdmin: vi.fn(async () => ({ total: 1 })),
}));

vi.mock("@/lib/supabase/server", () => ({
  createClient: async () => ({ auth: { getUser: async () => ({ data: { user: sessao.user }, error: null }) } }),
}));
vi.mock("@/lib/supabase/api", () => ({ getServiceSupabase: async () => ({ falso: true }) }));
vi.mock("@/lib/aviso-joao-servidor", () => srv);

import { GET } from "./route";
import { POST as RESPONDER } from "./[id]/route";
import { POST as DESFAZER } from "./[id]/desfazer/route";
import { GET as RESUMO } from "./resumo/route";

const params = (id: string) => ({ params: Promise.resolve({ id }) });
const corpo = (b: unknown) => new Request("http://x/api", { method: "POST", body: JSON.stringify(b) }) as never;

afterEach(() => {
  vi.clearAllMocks();
  sessao.user = null;
});

describe("GET /api/me/pendencias", () => {
  it("sem login → 401, sem ler o banco", async () => {
    expect((await GET()).status).toBe(401);
    expect(srv.lerFila).not.toHaveBeenCalled();
  });

  it("lê a fila do próprio login, sem cache", async () => {
    sessao.user = { id: "joao" };
    const res = await GET();
    expect(res.status).toBe(200);
    expect(srv.lerFila).toHaveBeenCalledWith({ falso: true }, expect.objectContaining({ userId: "joao" }));
    expect(res.headers.get("cache-control")).toContain("no-store");
    expect(await res.json()).toEqual({ total: 2, itens: [{ id: "p1" }] });
  });

  it("falha do banco → 500 sem detalhe", async () => {
    sessao.user = { id: "joao" };
    srv.lerFila.mockRejectedValueOnce(new Error("relation pendencias_vendedor does not exist"));
    const res = await GET();
    expect(res.status).toBe(500);
    expect(JSON.stringify(await res.json())).not.toContain("relation");
  });
});

describe("POST /api/me/pendencias/[id]", () => {
  it("sem login → 401", async () => {
    expect((await RESPONDER(corpo({ resposta: "kit" }), params("p1"))).status).toBe(401);
    expect(srv.responder).not.toHaveBeenCalled();
  });

  it("sem resposta no corpo → 400", async () => {
    sessao.user = { id: "joao", email: "joao@x" };
    expect((await RESPONDER(corpo({}), params("p1"))).status).toBe(400);
  });

  it("passa id, login, e-mail do login (nunca o do navegador) e a resposta", async () => {
    sessao.user = { id: "joao", email: "joao@x" };
    const res = await RESPONDER(corpo({ resposta: "kit", email: "outro@x" }), params("p1"));
    expect(res.status).toBe(200);
    expect(srv.responder).toHaveBeenCalledWith(
      { falso: true },
      expect.objectContaining({ id: "p1", userId: "joao", email: "joao@x", resposta: "kit" }),
    );
  });

  it("devolve o status do servidor (409 quando já resolvida)", async () => {
    sessao.user = { id: "joao", email: "joao@x" };
    srv.responder.mockResolvedValueOnce({ status: 409, corpo: { error: "x" } } as never);
    expect((await RESPONDER(corpo({ resposta: "kit" }), params("p1"))).status).toBe(409);
  });
});

describe("POST /api/me/pendencias/[id]/desfazer", () => {
  it("sem login → 401", async () => {
    expect((await DESFAZER(corpo({}), params("p1"))).status).toBe(401);
  });

  it("passa admin pelo papel do login", async () => {
    sessao.user = { id: "rafa", email: "r@x", app_metadata: { role: "admin" } };
    await DESFAZER(corpo({}), params("p1"));
    expect(srv.desfazer).toHaveBeenCalledWith({ falso: true }, expect.objectContaining({ id: "p1", userId: "rafa", admin: true }));
    sessao.user = { id: "joao", email: "j@x", app_metadata: { role: "vendedor" } };
    await DESFAZER(corpo({}), params("p1"));
    expect(srv.desfazer).toHaveBeenLastCalledWith({ falso: true }, expect.objectContaining({ userId: "joao", admin: false }));
  });
});

describe("GET /api/me/pendencias/resumo", () => {
  it("só administrador: vendedor → 403, sem ler", async () => {
    sessao.user = { id: "joao", app_metadata: { role: "vendedor" } };
    expect((await RESUMO()).status).toBe(403);
    expect(srv.resumoAdmin).not.toHaveBeenCalled();
  });

  it("administrador → 200 com o resumo", async () => {
    sessao.user = { id: "rafa", app_metadata: { role: "admin" } };
    const res = await RESUMO();
    expect(res.status).toBe(200);
    expect(await res.json()).toEqual({ total: 1 });
  });
});
