import { afterEach, describe, expect, it, vi } from "vitest";

/**
 * GET /api/me/avisos-em-atencao. H124: a resposta diz também quem está logado (papel e user_id),
 * para o pop-up decidir o som (admin calado, E27) sem abrir outro cliente do Supabase na tela.
 */

const sessao = vi.hoisted(() => ({ user: null as null | { id: string; app_metadata?: { role?: string } } }));
const buscar = vi.hoisted(() => vi.fn(async () => ({ itens: [{ id: "a1" }] })));

vi.mock("@/lib/supabase/server", () => ({
  createClient: async () => ({ auth: { getUser: async () => ({ data: { user: sessao.user }, error: null }) } }),
}));
vi.mock("@/lib/supabase/api", () => ({ getServiceSupabase: async () => ({ falso: true }) }));
vi.mock("@/lib/aviso-em-atencao", () => ({ buscarAvisosEmAtencao: buscar }));
vi.mock("@/lib/alerta-ciclo-leitura", () => ({ SemPermissaoAlertaCiclo: class extends Error {} }));

import { GET } from "./route";

afterEach(() => {
  sessao.user = null;
  vi.clearAllMocks();
});

describe("GET /api/me/avisos-em-atencao", () => {
  it("sem login: 401", async () => {
    expect((await GET()).status).toBe(401);
  });

  it("vendedor: itens, papel 'vendedor' e o user_id do login", async () => {
    sessao.user = { id: "joao", app_metadata: { role: "vendedor" } };
    const corpo = await (await GET()).json();
    expect(corpo).toEqual({ itens: [{ id: "a1" }], papel: "vendedor", user_id: "joao" });
  });

  it("admin: papel 'admin'", async () => {
    sessao.user = { id: "rafa", app_metadata: { role: "admin" } };
    expect((await (await GET()).json()).papel).toBe("admin");
  });
});
