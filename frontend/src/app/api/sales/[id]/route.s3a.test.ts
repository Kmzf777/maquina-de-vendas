/* eslint-disable @typescript-eslint/no-explicit-any, @typescript-eslint/no-unused-vars -- dublês de teste */
/**
 * S3a (05/12/2026): o vendedor corrige o tipo da venda (kit ou pedido) pela edição (K5).
 * Tipo corrigido à mão vira `tipo_fonte = vendedor`, que o gatilho dos itens não sobrescreve.
 */
import { beforeEach, describe, expect, it, vi } from "vitest";

const h = vi.hoisted(() => ({ updates: [] as any[] }));

vi.mock("@/lib/supabase/api", () => ({
  getServiceSupabase: async () => ({
    from() {
      const b: any = {
        update(p: unknown) { h.updates.push(p); return b; },
        select() { return b; }, eq() { return b; },
        single() { return Promise.resolve({ data: { id: "S1" }, error: null }); },
        maybeSingle() { return Promise.resolve({ data: { id: "S1" }, error: null }); },
      };
      return b;
    },
  }),
}));
vi.mock("@/lib/supabase/pipeline-access", () => ({ getCurrentUser: vi.fn() }));
vi.mock("@/lib/sales/sales-scope", () => ({
  scopeAtivo: () => false, podeVerVenda: () => true, SalesScopeError: class extends Error {},
}));

import { PATCH } from "./route";

function editar(body: Record<string, unknown>) {
  return PATCH(new Request("http://x/api/sales/S1", { method: "PATCH", body: JSON.stringify(body) }) as any,
    { params: Promise.resolve({ id: "S1" }) });
}

beforeEach(() => { h.updates = []; });

describe("PATCH /api/sales/[id] — tipo da venda", () => {
  it.each(["kit", "pedido"])("grava %s como correção do vendedor", async (tipo) => {
    const res = await editar({ tipo });
    expect(res.status).toBe(200);
    expect(h.updates).toEqual([{ tipo, tipo_fonte: "vendedor" }]);
  });

  it("tipo inválido responde 400 e não grava", async () => {
    const res = await editar({ tipo: "brinde" });
    expect(res.status).toBe(400);
    expect(h.updates).toEqual([]);
  });

  it("quem chama não escolhe o tipo_fonte", async () => {
    await editar({ tipo: "kit", tipo_fonte: "itens" });
    expect(h.updates[0]).toEqual({ tipo: "kit", tipo_fonte: "vendedor" });
  });

  it("edição sem tipo não mexe no tipo", async () => {
    await editar({ notes: "ok" });
    expect(h.updates).toEqual([{ notes: "ok" }]);
  });
});
