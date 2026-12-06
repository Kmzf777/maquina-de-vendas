/**
 * PATCH /api/leads/[id] — S5 (05/12/2026): segmento trocado pela ficha do lead também é troca
 * MANUAL (M4). A rota avisa o backend (`POST /api/leads/:id/segmento`), que carimba a origem,
 * grava o histórico e faz o card acompanhar. Falha desse aviso nunca derruba o salvar da ficha
 * (banco sem a migração responde 503).
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";

vi.mock("@/lib/supabase/api", () => ({ getServiceSupabase: vi.fn() }));
const h = vi.hoisted(() => ({ getUser: vi.fn() }));
vi.mock("@/lib/supabase/server", () => ({ createClient: async () => ({ auth: { getUser: h.getUser } }) }));

import { PATCH } from "./route";
import { getServiceSupabase } from "@/lib/supabase/api";

function instalar(respostas: unknown[]) {
  let n = 0;
  vi.mocked(getServiceSupabase).mockResolvedValue({
    from: () => {
      const resultado = { data: respostas[n++] ?? null, error: null };
      const builder: Record<string, unknown> = {};
      for (const m of ["select", "in", "neq", "eq", "order", "limit", "insert", "update"]) builder[m] = () => builder;
      for (const m of ["single", "maybeSingle"]) builder[m] = () => Promise.resolve(resultado);
      builder.then = (ok: (r: unknown) => unknown) => Promise.resolve(resultado).then(ok);
      return builder;
    },
  } as never);
}

const patch = (body: unknown) =>
  PATCH(
    new NextRequest("http://localhost/api/leads/l2", {
      method: "PATCH", body: JSON.stringify(body), headers: { "Content-Type": "application/json" },
    }),
    { params: Promise.resolve({ id: "l2" }) },
  );

function avisos(): { url: string; corpo: Record<string, unknown> }[] {
  const f = vi.mocked(fetch as unknown as (u: string, i?: RequestInit) => Promise<Response>);
  return f.mock.calls
    .filter(([u]) => String(u).endsWith("/api/leads/l2/segmento"))
    .map(([u, init]) => ({ url: String(u), corpo: JSON.parse(String(init?.body)) }));
}

beforeEach(() => {
  h.getUser.mockResolvedValue({ data: { user: { id: "u1", email: "joao@cafecanastra.com" } }, error: null });
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("{}")));
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});

const ATUAL = { stage: "qualificando", phone: "5534999990000", segmento: "atacado" };

describe("PATCH /api/leads/[id] — segmento pela ficha é troca manual", () => {
  it("segmento mudou: avisa o backend com o segmento e quem trocou", async () => {
    instalar([ATUAL, { id: "l2", segmento: "private_label" }]);
    const r = await patch({ segmento: "private_label" });
    expect(r.status).toBe(200);
    expect(avisos()).toEqual([
      { url: expect.stringMatching(/\/api\/leads\/l2\/segmento$/), corpo: { segmento: "private_label", by: "joao@cafecanastra.com" } },
    ]);
  });

  it("segmento não mudou (ou nem veio): não avisa", async () => {
    instalar([ATUAL, { id: "l2" }]);
    await patch({ segmento: "atacado" });
    instalar([ATUAL, { id: "l2" }]);
    await patch({ name: "Outro nome" });
    expect(avisos()).toEqual([]);
  });

  it("backend fora do ar ou sem a migração: a ficha salva do mesmo jeito", async () => {
    instalar([ATUAL, { id: "l2", segmento: "consumo" }]);
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new Error("rede")));
    expect((await patch({ segmento: "consumo" })).status).toBe(200);
  });

  it("sem sessão legível, a troca ainda é registrada como vinda da ficha", async () => {
    h.getUser.mockRejectedValue(new Error("sem cookies"));
    instalar([ATUAL, { id: "l2", segmento: "consumo" }]);
    await patch({ segmento: "consumo" });
    expect(avisos()[0].corpo).toEqual({ segmento: "consumo", by: "ficha do lead" });
  });
});
