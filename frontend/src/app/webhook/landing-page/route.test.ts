import { afterEach, describe, expect, it, vi } from "vitest";
import type { NextRequest } from "next/server";
import { OPTIONS, POST } from "./route";

// As landings moram em outro domínio (atacado.cafecanastra.com). Sem o cabeçalho na
// resposta do POST, o navegador grava o lead mas não deixa a página ler o `ok`/`lead_id`,
// e o aviso lead_formulario_enviado do GTM nunca dispara.

const pedido = (corpo: string) =>
  new Request("http://crm.local/webhook/landing-page", { method: "POST", body: corpo }) as unknown as NextRequest;

const responde = (corpo: unknown) => {
  const espiao = vi.fn().mockResolvedValue(Response.json(corpo));
  vi.stubGlobal("fetch", espiao);
  return espiao;
};

afterEach(() => vi.unstubAllGlobals());

describe("POST /webhook/landing-page", () => {
  it("deixa a landing de outro domínio ler a confirmação do lead", async () => {
    responde({ ok: true, lead_id: "abc-1", conversation_id: null });
    const res = await POST(pedido("{}"));
    expect(res.headers.get("access-control-allow-origin")).toBe("*");
    expect(await res.json()).toEqual({ ok: true, lead_id: "abc-1", conversation_id: null });
  });

  it("deixa ler também a recusa, com HTTP 200", async () => {
    responde({ ok: false, error: "Telefone inválido ou ausente" });
    const res = await POST(pedido("{}"));
    expect(res.status).toBe(200);
    expect(res.headers.get("access-control-allow-origin")).toBe("*");
    expect((await res.json()).ok).toBe(false);
  });

  it("repassa o corpo ao backend sem mudar nada", async () => {
    const espiao = responde({ ok: true });
    const corpo = '{"nome":"Fulano","whatsapp":"34999998888","origem":"atacado"}';
    await POST(pedido(corpo));
    expect(espiao).toHaveBeenCalledTimes(1);
    expect(espiao.mock.calls[0][0]).toMatch(/\/webhook\/landing-page$/);
    expect(espiao.mock.calls[0][1].body).toBe(corpo);
  });

  it("o preflight continua liberado", async () => {
    const res = await OPTIONS();
    expect(res.headers.get("access-control-allow-methods")).toBe("POST, OPTIONS");
  });
});
