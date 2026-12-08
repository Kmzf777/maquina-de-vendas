import { afterEach, describe, expect, it, vi } from "vitest";

vi.mock("@/lib/admin-auth", () => ({ requireAdmin: vi.fn() }));
vi.mock("@/lib/supabase/api", () => ({ getServiceSupabase: vi.fn() }));

import { GET } from "./route";
import { requireAdmin } from "@/lib/admin-auth";
import { getServiceSupabase } from "@/lib/supabase/api";

type Resultado = { data: unknown; error: unknown };

function consulta(resultado: Resultado) {
  const q: Record<string, unknown> = {};
  for (const m of ["select", "order", "limit"]) q[m] = vi.fn(() => q);
  q.then = (ok: (r: Resultado) => unknown, falha?: (e: unknown) => unknown) =>
    Promise.resolve(resultado).then(ok, falha);
  return q as Record<"select" | "order" | "limit", ReturnType<typeof vi.fn>>;
}

function supabaseCom(resultado: Resultado) {
  const q = consulta(resultado);
  const from = vi.fn(() => q);
  vi.mocked(getServiceSupabase).mockResolvedValue({ from } as never);
  return { from, q };
}

afterEach(() => {
  vi.resetAllMocks();
});

describe("GET /api/admin/representantes", () => {
  it("vendedor recebe 403 e o banco nem é aberto", async () => {
    vi.mocked(requireAdmin).mockResolvedValue({ ok: false, error: "Permissão insuficiente", status: 403 });
    const res = await GET();
    expect(res.status).toBe(403);
    expect(getServiceSupabase).not.toHaveBeenCalled();
  });

  it("sem sessão recebe 401", async () => {
    vi.mocked(requireAdmin).mockResolvedValue({ ok: false, error: "Não autenticado", status: 401 });
    const res = await GET();
    expect(res.status).toBe(401);
    expect(getServiceSupabase).not.toHaveBeenCalled();
  });

  it("admin recebe todos os cadastros, mais novos primeiro", async () => {
    vi.mocked(requireAdmin).mockResolvedValue({ ok: true });
    const linhas = [
      { id: "b", nome: "Novo", criado_em: "2026-12-08T15:00:00Z" },
      { id: "a", nome: "Velho", criado_em: "2026-12-07T15:00:00Z" },
    ];
    const { from, q } = supabaseCom({ data: linhas, error: null });
    const res = await GET();
    expect(res.status).toBe(200);
    expect(from).toHaveBeenCalledWith("representantes");
    expect(q.select).toHaveBeenCalledWith("*");
    expect(q.order).toHaveBeenCalledWith("criado_em", { ascending: false });
    expect(await res.json()).toEqual(linhas);
  });

  it("erro do banco vira 500", async () => {
    vi.mocked(requireAdmin).mockResolvedValue({ ok: true });
    supabaseCom({ data: null, error: { message: "relation does not exist" } });
    const res = await GET();
    expect(res.status).toBe(500);
  });
});
