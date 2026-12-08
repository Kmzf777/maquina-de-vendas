import { afterEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";

/** Respostas rápidas (N16, J5, H2): João e administradores criam, editam e apagam. */

const sessao = vi.hoisted(() => ({ user: null as null | { id: string; app_metadata?: { role?: string } } }));
const banco = vi.hoisted(() => ({ inseridas: [] as unknown[], lidas: 0 }));

vi.mock("@/lib/supabase/server", () => ({
  createClient: async () => ({ auth: { getUser: async () => ({ data: { user: sessao.user }, error: null }) } }),
}));
vi.mock("@/lib/supabase/api", () => ({
  getServiceSupabase: async () => ({
    from: () => ({
      select: () => ({ order: async () => { banco.lidas++; return { data: [{ id: "q1", title: "Atacado" }], error: null }; } }),
      insert: (linha: Record<string, unknown>) => {
        banco.inseridas.push(linha);
        return { select: () => ({ single: async () => ({ data: { id: "novo", ...linha }, error: null }) }) };
      },
    }),
  }),
}));

import { GET, POST } from "./route";

const postar = (corpo: unknown) =>
  POST(new NextRequest("http://crm.local/api/quick-replies", { method: "POST", body: JSON.stringify(corpo) }));

afterEach(() => {
  sessao.user = null;
  banco.inseridas = [];
  banco.lidas = 0;
});

describe("GET /api/quick-replies", () => {
  it("sem login → 401", async () => {
    expect((await GET()).status).toBe(401);
    expect(banco.lidas).toBe(0);
  });
  it("vendedor lê a lista", async () => {
    sessao.user = { id: "joao", app_metadata: { role: "vendedor" } };
    const res = await GET();
    expect(res.status).toBe(200);
    expect(await res.json()).toEqual([{ id: "q1", title: "Atacado" }]);
  });
});

describe("POST /api/quick-replies", () => {
  it("sem login → 401; login sem papel → 403; nada gravado", async () => {
    expect((await postar({ title: "a", content: "b" })).status).toBe(401);
    sessao.user = { id: "x", app_metadata: {} };
    expect((await postar({ title: "a", content: "b" })).status).toBe(403);
    expect(banco.inseridas).toHaveLength(0);
  });

  it("vendedor cria", async () => {
    sessao.user = { id: "joao", app_metadata: { role: "vendedor" } };
    const res = await postar({ title: " Frete ", content: "a partir de R$ 55", shortcut: " frete " });
    expect(res.status).toBe(201);
    expect(banco.inseridas).toEqual([{ title: "Frete", content: "a partir de R$ 55", shortcut: "frete" }]);
  });

  it("título ou texto vazio → 400 com a mensagem", async () => {
    sessao.user = { id: "joao", app_metadata: { role: "vendedor" } };
    const res = await postar({ title: "  ", content: "x" });
    expect(res.status).toBe(400);
    expect((await res.json()).error).toMatch(/título/i);
  });
});
