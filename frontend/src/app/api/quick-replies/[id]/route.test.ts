import { afterEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";

/** Editar e apagar resposta rápida (N16, J5, H2): João e administradores podem; sem login, não. */

const sessao = vi.hoisted(() => ({ user: null as null | { id: string; app_metadata?: { role?: string } } }));
const banco = vi.hoisted(() => ({
  linhas: new Map<string, Record<string, unknown>>(),
  atualizadas: [] as Array<[string, Record<string, unknown>]>,
  apagadas: [] as string[],
}));

vi.mock("@/lib/supabase/server", () => ({
  createClient: async () => ({ auth: { getUser: async () => ({ data: { user: sessao.user }, error: null }) } }),
}));
vi.mock("@/lib/supabase/api", () => ({
  getServiceSupabase: async () => ({
    from: () => ({
      update: (mudanca: Record<string, unknown>) => ({
        eq: (_c: string, id: string) => ({
          select: () => ({
            maybeSingle: async () => {
              const atual = banco.linhas.get(id);
              if (!atual) return { data: null, error: null };
              banco.atualizadas.push([id, mudanca]);
              return { data: { ...atual, ...mudanca }, error: null };
            },
          }),
        }),
      }),
      delete: () => ({
        eq: (_c: string, id: string) => ({
          select: async () => {
            if (!banco.linhas.has(id)) return { data: [], error: null };
            banco.apagadas.push(id);
            return { data: [{ id }], error: null };
          },
        }),
      }),
    }),
  }),
}));

import { DELETE, PUT } from "./route";

const params = (id: string) => ({ params: Promise.resolve({ id }) });
const editar = (id: string, corpo: unknown) =>
  PUT(new NextRequest(`http://crm.local/api/quick-replies/${id}`, { method: "PUT", body: JSON.stringify(corpo) }), params(id));
const apagar = (id: string) => DELETE(new NextRequest(`http://crm.local/api/quick-replies/${id}`, { method: "DELETE" }), params(id));

afterEach(() => {
  sessao.user = null;
  banco.linhas = new Map([["q1", { id: "q1", title: "Atacado", content: "velho", shortcut: null }]]);
  banco.atualizadas = [];
  banco.apagadas = [];
});
banco.linhas = new Map([["q1", { id: "q1", title: "Atacado", content: "velho", shortcut: null }]]);

describe("PUT /api/quick-replies/[id]", () => {
  it("sem login → 401; sem papel → 403; nada muda", async () => {
    expect((await editar("q1", { title: "a", content: "b" })).status).toBe(401);
    sessao.user = { id: "x", app_metadata: { role: "convidado" } };
    expect((await editar("q1", { title: "a", content: "b" })).status).toBe(403);
    expect(banco.atualizadas).toHaveLength(0);
  });

  it("vendedor (João) edita", async () => {
    sessao.user = { id: "joao", app_metadata: { role: "vendedor" } };
    const res = await editar("q1", { title: " Atacado ", content: "Pedido mínimo R$ 500", shortcut: "" });
    expect(res.status).toBe(200);
    expect(banco.atualizadas[0][1]).toMatchObject({ title: "Atacado", content: "Pedido mínimo R$ 500", shortcut: null });
  });

  it("administrador edita", async () => {
    sessao.user = { id: "rafa", app_metadata: { role: "admin" } };
    expect((await editar("q1", { title: "Atacado", content: "novo" })).status).toBe(200);
  });

  it("título ou texto vazio → 400, nada muda (antes gravava título vazio)", async () => {
    sessao.user = { id: "joao", app_metadata: { role: "vendedor" } };
    expect((await editar("q1", { title: "", content: "x" })).status).toBe(400);
    expect((await editar("q1", { title: "x", content: "   " })).status).toBe(400);
    expect(banco.atualizadas).toHaveLength(0);
  });

  it("resposta que não existe → 404 (antes era 500)", async () => {
    sessao.user = { id: "joao", app_metadata: { role: "vendedor" } };
    expect((await editar("nao-existe", { title: "a", content: "b" })).status).toBe(404);
  });
});

describe("DELETE /api/quick-replies/[id]", () => {
  it("sem login → 401; sem papel → 403; nada apagado", async () => {
    expect((await apagar("q1")).status).toBe(401);
    sessao.user = { id: "x" };
    expect((await apagar("q1")).status).toBe(403);
    expect(banco.apagadas).toHaveLength(0);
  });

  it("vendedor (João) apaga", async () => {
    sessao.user = { id: "joao", app_metadata: { role: "vendedor" } };
    expect((await apagar("q1")).status).toBe(200);
    expect(banco.apagadas).toEqual(["q1"]);
  });

  it("administrador apaga", async () => {
    sessao.user = { id: "rafa", app_metadata: { role: "admin" } };
    expect((await apagar("q1")).status).toBe(200);
  });

  it("resposta que não existe → 404 (antes respondia ok)", async () => {
    sessao.user = { id: "joao", app_metadata: { role: "vendedor" } };
    expect((await apagar("nao-existe")).status).toBe(404);
  });
});
