import { describe, it, expect } from "vitest";
import {
  mapKpis,
  mapConversion,
  mapOutbound,
  mapFollowups,
} from "@/lib/dashboard-mappers";

describe("mapKpis", () => {
  it("mapeia linha da RPC com numerics como string (PostgREST)", () => {
    const r = mapKpis({
      leads_new: "17", leads_prev: "29",
      active_with_ai: 13, active_awaiting_lead: 13,
      conversations_attended: "73", handoffs: 43,
      qualification_rate: "0.0137",
      sla_median_minutes: "38.5", sla_p95_minutes: "190.2", sla_samples: 12,
      cost_per_handoff_usd: "0.1531", cost_per_atendimento_usd: "0.0682",
    });
    expect(r.leads_new).toBe(17);
    expect(r.leads_trend_pct).toBe(-41.4); // (17-29)/29 = -41,4%
    expect(r.qualification_rate).toBe(0.0137);
    expect(r.sla_median_minutes).toBe(38.5);
    expect(r.cost_per_handoff_usd).toBe(0.1531);
  });

  it("período anterior vazio -> tendência null (não Infinity/NaN)", () => {
    const r = mapKpis({
      leads_new: 5, leads_prev: 0,
      active_with_ai: 0, active_awaiting_lead: 0,
      conversations_attended: 0, handoffs: 0, qualification_rate: 0,
      sla_median_minutes: null, sla_p95_minutes: null, sla_samples: 0,
      cost_per_handoff_usd: null, cost_per_atendimento_usd: null,
    });
    expect(r.leads_trend_pct).toBeNull();
    expect(r.sla_median_minutes).toBeNull();
    expect(r.cost_per_handoff_usd).toBeNull();
  });

  it("linha ausente -> zeros/nulls (não 500)", () => {
    const r = mapKpis(undefined);
    expect(r.leads_new).toBe(0);
    expect(r.sla_samples).toBe(0);
    expect(r.sla_median_minutes).toBeNull();
    expect(r.contacts_new).toBeNull();
  });

  // b67f1c6b: leads_new passa a ser a D1; "Todos os contatos" = contacts_new (created_at)
  it("contacts_new (string do PostgREST) vira número; ausente (RPC antiga) vira null", () => {
    const base = {
      leads_new: "439", leads_prev: "400",
      active_with_ai: 0, active_awaiting_lead: 0,
      conversations_attended: 0, handoffs: 0, qualification_rate: "0.37",
      sla_median_minutes: null, sla_p95_minutes: null, sla_samples: 0,
      cost_per_handoff_usd: null, cost_per_atendimento_usd: null,
    };
    const r = mapKpis({ ...base, contacts_new: "505" });
    expect(r.contacts_new).toBe(505);
    expect(r.leads_new).toBe(439);
    expect(r.qualification_rate).toBe(0.37);
    expect(mapKpis(base).contacts_new).toBeNull();
  });
});

describe("mapKpis — F8 (20261201_f8_painel.sql)", () => {
  const antiga = {
    leads_new: 1, leads_prev: 1, active_with_ai: 0, active_awaiting_lead: 0,
    conversations_attended: 0, handoffs: 0, qualification_rate: 0,
    sla_median_minutes: "14.0", sla_p95_minutes: null, sla_samples: 208,
    cost_per_handoff_usd: null, cost_per_atendimento_usd: null,
  };

  it("RPC antiga (sem as colunas) -> nulls, e a tela cai no SLA útil", () => {
    const r = mapKpis(antiga);
    expect(r.sla_corrido_median_minutes).toBeNull();
    expect(r.no_contact_24h_rate).toBeNull();
    expect(r.qualified_politica).toBeNull();
    expect(r.qualified_politica_rate).toBeNull();
    expect(r.handoffs_pediu_humano).toBeNull();
  });

  it("tempo corrido e % sem contato em 24 h (ensaio em prod, nov/2026: 100 de 267)", () => {
    const r = mapKpis({
      ...antiga,
      sla_corrido_median_minutes: "235.1", sla_corrido_p90_minutes: "2876.0",
      sla_corrido_samples: "207", handoffs_24h_base: "267", handoffs_sem_contato_24h: "100",
      attended_leads: "792", qualified_politica: "0", handoffs_pediu_humano: "0",
    });
    expect(r.sla_corrido_median_minutes).toBe(235.1);
    expect(r.sla_corrido_p90_minutes).toBe(2876);
    expect(r.no_contact_24h_rate).toBe(0.3745);
    expect(r.qualified_politica).toBe(0);
    expect(r.qualified_politica_rate).toBe(0);
  });

  it("nenhum repasse com 24 h de idade -> taxa null (não 0%, que pareceria bom)", () => {
    const r = mapKpis({ ...antiga, handoffs_24h_base: 0, handoffs_sem_contato_24h: 0 });
    expect(r.no_contact_24h_rate).toBeNull();
  });
});

