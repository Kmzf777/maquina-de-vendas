import { describe, expect, it } from "vitest";
import { estadoDaAcao, GRUPOS, montarFila, proximoDiaUtil, instanteDoRetorno, type LinhaFila } from "@/lib/fila-do-dia";
import type { Janela } from "@/lib/repasse-popup";

/**
 * Fila do dia, fatia 2 (H2, H13): o que acontece com o item depois que o vendedor age.
 *   Adiar / Liguei e não atendeu: some até a data e volta como "Retorno marcado".
 *   Encerrar: some.
 *   Em todos: se o cliente escrever depois da ação, volta na hora.
 */

const JOAO = "joao";
// Segunda, 07/12/2026, 11h00 em São Paulo.
const AGORA = new Date("2026-12-07T14:00:00Z");
const JANELA: Janela = { startMin: 600, endMin: 960, weekdays: [1, 2, 3, 4, 5], excludedDates: [] };
const CTX = { agora: AGORA, janelas: new Map([[JOAO, JANELA]]) };
const horasAtras = (h: number) => new Date(AGORA.getTime() - h * 3_600_000).toISOString();
const horasAFrente = (h: number) => new Date(AGORA.getTime() + h * 3_600_000).toISOString();

function linha(parcial: Partial<LinhaFila> & { lead_id: string }): LinhaFila {
  return {
    vendedor_id: JOAO, nome: "Maria Silva", empresa: null, telefone: "5534999990000", segmento: "atacado",
    conversa_id: null, cliente_por_ultimo: false, ultima_do_cliente_em: null, ultima_do_cliente: null,
    repasse_em: null, repasse_motivo: null, repasse_preso: false, orcamento_em: null, orcamento_valor: null,
    orcamento_numero: null, acao_tipo: null, acao_em: null, acao_retornar_em: null, ultima_do_vendedor_em: null,
    ...parcial,
  };
}

describe("estadoDaAcao", () => {
  it("sem ação: normal", () => {
    expect(estadoDaAcao(linha({ lead_id: "a" }), AGORA)).toBe("normal");
  });

  it("adiado com data futura: some", () => {
    expect(
      estadoDaAcao(linha({ lead_id: "a", acao_tipo: "adiado", acao_em: horasAtras(2), acao_retornar_em: horasAFrente(20) }), AGORA),
    ).toBe("oculto");
  });

  it("'não atendeu' com data futura: some do mesmo jeito", () => {
    expect(
      estadoDaAcao(linha({ lead_id: "a", acao_tipo: "nao_atendeu", acao_em: horasAtras(1), acao_retornar_em: horasAFrente(30) }), AGORA),
    ).toBe("oculto");
  });

  it("adiado e a data chegou: volta como retorno", () => {
    expect(
      estadoDaAcao(linha({ lead_id: "a", acao_tipo: "adiado", acao_em: horasAtras(50), acao_retornar_em: horasAtras(1) }), AGORA),
    ).toBe("retorno");
  });

  it("retorno cumprido (vendedor escreveu depois da data): deixa de ser retorno", () => {
    expect(
      estadoDaAcao(
        linha({
          lead_id: "a", acao_tipo: "adiado", acao_em: horasAtras(50), acao_retornar_em: horasAtras(3),
          ultima_do_vendedor_em: horasAtras(1),
        }),
        AGORA,
      ),
    ).toBe("normal");
  });

  it("encerrado: some", () => {
    expect(estadoDaAcao(linha({ lead_id: "a", acao_tipo: "encerrado", acao_em: horasAtras(5) }), AGORA)).toBe("oculto");
  });

  it("cliente escreveu depois da ação: volta na hora, adiado ou encerrado", () => {
    for (const tipo of ["adiado", "nao_atendeu", "encerrado"] as const) {
      const l = linha({
        lead_id: "a", acao_tipo: tipo, acao_em: horasAtras(5),
        acao_retornar_em: tipo === "encerrado" ? null : horasAFrente(48),
        cliente_por_ultimo: true, ultima_do_cliente_em: horasAtras(1),
      });
      expect(estadoDaAcao(l, AGORA)).toBe("normal");
    }
  });

  it("mensagem do cliente ANTES da ação não traz o item de volta", () => {
    const l = linha({
      lead_id: "a", acao_tipo: "encerrado", acao_em: horasAtras(1),
      cliente_por_ultimo: true, ultima_do_cliente_em: horasAtras(3),
    });
    expect(estadoDaAcao(l, AGORA)).toBe("oculto");
  });
});

