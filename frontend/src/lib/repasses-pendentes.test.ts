import { describe, it, expect } from "vitest";
import { buscarRepassesPendentes, JANELA_HORAS } from "./repasses-pendentes";

type Chamada = [string, ...unknown[]];
type Tabelas = Record<string, (chamadas: Chamada[]) => unknown[]>;

/** Dublê do client do Supabase: toda chamada encadeia; `await` devolve as linhas da tabela. */
function sbFalso(tabelas: Tabelas, registro: { tabela: string; chamadas: Chamada[] }[] = []) {
  return {
    from(tabela: string) {
      const chamadas: Chamada[] = [];
      registro.push({ tabela, chamadas });
      const cadeia: Record<string, unknown> = {};
      const proxy: unknown = new Proxy(cadeia, {
        get(_t, prop: string) {
          if (prop === "then") {
            return (ok: (v: unknown) => unknown) =>
              Promise.resolve({ data: (tabelas[tabela] ?? (() => []))(chamadas), error: null }).then(ok);
          }
          return (...args: unknown[]) => {
            chamadas.push([prop, ...args]);
            return proxy;
          };
        },
      });
      return proxy;
    },
  };
}

const JOAO = "1c3c78ed-0000-0000-0000-000000000001";
const ARTHUR = "c504390c-0000-0000-0000-000000000002";
const AGORA = new Date("2026-12-07T11:00:00-03:00");

function evento(id: string, leadId: string, occurredAt: string, meta: Record<string, unknown> = {}) {
  return {
    id, lead_id: leadId, occurred_at: occurredAt,
    metadata: {
      vendedor_id: JOAO, vendedor: "João Brás", segmento: "atacado", motivo: "x",
      motivo_codigo: "pediu_vendedor", conversation_id: `conv-${leadId}`, ...meta,
    },
  };
}

function base(eventos: unknown[], extra: Partial<Tabelas> = {}): Tabelas {
  return {
    lead_events: () => eventos,
    vendedores: () => [
      { id: JOAO, atende_no_crm: true, ativo: true },
      { id: ARTHUR, atende_no_crm: false, ativo: true },
    ],
    leads: () => [
      { id: "l1", name: "marcos antônio da silva", segmento: "atacado" },
      { id: "l2", name: "Ana Paula", segmento: null },
    ],
    messages: () => [],
    sla_seller_config: () => [
      { user_id: JOAO, window_start_minute: 600, window_end_minute: 960, active_weekdays: [1, 2, 3, 4, 5] },
    ],
    sla_overrides: () => [{ user_id: null, start_date: "2026-12-25", end_date: "2026-12-26" }],
    ...extra,
  } as Tabelas;
}

