import { describe, expect, it } from "vitest";
import { buscarCardsAbertos, validarAcao, vendedorDaAcao } from "@/lib/fila-do-dia-acao";
import type { Janela } from "@/lib/repasse-popup";

/**
 * Servidor da fatia 2: o que a rota aceita gravar e de quem (N53, H2).
 */

// Segunda, 07/12/2026, 11h00 em São Paulo.
const AGORA = new Date("2026-12-07T14:00:00Z");
const JANELA: Janela = { startMin: 600, endMin: 960, weekdays: [1, 2, 3, 4, 5], excludedDates: [] };
const LEAD = "11111111-2222-4333-8444-555555555555";
const ctx = { agora: AGORA, janela: JANELA };

describe("vendedorDaAcao", () => {
  it("vendedor age sempre na própria fila; pedir a de outro é recusado", () => {
    expect(vendedorDaAcao({ userId: "joao", admin: false, pedido: undefined })).toEqual({ ok: true, vendedorId: "joao" });
    expect(vendedorDaAcao({ userId: "joao", admin: false, pedido: "joao" })).toEqual({ ok: true, vendedorId: "joao" });
    expect(vendedorDaAcao({ userId: "joao", admin: false, pedido: "arthur" })).toEqual({ ok: false, status: 403 });
  });

  it("administrador precisa dizer de qual vendedor é o item", () => {
    expect(vendedorDaAcao({ userId: "rafa", admin: true, pedido: undefined })).toEqual({ ok: false, status: 400 });
    expect(vendedorDaAcao({ userId: "rafa", admin: true, pedido: "joao" })).toEqual({ ok: true, vendedorId: "joao" });
  });
});

describe("validarAcao", () => {
  it("adiar: grava a data escolhida na abertura do horário do vendedor", () => {
    const r = validarAcao({ lead_id: LEAD, tipo: "adiado", retornar_dia: "2026-12-10", grupo: "proposta", nota: " pediu dia 10 " }, ctx);
    expect(r).toEqual({
      ok: true,
      linha: {
        lead_id: LEAD, tipo: "adiado", por_ligacao: false, grupo: "proposta",
        retornar_em: "2026-12-10T13:00:00.000Z", motivo_codigo: null, nota: "pediu dia 10",
      },
    });
  });

  it("adiar pelo 'Liguei' (falou e marcou retorno) marca por_ligacao", () => {
    const r = validarAcao({ lead_id: LEAD, tipo: "adiado", retornar_dia: "2026-12-09", por_ligacao: true }, ctx);
    expect(r.ok && r.linha.por_ligacao).toBe(true);
  });

  it("adiar exige data, e data que já passou ou passa de 180 dias é recusada", () => {
    expect(validarAcao({ lead_id: LEAD, tipo: "adiado" }, ctx).ok).toBe(false);
    expect(validarAcao({ lead_id: LEAD, tipo: "adiado", retornar_dia: "2026-12-07" }, ctx).ok).toBe(false); // hoje 10h já passou
    expect(validarAcao({ lead_id: LEAD, tipo: "adiado", retornar_dia: "2026-12-01" }, ctx).ok).toBe(false);
    expect(validarAcao({ lead_id: LEAD, tipo: "adiado", retornar_dia: "2027-07-01" }, ctx).ok).toBe(false);
    expect(validarAcao({ lead_id: LEAD, tipo: "adiado", retornar_dia: "amanhã" }, ctx).ok).toBe(false);
  });

  it("'não atendeu': volta sozinho em 2 dias úteis e conta como ligação", () => {
    const r = validarAcao({ lead_id: LEAD, tipo: "nao_atendeu", grupo: "proposta", retornar_dia: "2030-01-01" }, ctx);
    expect(r).toEqual({
      ok: true,
      linha: {
        lead_id: LEAD, tipo: "nao_atendeu", por_ligacao: true, grupo: "proposta",
        retornar_em: "2026-12-09T13:00:00.000Z", motivo_codigo: null, nota: null,
      },
    });
  });

  it("encerrar: exige um dos 9 motivos; 'comprou de outro' exige o nome, que vai na nota", () => {
    expect(validarAcao({ lead_id: LEAD, tipo: "encerrado" }, ctx).ok).toBe(false);
    expect(validarAcao({ lead_id: LEAD, tipo: "encerrado", motivo_codigo: "caro" }, ctx).ok).toBe(false);
    expect(validarAcao({ lead_id: LEAD, tipo: "encerrado", motivo_codigo: "comprou_outro" }, ctx).ok).toBe(false);
    const r = validarAcao({ lead_id: LEAD, tipo: "encerrado", motivo_codigo: "comprou_outro", concorrente: "Café X" }, ctx);
    expect(r.ok && r.linha).toMatchObject({ tipo: "encerrado", motivo_codigo: "comprou_outro", retornar_em: null, nota: "Comprou de: Café X" });
  });

  it("encerrar pelo 'Liguei' (não quer) marca por_ligacao", () => {
    const r = validarAcao({ lead_id: LEAD, tipo: "encerrado", motivo_codigo: "preco_margem", por_ligacao: true }, ctx);
    expect(r.ok && r.linha.por_ligacao).toBe(true);
  });

  it("recusa tipo desconhecido, lead que não é id, grupo fora da lista e nota longa", () => {
    expect(validarAcao({ lead_id: LEAD, tipo: "apagar" }, ctx).ok).toBe(false);
    expect(validarAcao({ lead_id: "1; drop table", tipo: "encerrado", motivo_codigo: "frete" }, ctx).ok).toBe(false);
    expect(validarAcao({ lead_id: LEAD, tipo: "encerrado", motivo_codigo: "frete", grupo: "qualquer" }, ctx).ok).toBe(false);
    expect(validarAcao({ lead_id: LEAD, tipo: "encerrado", motivo_codigo: "frete", nota: "x".repeat(501) }, ctx).ok).toBe(false);
    expect(validarAcao(null, ctx).ok).toBe(false);
  });

  it("toda recusa vem com a mensagem em português para a tela", () => {
    const r = validarAcao({ lead_id: LEAD, tipo: "adiado" }, ctx);
    expect(r.ok).toBe(false);
    if (!r.ok) expect(r.erro).toMatch(/data/i);
  });
});

