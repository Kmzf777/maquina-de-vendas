import { describe, expect, it } from "vitest";
import {
  codigoDoErroMeta,
  montarCartao,
  motivoDoErro,
  rotuloTipo,
  tipoDaMensagem,
  type EnvioComErro,
} from "./erro-envio";

function envio(id: string, extra: Partial<EnvioComErro> = {}): EnvioComErro {
  return {
    id,
    conversation_id: `conv-${id}`,
    lead_id: `lead-${id}`,
    primeiro_nome: "Marcos",
    tipo: "texto",
    codigo: 131047,
    titulo: "Re-engagement message",
    status: "failed",
    origem: "meta",
    created_at: "2026-12-08T12:00:00Z",
    ...extra,
  };
}

describe("motivoDoErro: o código da Meta em frase simples para o João", () => {
  it("131042 (pagamento): manda avisar o Rafael", () => {
    expect(motivoDoErro(envio("a", { codigo: 131042 }), "vendedor")).toBe(
      "Problema de pagamento da conta do WhatsApp. Avise o Rafael.",
    );
  });

  it("131042 para o admin: manda conferir no Meta Business, não avisar a si mesmo", () => {
    const t = motivoDoErro(envio("a", { codigo: 131042 }), "admin");
    expect(t).toContain("pagamento");
    expect(t).toContain("Meta Business");
    expect(t).not.toContain("Avise o Rafael");
  });

  it("131047 (24 h): diz que só vai com modelo aprovado", () => {
    expect(motivoDoErro(envio("a"), "vendedor")).toBe(
      "Passaram 24 h da última mensagem do cliente neste número. Só vai com modelo aprovado.",
    );
  });

  it("131026, 131053, 131049 e limites de envio", () => {
    expect(motivoDoErro(envio("a", { codigo: 131026 }), "vendedor")).toContain("bloqueou");
    expect(motivoDoErro(envio("a", { codigo: 131053, tipo: "audio" }), "vendedor")).toBe(
      "O arquivo não subiu para o WhatsApp. Grave ou anexe de novo.",
    );
    expect(motivoDoErro(envio("a", { codigo: 131049 }), "vendedor")).toContain("marketing");
    for (const c of [131056, 130429, 80007]) {
      expect(motivoDoErro(envio("a", { codigo: c }), "vendedor")).toBe(
        "Muitas mensagens em pouco tempo. Espere uns minutos e envie de novo.",
      );
    }
  });

  it("token caído (190, 131005): avisar o Rafael", () => {
    expect(motivoDoErro(envio("a", { codigo: 190 }), "vendedor")).toBe(
      "O WhatsApp do CRM perdeu a conexão. Avise o Rafael.",
    );
  });

  it("undelivered: a Meta não confirmou", () => {
    expect(motivoDoErro(envio("a", { status: "undelivered", codigo: null }), "vendedor")).toBe(
      "A Meta não confirmou a entrega. Envie de novo.",
    );
  });

  it("código desconhecido: usa o título da Meta", () => {
    expect(motivoDoErro(envio("a", { codigo: 999, titulo: "Generic user error" }), "vendedor")).toBe(
      "Não foi enviada (motivo: Generic user error). Envie de novo.",
    );
  });

  it("falha na hora, sem rede: o CRM não falou com o WhatsApp", () => {
    expect(
      motivoDoErro(envio("a", { origem: "local", status: "local", codigo: null, titulo: null, rede: true }), "vendedor"),
    ).toBe("O CRM não conseguiu falar com o WhatsApp. Envie de novo.");
  });

  it("falha na hora com recusa do próprio CRM (4xx): mostra o texto do servidor, sem 'envie de novo'", () => {
    const t = motivoDoErro(
      envio("a", {
        origem: "local", status: "local", codigo: null, titulo: null, http: 403,
        texto_servidor: "Lead bloqueado: o envio está desligado para este contato.",
      }),
      "vendedor",
    );
    expect(t).toBe("Lead bloqueado: o envio está desligado para este contato.");
  });

  it("falha na hora 5xx com texto em português: texto + envie de novo", () => {
    const t = motivoDoErro(
      envio("a", { origem: "local", status: "local", codigo: null, titulo: null, http: 502, texto_servidor: "Falha ao enviar arquivo para WhatsApp" }),
      "vendedor",
    );
    expect(t).toBe("Falha ao enviar arquivo para WhatsApp. Envie de novo.");
  });

  it("falha na hora com JSON cru da Meta e sem código: não mostra o JSON", () => {
    const t = motivoDoErro(
      envio("a", { origem: "local", status: "local", codigo: null, titulo: null, http: 500, texto_servidor: 'Meta API error: {"error":{}}' }),
      "vendedor",
    );
    expect(t).toBe("Não foi enviada. Envie de novo.");
  });
});

