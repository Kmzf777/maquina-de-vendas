import { afterEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";

const sessao = vi.hoisted(() => ({ user: null as null | { id: string; app_metadata?: { role?: string } }, erro: null as unknown }));
const buscar = vi.hoisted(() => vi.fn(async () => ({ papel: "vendedor", vendedor_id: "u", vendedores: [], itens: [], contagem: {}, atrasados: 0 })));

vi.mock("@/lib/supabase/server", () => ({
  createClient: async () => ({ auth: { getUser: async () => ({ data: { user: sessao.user }, error: sessao.erro }) } }),
}));
vi.mock("@/lib/supabase/api", () => ({ getServiceSupabase: async () => ({ falso: true }) }));
vi.mock("@/lib/fila-do-dia-leitura", () => ({ buscarFilaDoDia: buscar }));

import { GET } from "./route";

const pedir = (query = "") => GET(new NextRequest(`http://crm.local/api/me/fila-do-dia${query}`));

afterEach(() => {
  vi.clearAllMocks();
  sessao.user = null;
  sessao.erro = null;
});

describe("GET /api/me/fila-do-dia", () => {
  it("sem login → 401, sem tocar no banco", async () => {
    const res = await pedir();
    expect(res.status).toBe(401);
    expect(buscar).not.toHaveBeenCalled();
  });

  it("vendedor: a leitura recebe o id do login e admin=false", async () => {
    sessao.user = { id: "joao", app_metadata: { role: "vendedor" } };
    const res = await pedir();
    expect(res.status).toBe(200);
    expect(buscar).toHaveBeenCalledWith({ falso: true }, expect.objectContaining({ userId: "joao", admin: false }));
    expect(res.headers.get("cache-control")).toContain("no-store");
  });

  it("vendedor que pede a fila de outro continua identificado pelo próprio login", async () => {
    sessao.user = { id: "joao", app_metadata: { role: "vendedor" } };
    await pedir("?vendedor=arthur");
    expect(buscar).toHaveBeenCalledWith(
      { falso: true },
      expect.objectContaining({ userId: "joao", admin: false, pedido: "arthur" }),
    );
  });

  it("papel desconhecido é tratado como vendedor, nunca como admin", async () => {
    sessao.user = { id: "x", app_metadata: { role: "gerente" } };
    await pedir("?vendedor=todos");
    expect(buscar).toHaveBeenCalledWith({ falso: true }, expect.objectContaining({ admin: false }));
  });

  it("admin: admin=true e o vendedor pedido segue adiante", async () => {
    sessao.user = { id: "rafa", app_metadata: { role: "admin" } };
    await pedir("?vendedor=joao");
    expect(buscar).toHaveBeenCalledWith(
      { falso: true },
      expect.objectContaining({ userId: "rafa", admin: true, pedido: "joao" }),
    );
  });

  it("erro na leitura → 500 sem detalhe do banco", async () => {
    sessao.user = { id: "joao" };
    buscar.mockRejectedValueOnce(new Error("function fila_do_dia does not exist"));
    const res = await pedir();
    expect(res.status).toBe(500);
    expect(JSON.stringify(await res.json())).not.toContain("fila_do_dia");
  });
});
