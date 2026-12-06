import { beforeEach, describe, expect, it, vi } from "vitest";

const h = vi.hoisted(() => ({ getUser: vi.fn() }));
vi.mock("@/lib/supabase/server", () => ({
  createClient: async () => ({ auth: { getUser: h.getUser } }),
}));

import { GET as getClassificacao } from "@/app/api/leads/[id]/classificacao/route";
import { POST as postLeadBom } from "@/app/api/leads/[id]/lead-bom/route";
import { POST as postSegmento } from "@/app/api/leads/[id]/segmento/route";

const params = { params: Promise.resolve({ id: "lead-1" }) };
const req = (body?: unknown) =>
  new Request("http://x/api", { method: body ? "POST" : "GET", body: body ? JSON.stringify(body) : undefined }) as never;

let fetchMock: ReturnType<typeof vi.fn>;

beforeEach(() => {
  h.getUser.mockReset();
  h.getUser.mockResolvedValue({ data: { user: { id: "u1", email: "joao@cafecanastra.com", app_metadata: { role: "vendedor" } } }, error: null });
  fetchMock = vi.fn(async () => ({ ok: true, status: 200, json: async () => ({ lead_bom: true }) }));
  global.fetch = fetchMock as unknown as typeof fetch;
});

describe("proxy da classificação do lead (S5)", () => {
  it("sem login: 401 e o backend não é chamado", async () => {
    h.getUser.mockResolvedValue({ data: { user: null }, error: null });
    for (const r of [await getClassificacao(req(), params), await postLeadBom(req({ marcado: true }), params), await postSegmento(req({ segmento: "atacado" }), params)]) {
      expect(r.status).toBe(401);
    }
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("lead bom: quem marcou vem do login, nunca do corpo enviado pelo navegador", async () => {
    const r = await postLeadBom(req({ marcado: true, by: "outra@pessoa.com" }), params);
    expect(r.status).toBe(200);
    const [url, init] = fetchMock.mock.calls[0];
    expect(String(url)).toMatch(/\/api\/leads\/lead-1\/lead-bom$/);
    expect(JSON.parse(init.body)).toEqual({ marcado: true, by: "joao@cafecanastra.com" });
  });

  it("segmento: repassa o segmento com quem trocou", async () => {
    await postSegmento(req({ segmento: "private_label" }), params);
    const [url, init] = fetchMock.mock.calls[0];
    expect(String(url)).toMatch(/\/api\/leads\/lead-1\/segmento$/);
    expect(JSON.parse(init.body)).toEqual({ segmento: "private_label", by: "joao@cafecanastra.com" });
  });

  it("vendedor e administrador podem (no CRM, quem não é admin é vendedor)", async () => {
    h.getUser.mockResolvedValue({ data: { user: { id: "u2", email: "a@x", app_metadata: { role: "admin" } } }, error: null });
    expect((await postLeadBom(req({ marcado: true }), params)).status).toBe(200);
    h.getUser.mockResolvedValue({ data: { user: { id: "u3", email: "b@x", app_metadata: {} } }, error: null });
    expect((await postLeadBom(req({ marcado: true }), params)).status).toBe(200);
  });

  it("leitura: GET repassado e status do backend devolvido", async () => {
    fetchMock.mockResolvedValue({ ok: false, status: 503, json: async () => ({ detail: "indisponível" }) });
    const r = await getClassificacao(req(), params);
    expect(r.status).toBe(503);
    expect(fetchMock.mock.calls[0][1].method).toBe("GET");
  });

  it("backend fora do ar: 502", async () => {
    fetchMock.mockRejectedValue(new Error("rede"));
    expect((await postSegmento(req({ segmento: "atacado" }), params)).status).toBe(502);
  });
});