// ── Cards que "Encerrar" leva a Perdido ─────────────────────────────────────

type Linhas = Record<string, Array<Record<string, unknown>>>;

/** Banco de mentira: aplica eq/in/is em memória, como o PostgREST faria. */
function banco(tabelas: Linhas) {
  const consultas: Array<{ tabela: string; filtros: Array<[string, string, unknown]> }> = [];
  return {
    consultas,
    from(tabela: string) {
      const filtros: Array<[string, string, unknown]> = [];
      const q = {
        select: () => q,
        eq: (c: string, v: unknown) => (filtros.push(["eq", c, v]), q),
        in: (c: string, v: unknown[]) => (filtros.push(["in", c, v]), q),
        is: (c: string, v: unknown) => (filtros.push(["is", c, v]), q),
        then: (resolve: (r: { data: unknown[]; error: null }) => unknown) => {
          consultas.push({ tabela, filtros });
          const data = (tabelas[tabela] ?? []).filter((linha) =>
            filtros.every(([op, c, v]) =>
              op === "eq" ? linha[c] === v : op === "in" ? (v as unknown[]).includes(linha[c]) : linha[c] === v,
            ),
          );
          return Promise.resolve({ data, error: null }).then(resolve);
        },
      };
      return q;
    },
  };
}

describe("buscarCardsAbertos", () => {
  const tabelas: Linhas = {
    pipelines: [
      { id: "p-atacado", owner_user_id: "joao" },
      { id: "p-pl", owner_user_id: "joao" },
      { id: "p-arthur", owner_user_id: "arthur" },
    ],
    pipeline_stages: [
      { id: "s-novo", pipeline_id: "p-atacado", key: "novo" },
      { id: "s-perdido-at", pipeline_id: "p-atacado", key: "fechado_perdido" },
      { id: "s-ganho-pl", pipeline_id: "p-pl", key: "fechado_ganho" },
      { id: "s-perdido-pl", pipeline_id: "p-pl", key: "fechado_perdido" },
      { id: "s-perdido-ar", pipeline_id: "p-arthur", key: "fechado_perdido" },
    ],
    deals: [
      { id: "d1", lead_id: LEAD, pipeline_id: "p-atacado", stage_id: "s-novo", closed_at: null },
      { id: "d2", lead_id: LEAD, pipeline_id: "p-pl", stage_id: "s-ganho-pl", closed_at: null }, // já ganho: fica
      { id: "d3", lead_id: LEAD, pipeline_id: "p-arthur", stage_id: "s-perdido-ar", closed_at: null }, // de outro: fica
      { id: "d4", lead_id: "outro-lead", pipeline_id: "p-atacado", stage_id: "s-novo", closed_at: null },
    ],
  };

  it("devolve só os cards abertos do lead nos funis do vendedor, com a etapa de perda de cada funil", async () => {
    const sb = banco(tabelas);
    const cards = await buscarCardsAbertos(sb as never, { leadId: LEAD, vendedorId: "joao" });
    expect(cards).toEqual([{ deal_id: "d1", pipeline_id: "p-atacado", perdido_stage_id: "s-perdido-at" }]);
  });

  it("vendedor sem funil: nenhum card, e não consulta deals de ninguém", async () => {
    const sb = banco(tabelas);
    expect(await buscarCardsAbertos(sb as never, { leadId: LEAD, vendedorId: "ninguem" })).toEqual([]);
    expect(sb.consultas.some((c) => c.tabela === "deals")).toBe(false);
  });

  it("funil sem etapa de perda: o card volta sem destino (a tela avisa para mover no quadro)", async () => {
    const sb = banco({
      ...tabelas,
      pipeline_stages: tabelas.pipeline_stages.filter((s) => s.id !== "s-perdido-at"),
    });
    const cards = await buscarCardsAbertos(sb as never, { leadId: LEAD, vendedorId: "joao" });
    expect(cards).toEqual([{ deal_id: "d1", pipeline_id: "p-atacado", perdido_stage_id: null }]);
  });
});
