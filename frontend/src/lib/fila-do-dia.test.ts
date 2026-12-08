import { describe, expect, it } from "vitest";
import {
  contarPorGrupo,
  montarFila,
  prazoDaResposta,
  vendedorDaFila,
  type LinhaFila,
} from "@/lib/fila-do-dia";
import type { Janela } from "@/lib/repasse-popup";

/**
 * Fila do dia do João (decisões 28, 30, N17, N52, N53, H2 e H13 do Rafael).
 * Regras puras: em que grupo cada lead cai, em que ordem, o que o vendedor faz e o prazo.
 */

const JOAO = "joao";
// Segunda, 07/12/2026, 11h00 em São Paulo (14h00 UTC).
const AGORA = new Date("2026-12-07T14:00:00Z");
const JANELA: Janela = { startMin: 600, endMin: 960, weekdays: [1, 2, 3, 4, 5], excludedDates: [] };
const CTX = { agora: AGORA, janelas: new Map([[JOAO, JANELA]]) };

const horasAtras = (h: number) => new Date(AGORA.getTime() - h * 3_600_000).toISOString();

function linha(parcial: Partial<LinhaFila> & { lead_id: string }): LinhaFila {
  return {
    vendedor_id: JOAO,
    nome: "Maria Silva",
    empresa: null,
    telefone: "5534999990000",
    segmento: "atacado",
    conversa_id: null,
    cliente_por_ultimo: false,
    ultima_do_cliente_em: null,
    ultima_do_cliente: null,
    repasse_em: null,
    repasse_motivo: null,
    repasse_preso: false,
    orcamento_em: null,
    orcamento_valor: null,
    orcamento_numero: null,
    ...parcial,
  };
}

describe("montarFila — grupos", () => {
  it("cliente que escreveu por último no número do vendedor é 'cliente esperando', para responder", () => {
    const [item] = montarFila(
      [linha({ lead_id: "a", cliente_por_ultimo: true, ultima_do_cliente_em: horasAtras(2), ultima_do_cliente: "tem 1 kg?" })],
      CTX,
    );
    expect(item.grupo).toBe("cliente_esperando");
    expect(item.acao).toBe("responder");
    expect(item.janela_aberta).toBe(true);
    expect(item.janela_fecha_em).toBe(new Date(AGORA.getTime() + 22 * 3_600_000).toISOString());
  });

  it("repasse sem resposta: até 96 h é 'novo', depois disso é 'atrasado'", () => {
    const fila = montarFila(
      [linha({ lead_id: "novo", repasse_em: horasAtras(95) }), linha({ lead_id: "velho", repasse_em: horasAtras(97) })],
      CTX,
    );
    expect(fila.find((i) => i.lead_id === "novo")!.grupo).toBe("repasse_novo");
    expect(fila.find((i) => i.lead_id === "velho")!.grupo).toBe("repasse_atrasado");
    expect(fila.every((i) => i.acao === "abrir_conversa")).toBe(true);
  });

  it("preso trazido dos botões é grupo próprio, mesmo sendo repasse recente", () => {
    const [item] = montarFila([linha({ lead_id: "p", repasse_em: horasAtras(30), repasse_preso: true })], CTX);
    expect(item.grupo).toBe("preso");
  });

  it("proposta com a janela de 24 h fechada vira 'ligar', em qualquer valor (N52)", () => {
    const fila = montarFila(
      [
        linha({ lead_id: "sem-conversa", orcamento_em: horasAtras(24 * 9), orcamento_valor: 180 }),
        linha({ lead_id: "janela-velha", orcamento_em: horasAtras(24 * 5), orcamento_valor: 5630, ultima_do_cliente_em: horasAtras(25) }),
      ],
      CTX,
    );
    for (const item of fila) {
      expect(item.grupo).toBe("proposta");
      expect(item.acao).toBe("ligar");
      expect(item.janela_aberta).toBe(false);
    }
  });

  it("proposta com a janela aberta é para responder pelo WhatsApp, não ligar", () => {
    const [item] = montarFila(
      [linha({ lead_id: "a", orcamento_em: horasAtras(24 * 4), orcamento_valor: 900, ultima_do_cliente_em: horasAtras(3) })],
      CTX,
    );
    expect(item.grupo).toBe("proposta");
    expect(item.acao).toBe("responder");
  });

  it("um lead aparece uma vez só, no grupo mais alto", () => {
    const fila = montarFila(
      [
        linha({
          lead_id: "tudo",
          cliente_por_ultimo: true,
          ultima_do_cliente_em: horasAtras(1),
          repasse_em: horasAtras(5),
          orcamento_em: horasAtras(24 * 10),
          orcamento_valor: 3000,
        }),
        linha({ lead_id: "repasse-e-proposta", repasse_em: horasAtras(5), orcamento_em: horasAtras(24 * 10), orcamento_valor: 100 }),
      ],
      CTX,
    );
    expect(fila).toHaveLength(2);
    expect(fila.find((i) => i.lead_id === "tudo")!.grupo).toBe("cliente_esperando");
    expect(fila.find((i) => i.lead_id === "repasse-e-proposta")!.grupo).toBe("repasse_novo");
  });

  it("linha sem nenhum motivo não entra", () => {
    expect(montarFila([linha({ lead_id: "nada" })], CTX)).toEqual([]);
  });
});