describe("codigoDoErroMeta", () => {
  it("lê o código do erro cru que a rota devolve", () => {
    const cru = 'Meta API error: {"error":{"message":"(#131047) Re-engagement message","type":"OAuthException","code":131047,"error_data":{}}}';
    expect(codigoDoErroMeta(cru)).toBe(131047);
  });
  it("sem código → null", () => {
    expect(codigoDoErroMeta("Falha ao enviar")).toBeNull();
    expect(codigoDoErroMeta(null)).toBeNull();
  });
});

describe("tipo da mensagem", () => {
  it("modelo vem do selo metadata.template; o resto do message_type", () => {
    expect(tipoDaMensagem(null, { template: true })).toBe("modelo");
    expect(tipoDaMensagem("audio", null)).toBe("audio");
    expect(tipoDaMensagem("image", null)).toBe("imagem");
    expect(tipoDaMensagem("document", null)).toBe("documento");
    expect(tipoDaMensagem("video", null)).toBe("video");
    expect(tipoDaMensagem(null, null)).toBe("texto");
    expect(tipoDaMensagem("text", {})).toBe("texto");
  });
  it("rótulos em português", () => {
    expect(rotuloTipo("texto")).toBe("Mensagem");
    expect(rotuloTipo("audio")).toBe("Áudio");
    expect(rotuloTipo("imagem")).toBe("Foto");
    expect(rotuloTipo("modelo")).toBe("Modelo");
  });
});

describe("montarCartao: agrupa num cartão só", () => {
  it("tira os dispensados e põe o mais novo primeiro", () => {
    const c = montarCartao(
      [
        envio("velho", { created_at: "2026-12-08T10:00:00Z" }),
        envio("novo", { created_at: "2026-12-08T12:00:00Z" }),
        envio("visto", { created_at: "2026-12-08T13:00:00Z" }),
      ],
      new Set(["visto"]),
      "vendedor",
    );
    expect(c.total).toBe(2);
    expect(c.itens.map((i) => i.id)).toEqual(["novo", "velho"]);
    expect(c.titulo).toBe("2 mensagens não enviadas");
  });

  it("uma só: título no singular", () => {
    expect(montarCartao([envio("a")], new Set(), "vendedor").titulo).toBe("Mensagem não enviada");
  });

  it("mostra até 5 linhas e conta o resto", () => {
    const lista = Array.from({ length: 7 }, (_, i) => envio(`e${i}`, { created_at: `2026-12-08T1${i}:00:00Z` }));
    const c = montarCartao(lista, new Set(), "vendedor");
    expect(c.itens).toHaveLength(5);
    expect(c.restante).toBe(2);
  });

  it("todas com o mesmo motivo de conta (131042): motivo uma vez só no topo", () => {
    const c = montarCartao(
      [envio("a", { codigo: 131042 }), envio("b", { codigo: 131042 })],
      new Set(),
      "vendedor",
    );
    expect(c.motivoComum).toBe("Problema de pagamento da conta do WhatsApp. Avise o Rafael.");
  });

  it("motivos diferentes: sem motivo comum, cada linha tem o seu", () => {
    const c = montarCartao([envio("a", { codigo: 131042 }), envio("b")], new Set(), "vendedor");
    expect(c.motivoComum).toBeNull();
    expect(c.itens.map((i) => i.motivo)).toHaveLength(2);
  });

  it("nada pendente: total 0", () => {
    expect(montarCartao([envio("a")], new Set(["a"]), "vendedor").total).toBe(0);
  });
});