describe("mapConversion — F8, três estados", () => {
  it("RPC antiga -> comprou null (a tela mostra 'Ganho' como antes)", () => {
    const r = mapConversion({ leads_total: "590", with_handoff: "85", won: "3" });
    expect(r.bought).toBeNull();
    expect(r.bought_rate).toBeNull();
    expect(r.qualified_politica).toBeNull();
  });

  it("comprou vem da venda real (ensaio em prod, nov/2026: 792 / 266 / 1 / 12 / R$ 30.043)", () => {
    const r = mapConversion({
      leads_total: "792", with_handoff: "266", won: "1",
      qualified_politica: "0", pediu_humano: "0", bought: "12", bought_value: "30043.00",
    });
    expect(r.won).toBe(1);
    expect(r.bought).toBe(12);
    expect(r.bought_value).toBe(30043);
    expect(r.bought_rate).toBe(0.0152);
  });
});

describe("mapConversion", () => {
  it("calcula taxas da coorte (validado contra prod 30d: 590/85/3)", () => {
    const r = mapConversion({ leads_total: "590", with_handoff: "85", won: "3" });
    expect(r.handoff_rate).toBe(0.1441);
    expect(r.win_rate).toBe(0.0051);
  });

  it("coorte vazia -> taxas 0", () => {
    const r = mapConversion({ leads_total: 0, with_handoff: 0, won: 0 });
    expect(r.handoff_rate).toBe(0);
    expect(r.win_rate).toBe(0);
  });
});

describe("mapOutbound", () => {
  it("funil do disparo frio (validado contra prod 30d: 1129/916/196)", () => {
    const r = mapOutbound({ sent: "1129", delivered: "916", replied: "196" });
    expect(r.delivery_rate).toBe(0.8113);
    expect(r.reply_rate).toBe(0.1736);
  });

  it("sem disparos -> taxas 0", () => {
    expect(mapOutbound(undefined).delivery_rate).toBe(0);
  });
});

describe("mapFollowups", () => {
  it("mapeia jsonb by_type e retorno pendente", () => {
    const r = mapFollowups({
      scheduled_today: "9", sent_today: "3", overdue_pending: 0,
      by_type: [{ job_type: "lp_welcome", scheduled: "9", sent: "3" }],
      returns_pending: 2, next_return_at: "2026-07-13T12:00:00+00:00",
    });
    expect(r.by_type).toEqual([{ job_type: "lp_welcome", scheduled: 9, sent: 3 }]);
    expect(r.returns_pending).toBe(2);
    expect(r.next_return_at).toBe("2026-07-13T12:00:00+00:00");
  });

  it("by_type não-array (defensivo) -> lista vazia", () => {
    const r = mapFollowups({
      scheduled_today: 0, sent_today: 0, overdue_pending: 0,
      by_type: null, returns_pending: 0, next_return_at: null,
    });
    expect(r.by_type).toEqual([]);
    expect(r.next_return_at).toBeNull();
  });
});