describe("montarFila — ordem", () => {
  it("ordem dos grupos: esperando, repasse novo, repasse atrasado, presos, proposta", () => {
    const fila = montarFila(
      [
        linha({ lead_id: "proposta", orcamento_em: horasAtras(24 * 8), orcamento_valor: 9999 }),
        linha({ lead_id: "preso", repasse_em: horasAtras(30), repasse_preso: true }),
        linha({ lead_id: "atrasado", repasse_em: horasAtras(24 * 6) }),
        linha({ lead_id: "novo", repasse_em: horasAtras(3) }),
        linha({ lead_id: "esperando", cliente_por_ultimo: true, ultima_do_cliente_em: horasAtras(30) }),
      ],
      CTX,
    );
    expect(fila.map((i) => i.lead_id)).toEqual(["esperando", "novo", "atrasado", "preso", "proposta"]);
  });

  it("cliente esperando: janela aberta antes da fechada; entre as abertas, a que fecha primeiro", () => {
    const fila = montarFila(
      [
        linha({ lead_id: "fechada-3d", cliente_por_ultimo: true, ultima_do_cliente_em: horasAtras(72) }),
        linha({ lead_id: "aberta-2h", cliente_por_ultimo: true, ultima_do_cliente_em: horasAtras(2) }),
        linha({ lead_id: "aberta-23h", cliente_por_ultimo: true, ultima_do_cliente_em: horasAtras(23) }),
        linha({ lead_id: "fechada-5d", cliente_por_ultimo: true, ultima_do_cliente_em: horasAtras(120) }),
      ],
      CTX,
    );
    expect(fila.map((i) => i.lead_id)).toEqual(["aberta-23h", "aberta-2h", "fechada-5d", "fechada-3d"]);
  });

  it("repasses: o mais antigo primeiro, no grupo novo e no atrasado", () => {
    const fila = montarFila(
      [
        linha({ lead_id: "n-2h", repasse_em: horasAtras(2) }),
        linha({ lead_id: "n-40h", repasse_em: horasAtras(40) }),
        linha({ lead_id: "a-5d", repasse_em: horasAtras(120) }),
        linha({ lead_id: "a-12d", repasse_em: horasAtras(288) }),
      ],
      CTX,
    );
    expect(fila.map((i) => i.lead_id)).toEqual(["n-40h", "n-2h", "a-12d", "a-5d"]);
  });

  it("presos: o mais recente primeiro", () => {
    const fila = montarFila(
      [
        linha({ lead_id: "p-antigo", repasse_em: horasAtras(40), repasse_preso: true }),
        linha({ lead_id: "p-recente", repasse_em: horasAtras(30), repasse_preso: true }),
      ],
      CTX,
    );
    expect(fila.map((i) => i.lead_id)).toEqual(["p-recente", "p-antigo"]);
  });

  it("propostas: maior valor primeiro; no empate, a mais antiga", () => {
    const fila = montarFila(
      [
        linha({ lead_id: "pequena", orcamento_em: horasAtras(24 * 40), orcamento_valor: 300 }),
        linha({ lead_id: "grande", orcamento_em: horasAtras(24 * 4), orcamento_valor: 8000 }),
        linha({ lead_id: "igual-nova", orcamento_em: horasAtras(24 * 5), orcamento_valor: 1000 }),
        linha({ lead_id: "igual-velha", orcamento_em: horasAtras(24 * 20), orcamento_valor: 1000 }),
      ],
      CTX,
    );
    expect(fila.map((i) => i.lead_id)).toEqual(["grande", "igual-velha", "igual-nova", "pequena"]);
  });
});

