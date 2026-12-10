import { describe, expect, it } from "vitest";
import { formatarWhatsApp, linkWhatsAppWeb, pontosDeVenda, type Representante } from "./representantes";

const BASE: Representante = {
  id: "r1",
  nome: "Maria",
  whatsapp: "34999999999",
  email: null,
  atende_cafeterias: false,
  atende_emporios: false,
  atende_supermercados: false,
  atende_outros: false,
  outros_pontos: null,
  marcas_que_vende: null,
  vende_por_mes: null,
  origem: "site",
  criado_em: "2026-12-08T15:00:00Z",
};

describe("linkWhatsAppWeb", () => {
  it("abre o WhatsApp Web com 55 + só dígitos", () => {
    expect(linkWhatsAppWeb("34999999999")).toBe("https://web.whatsapp.com/send?phone=5534999999999");
  });

  it("limpa máscara", () => {
    expect(linkWhatsAppWeb("(34) 99999-9999")).toBe("https://web.whatsapp.com/send?phone=5534999999999");
  });

  it("não duplica o 55 de quem já veio com DDI", () => {
    expect(linkWhatsAppWeb("5534999999999")).toBe("https://web.whatsapp.com/send?phone=5534999999999");
    expect(linkWhatsAppWeb("553433334444")).toBe("https://web.whatsapp.com/send?phone=553433334444");
  });

  it("nunca usa o wa.me nem a API do CRM", () => {
    expect(linkWhatsAppWeb("34999999999")).toMatch(/^https:\/\/web\.whatsapp\.com\/send\?phone=/);
  });
});

describe("formatarWhatsApp", () => {
  it("celular e fixo no formato do formulário", () => {
    expect(formatarWhatsApp("34999999999")).toBe("(34) 99999-9999");
    expect(formatarWhatsApp("3433334444")).toBe("(34) 3333-4444");
  });

  it("devolve como veio quando não reconhece", () => {
    expect(formatarWhatsApp("123")).toBe("123");
  });
});

describe("pontosDeVenda", () => {
  it("lista o que atende, com o texto de outros", () => {
    expect(
      pontosDeVenda({ ...BASE, atende_cafeterias: true, atende_supermercados: true, atende_outros: true, outros_pontos: "padarias" }),
    ).toBe("Cafeterias, Supermercados, Outros: padarias");
  });

  it("outros sem texto", () => {
    expect(pontosDeVenda({ ...BASE, atende_emporios: true, atende_outros: true })).toBe("Empórios, Outros");
  });

  it("nenhum ponto", () => {
    expect(pontosDeVenda(BASE)).toBe("Nenhum");
  });
});