describe("montarFila com as ações", () => {
  it("item adiado não aparece; encerrado não aparece", () => {
    const fila = montarFila(
      [
        linha({ lead_id: "adiado", repasse_em: horasAtras(3), acao_tipo: "adiado", acao_em: horasAtras(1), acao_retornar_em: horasAFrente(24) }),
        linha({ lead_id: "encerrado", orcamento_em: horasAtras(24 * 9), orcamento_valor: 500, acao_tipo: "encerrado", acao_em: horasAtras(2) }),
        linha({ lead_id: "livre", repasse_em: horasAtras(3) }),
      ],
      CTX,
    );
    expect(fila.map((i) => i.lead_id)).toEqual(["livre"]);
  });

  it("retorno vencido vira o grupo 'retorno', logo depois de 'cliente esperando'", () => {
    expect(GRUPOS).toEqual(["cliente_esperando", "retorno", "repasse_novo", "repasse_atrasado", "preso", "proposta"]);
    const fila = montarFila(
      [
        linha({ lead_id: "repasse", repasse_em: horasAtras(2) }),
        linha({ lead_id: "esperando", cliente_por_ultimo: true, ultima_do_cliente_em: horasAtras(1) }),
        // Proposta que ele adiou e cuja data chegou: sai de "proposta" e vem como retorno.
        linha({
          lead_id: "retorno", orcamento_em: horasAtras(24 * 10), orcamento_valor: 9000,
          acao_tipo: "adiado", acao_em: horasAtras(48), acao_retornar_em: horasAtras(2),
        }),
      ],
      CTX,
    );
    expect(fila.map((i) => [i.lead_id, i.grupo])).toEqual([
      ["esperando", "cliente_esperando"],
      ["retorno", "retorno"],
      ["repasse", "repasse_novo"],
    ]);
  });

  it("retorno sem outro motivo (só a data marcada) também entra", () => {
    const [item] = montarFila(
      [linha({ lead_id: "so-retorno", acao_tipo: "nao_atendeu", acao_em: horasAtras(60), acao_retornar_em: horasAtras(4) })],
      CTX,
    );
    expect(item.grupo).toBe("retorno");
    expect(item.desde).toBe(horasAtras(4));
    expect(item.retorno_por_ligacao).toBe(true);
  });

  it("retorno: janela fechada pede 'ligar'; aberta, 'responder'; sem prazo", () => {
    const fila = montarFila(
      [
        linha({ lead_id: "fechada", acao_tipo: "adiado", acao_em: horasAtras(60), acao_retornar_em: horasAtras(4) }),
        // Cliente escreveu há 20 h, ele adiou há 19 h para hoje cedo: a janela ainda está aberta.
        linha({
          lead_id: "aberta", acao_tipo: "adiado", acao_em: horasAtras(19), acao_retornar_em: horasAtras(1),
          ultima_do_cliente_em: horasAtras(20),
        }),
      ],
      CTX,
    );
    expect(fila.find((i) => i.lead_id === "fechada")!.acao).toBe("ligar");
    const aberta = fila.find((i) => i.lead_id === "aberta")!;
    expect(aberta.grupo).toBe("retorno");
    expect(aberta.acao).toBe("responder");
    expect(fila.every((i) => i.prazo_em === null && !i.atrasado)).toBe(true);
  });

  it("retornos: o que venceu primeiro vem primeiro", () => {
    const fila = montarFila(
      [
        linha({ lead_id: "venceu-agora", acao_tipo: "adiado", acao_em: horasAtras(80), acao_retornar_em: horasAtras(1) }),
        linha({ lead_id: "venceu-ontem", acao_tipo: "adiado", acao_em: horasAtras(80), acao_retornar_em: horasAtras(25) }),
      ],
      CTX,
    );
    expect(fila.map((i) => i.lead_id)).toEqual(["venceu-ontem", "venceu-agora"]);
  });

  it("o item leva a última ação para a tela mostrar ('não atendeu ontem')", () => {
    const [item] = montarFila(
      [linha({ lead_id: "a", acao_tipo: "nao_atendeu", acao_em: horasAtras(30), acao_retornar_em: horasAtras(2) })],
      CTX,
    );
    expect(item.acao_anterior).toEqual({ tipo: "nao_atendeu", em: horasAtras(30) });
  });
});

describe("datas de retorno (horário do vendedor, J2)", () => {
  it("dia escolhido: volta na abertura do horário do vendedor, em São Paulo", () => {
    expect(instanteDoRetorno("2026-12-10", JANELA).toISOString()).toBe("2026-12-10T13:00:00.000Z");
    expect(instanteDoRetorno("2026-12-10", { ...JANELA, startMin: 480 }).toISOString()).toBe("2026-12-10T11:00:00.000Z");
  });

  it("vendedor sem horário: 10h", () => {
    expect(instanteDoRetorno("2026-12-10", undefined).toISOString()).toBe("2026-12-10T13:00:00.000Z");
  });

  it("dia inválido: erro", () => {
    expect(() => instanteDoRetorno("10/12/2026", JANELA)).toThrow();
    expect(() => instanteDoRetorno("2026-02-31", JANELA)).toThrow();
  });

  it("'não atendeu': volta em 2 dias úteis, na abertura", () => {
    // segunda 11h → quarta 10h
    expect(proximoDiaUtil(AGORA, JANELA, 2).toISOString()).toBe("2026-12-09T13:00:00.000Z");
    // sexta 15h → terça 10h (pula o fim de semana)
    expect(proximoDiaUtil(new Date("2026-12-04T18:00:00Z"), JANELA, 2).toISOString()).toBe("2026-12-08T13:00:00.000Z");
  });

  it("pula dia sem expediente (sla_overrides)", () => {
    const comFolga: Janela = { ...JANELA, excludedDates: ["2026-12-08"] };
    expect(proximoDiaUtil(AGORA, comFolga, 2).toISOString()).toBe("2026-12-10T13:00:00.000Z");
  });
});