describe("buscarRepassesPendentes", () => {
  it("vendedor: só os repasses dele, com primeiro nome, segmento e motivo", async () => {
    const sb = sbFalso(base([
      evento("e1", "l1", "2026-12-07T10:58:00-03:00"),
      evento("e2", "l2", "2026-12-07T10:59:00-03:00", { vendedor_id: "outro-vendedor" }),
    ]));
    const r = await buscarRepassesPendentes(sb as never, { userId: JOAO, admin: false, agora: AGORA });
    expect(r.repasses).toHaveLength(1);
    expect(r.repasses[0]).toMatchObject({
      id: "e1", lead_id: "l1", primeiro_nome: "Marcos", segmento: "atacado",
      motivo_codigo: "pediu_vendedor", vendedor_id: JOAO, meu: true,
    });
    expect(r.recebe_repasse).toBe(true);
    // Só o primeiro nome sai do servidor.
    expect(JSON.stringify(r)).not.toContain("silva");
  });

  it("admin: vê os de todo vendedor que atende no CRM, marcados como não seus; exportação fica fora", async () => {
    const sb = sbFalso(base([
      evento("e1", "l1", "2026-12-07T10:58:00-03:00"),
      evento("e2", "l2", "2026-12-07T10:59:00-03:00", { vendedor_id: ARTHUR, vendedor: "Arthur" }),
    ]));
    const r = await buscarRepassesPendentes(sb as never, { userId: "admin-id", admin: true, agora: AGORA });
    expect(r.repasses.map((x) => x.id)).toEqual(["e1"]);
    expect(r.repasses[0].meu).toBe(false);
    expect(r.recebe_repasse).toBe(false);
  });

  it("lead que já recebeu mensagem do vendedor depois do repasse sai da lista", async () => {
    const sb = sbFalso(base(
      [evento("e1", "l1", "2026-12-07T10:50:00-03:00"), evento("e2", "l2", "2026-12-07T10:55:00-03:00")],
      {
        messages: (ch) =>
          ch.some(([m, c, v]) => m === "eq" && c === "sent_by" && v === "seller")
            ? [
                { lead_id: "l1", created_at: "2026-12-07T10:56:00-03:00" }, // depois: respondeu
                { lead_id: "l2", created_at: "2026-12-07T09:00:00-03:00" }, // antes: não conta
              ]
            : [],
      },
    ));
    const r = await buscarRepassesPendentes(sb as never, { userId: JOAO, admin: false, agora: AGORA });
    expect(r.repasses.map((x) => x.id)).toEqual(["e2"]);
  });

  it("H93/18 A: mensagem do vendedor que a Meta não entregou NÃO tira o lead da lista", async () => {
    // A resposta só conta se não falhou: o filtro vai no banco, sem excluir o nulo das antigas.
    const registro: { tabela: string; chamadas: Chamada[] }[] = [];
    const sb = sbFalso(base(
      [evento("e1", "l1", "2026-12-07T10:50:00-03:00")],
      {
        messages: (ch) => {
          const pedeResposta = ch.some(([m, c, v]) => m === "eq" && c === "sent_by" && v === "seller");
          const filtraFalha = ch.some(
            ([m, v]) => m === "or" && v === "delivery_status.is.null,delivery_status.not.in.(failed,undelivered)",
          );
          // Banco simulado: a única mensagem depois do repasse falhou; só aparece sem o filtro.
          return pedeResposta && !filtraFalha ? [{ lead_id: "l1", created_at: "2026-12-07T10:56:00-03:00" }] : [];
        },
      },
    ), registro);
    const r = await buscarRepassesPendentes(sb as never, { userId: JOAO, admin: false, agora: AGORA });
    expect(r.repasses.map((x) => x.id)).toEqual(["e1"]);
  });

  it("dois repasses do mesmo lead: fica só o mais recente", async () => {
    const sb = sbFalso(base([
      evento("e1", "l1", "2026-12-07T09:00:00-03:00"),
      evento("e3", "l1", "2026-12-07T10:58:00-03:00"),
    ]));
    const r = await buscarRepassesPendentes(sb as never, { userId: JOAO, admin: false, agora: AGORA });
    expect(r.repasses.map((x) => x.id)).toEqual(["e3"]);
  });

  it("resumo vem da nota de transbordo da mesma conversa", async () => {
    const sb = sbFalso(base([evento("e1", "l1", "2026-12-07T10:58:00-03:00")], {
      messages: (ch) =>
        ch.some(([m]) => m === "like")
          ? [{
              conversation_id: "conv-l1", created_at: "2026-12-07T10:58:01-03:00",
              content: "[button_flow] ➡️ [TRANSBORDO p/ João Brás] x. 📋 Respondeu nos botões — Negócio: Cafeteria. Estado: repassado sem qualificar.",
            }]
          : [],
    }));
    const r = await buscarRepassesPendentes(sb as never, { userId: JOAO, admin: false, agora: AGORA });
    expect(r.repasses[0].resumo).toBe("Negócio: Cafeteria.");
  });

  it("consulta só a janela recente de lead_events", async () => {
    const registro: { tabela: string; chamadas: Chamada[] }[] = [];
    const sb = sbFalso(base([]), registro);
    const r = await buscarRepassesPendentes(sb as never, { userId: JOAO, admin: false, agora: AGORA });
    expect(r.repasses).toEqual([]);
    const le = registro.find((x) => x.tabela === "lead_events")!;
    expect(le.chamadas).toContainEqual(["eq", "event_type", "repasse"]);
    const desde = new Date(AGORA.getTime() - JANELA_HORAS * 3_600_000).toISOString();
    expect(le.chamadas).toContainEqual(["gte", "occurred_at", desde]);
    // Sem repasse, nada de consultar mensagens nem leads.
    expect(registro.some((x) => x.tabela === "messages")).toBe(false);
  });

  it("devolve a janela de cada vendedor lida de sla_seller_config, com as datas excluídas", async () => {
    const sb = sbFalso(base([evento("e1", "l1", "2026-12-07T10:58:00-03:00")]));
    const r = await buscarRepassesPendentes(sb as never, { userId: JOAO, admin: false, agora: AGORA });
    expect(r.janelas).toEqual([
      { user_id: JOAO, startMin: 600, endMin: 960, weekdays: [1, 2, 3, 4, 5], excludedDates: ["2026-12-25", "2026-12-26"] },
    ]);
  });

  // O PostgREST devolve no máximo 1.000 linhas por pedido, e o `limit(5000)` de antes não
  // mudava isso: com muita mensagem na janela, a resposta do vendedor podia ficar de fora e
  // o lead respondido continuava "esperando". A leitura agora anda em páginas, em ordem.
  it("lê as mensagens do vendedor em páginas: resposta que só vem na 2ª página conta", async () => {
    const registro: { tabela: string; chamadas: Chamada[] }[] = [];
    const cheia = Array.from({ length: 1000 }, () => ({ lead_id: "outro", created_at: "2026-12-07T10:00:00-03:00" }));
    const sb = sbFalso(base(
      [evento("e1", "l1", "2026-12-07T10:50:00-03:00"), evento("e2", "l2", "2026-12-07T10:55:00-03:00")],
      {
        messages: (ch) => {
          if (!ch.some(([m, c, v]) => m === "eq" && c === "sent_by" && v === "seller")) return [];
          const faixa = ch.find(([m]) => m === "range");
          if (!faixa) return cheia; // sem paginar, só viria a primeira leva
          return faixa[1] === 0 ? cheia : [{ lead_id: "l1", created_at: "2026-12-07T10:56:00-03:00" }];
        },
      },
    ), registro);
    const r = await buscarRepassesPendentes(sb as never, { userId: JOAO, admin: false, agora: AGORA });
    expect(r.repasses.map((x) => x.id)).toEqual(["e2"]);

    const leituras = registro.filter(
      (x) => x.tabela === "messages" && x.chamadas.some(([m, c, v]) => m === "eq" && c === "sent_by" && v === "seller"),
    );
    expect(leituras).toHaveLength(2);
    expect(leituras[0].chamadas).toContainEqual(["range", 0, 999]);
    expect(leituras[1].chamadas).toContainEqual(["range", 1000, 1999]);
    // Ordem estável: sem `order`, páginas diferentes podem repetir ou pular linhas.
    for (const l of leituras) expect(l.chamadas.some(([m]) => m === "order")).toBe(true);
  });
});