describe("prazo da primeira resposta (N49, J2: horário lido da configuração)", () => {
  it("no horário: 15 minutos", () => {
    // segunda 11h00 SP
    expect(prazoDaResposta(new Date("2026-12-07T14:00:00Z"), JANELA).toISOString()).toBe("2026-12-07T14:15:00.000Z");
  });

  it("fora do horário: 30 minutos depois da abertura do próximo dia de trabalho", () => {
    // sexta 18h00 SP → segunda 10h30 SP (13h30 UTC)
    expect(prazoDaResposta(new Date("2026-12-04T21:00:00Z"), JANELA).toISOString()).toBe("2026-12-07T13:30:00.000Z");
    // segunda 08h00 SP → segunda 10h30 SP
    expect(prazoDaResposta(new Date("2026-12-07T11:00:00Z"), JANELA).toISOString()).toBe("2026-12-07T13:30:00.000Z");
  });

  it("segue o horário configurado, não 10h–16h fixo", () => {
    const cedo: Janela = { ...JANELA, startMin: 480 }; // 8h
    expect(prazoDaResposta(new Date("2026-12-04T21:00:00Z"), cedo).toISOString()).toBe("2026-12-07T11:30:00.000Z");
  });

  it("vendedor sem horário cadastrado: 15 minutos sempre", () => {
    expect(prazoDaResposta(new Date("2026-12-05T03:00:00Z"), undefined).toISOString()).toBe("2026-12-05T03:15:00.000Z");
  });

  it("a fila marca atrasado quando o prazo passou, só nos grupos com prazo", () => {
    const fila = montarFila(
      [
        linha({ lead_id: "no-prazo", repasse_em: new Date(AGORA.getTime() - 10 * 60_000).toISOString() }),
        linha({ lead_id: "atrasado", repasse_em: new Date(AGORA.getTime() - 40 * 60_000).toISOString() }),
        linha({ lead_id: "proposta", orcamento_em: horasAtras(24 * 30), orcamento_valor: 10 }),
      ],
      CTX,
    );
    expect(fila.find((i) => i.lead_id === "no-prazo")!.atrasado).toBe(false);
    expect(fila.find((i) => i.lead_id === "atrasado")!.atrasado).toBe(true);
    const proposta = fila.find((i) => i.lead_id === "proposta")!;
    expect(proposta.prazo_em).toBeNull();
    expect(proposta.atrasado).toBe(false);
  });
});

describe("contarPorGrupo", () => {
  it("conta os seis grupos, com zero onde não há item", () => {
    const fila = montarFila(
      [linha({ lead_id: "a", repasse_em: horasAtras(1) }), linha({ lead_id: "b", repasse_em: horasAtras(2) })],
      CTX,
    );
    expect(contarPorGrupo(fila)).toEqual({
      cliente_esperando: 0, retorno: 0, repasse_novo: 2, repasse_atrasado: 0, preso: 0, proposta: 0,
    });
  });
});

describe("vendedorDaFila — quem vê a fila de quem (N53)", () => {
  it("vendedor recebe sempre a própria, mesmo pedindo a de outro ou a de todos", () => {
    expect(vendedorDaFila({ userId: "joao", admin: false, pedido: null })).toBe("joao");
    expect(vendedorDaFila({ userId: "joao", admin: false, pedido: "arthur" })).toBe("joao");
    expect(vendedorDaFila({ userId: "joao", admin: false, pedido: "todos" })).toBe("joao");
  });

  it("administrador vê a de todos por padrão e pode pedir a de um vendedor", () => {
    expect(vendedorDaFila({ userId: "rafa", admin: true, pedido: null })).toBeNull();
    expect(vendedorDaFila({ userId: "rafa", admin: true, pedido: "todos" })).toBeNull();
    expect(vendedorDaFila({ userId: "rafa", admin: true, pedido: "joao" })).toBe("joao");
  });
});
