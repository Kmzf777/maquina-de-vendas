/**
 * GET /api/leads — público do disparo (S14, 07/12/2026).
 *
 * É esta rota que monta a lista de quem recebe um disparo (`create-broadcast-modal`). O PostgREST
 * corta toda resposta em 1.000 linhas, calado. Com um pedido só por consulta:
 *  - sem filtro vinham 1.000 dos ~7 mil leads;
 *  - por funil/etapa/categoria vinham os leads dos 1.000 primeiros cards;
 *  - no filtro "sem card" a lista de exclusão vinha cortada em 1.000 cards (há ~6 mil), e lead
 *    COM card entrava no público.
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";

vi.mock("@/lib/supabase/api", () => ({ getServiceSupabase: vi.fn() }));

import { GET } from "./route";
import { getServiceSupabase } from "@/lib/supabase/api";
import { postgrestFalso, type OpcoesDoFalso } from "@/lib/testes/postgrest-falso";

type Lead = { id: string; created_at: string; last_msg_at: string | null };
type Deal = { id: string; lead_id: string; pipeline_id: string; stage_id: string; category: string | null; leads: Lead };

const p5 = (i: number) => String(i).padStart(5, "0");

/** Leads com `last_msg_at` fora da ordem do id; um em cada sete nunca recebeu mensagem. */
function leads(n: number): Lead[] {
  return Array.from({ length: n }, (_, i) => ({
    id: `lead-${p5(i)}`,
    created_at: new Date(Date.UTC(2026, 0, 1) + i * 3_600_000).toISOString(),
    last_msg_at: i % 7 === 0 ? null : new Date(Date.UTC(2026, 10, 1) + ((i * 7919) % n) * 60_000).toISOString(),
  }));
}

function deal(i: number, lead: Lead, extra: Partial<Deal> = {}): Deal {
  return {
    id: `deal-${p5(i)}`,
    lead_id: lead.id,
    pipeline_id: "funil-a",
    stage_id: "etapa-1",
    category: null,
    leads: lead,
    ...extra,
  };
}

function instalar(tabelas: { leads: Lead[]; deals: Deal[] }, opcoes?: OpcoesDoFalso) {
  const falso = postgrestFalso(tabelas as never, opcoes);
  vi.mocked(getServiceSupabase).mockResolvedValue(falso.cliente as never);
  return falso;
}

const chamar = (qs: string) => GET(new NextRequest(`http://localhost/api/leads?${qs}`));

afterEach(() => vi.clearAllMocks());

describe("GET /api/leads — público sem filtro", () => {
  it("devolve os 2.500 leads, cada um uma vez", async () => {
    instalar({ leads: leads(2500), deals: [] });
    const res = await chamar("");
    expect(res.status).toBe(200);
    const corpo: Lead[] = await res.json();
    expect(corpo).toHaveLength(2500);
    expect(new Set(corpo.map((l) => l.id)).size).toBe(2500);
  });

  it("mantém a ordem da tela: última mensagem mais recente primeiro, sem mensagem no fim", async () => {
    instalar({ leads: leads(1500), deals: [] });
    const corpo: Lead[] = await (await chamar("")).json();
    const primeiroNulo = corpo.findIndex((l) => l.last_msg_at === null);
    expect(primeiroNulo).toBeGreaterThan(0);
    expect(corpo.slice(primeiroNulo).every((l) => l.last_msg_at === null)).toBe(true);
    const datas = corpo.slice(0, primeiroNulo).map((l) => Date.parse(l.last_msg_at!));
    expect(datas).toEqual([...datas].sort((a, b) => b - a));
  });

  it("filtro de data continua no servidor e o resultado passa de 1.000", async () => {
    const todos = leads(3000);
    instalar({ leads: todos, deals: [] });
    const corte = todos[500].created_at;
    const corpo: Lead[] = await (await chamar(`created_after=${encodeURIComponent(corte)}`)).json();
    expect(corpo).toHaveLength(2500);
    expect(corpo.every((l) => l.created_at >= corte)).toBe(true);
  });

  it("erro numa página vira 500: público pela metade não é devolvido como inteiro", async () => {
    instalar(
      { leads: leads(2500), deals: [] },
      { interceptar: (p) => (p.de === 1000 ? { data: null, error: { message: "timeout" } } : undefined) },
    );
    const res = await chamar("");
    expect(res.status).toBe(500);
    expect(Array.isArray(await res.json())).toBe(false);
  });
});

describe("GET /api/leads?no_deal=true — leads sem card", () => {
  /** 3.000 leads; os 2.200 primeiros têm card e 400 deles têm dois (2.600 cards). */
  function base() {
    const todos = leads(3000);
    const cards = [
      ...todos.slice(0, 2200).map((l, i) => deal(i, l)),
      ...todos.slice(0, 400).map((l, i) => deal(2200 + i, l, { pipeline_id: "funil-b" })),
    ];
    return { todos, cards };
  }

  it("exclui TODOS os leads que têm card, mesmo com mais de 1.000 cards", async () => {
    const { todos, cards } = base();
    instalar({ leads: todos, deals: cards });
    const res = await chamar("no_deal=true");
    expect(res.status).toBe(200);
    const corpo: Lead[] = await res.json();
    const comCard = new Set(cards.map((c) => c.lead_id));
    expect(corpo.filter((l) => comCard.has(l.id))).toEqual([]);
    expect(corpo).toHaveLength(800);
    expect(new Set(corpo.map((l) => l.id))).toEqual(new Set(todos.slice(2200).map((l) => l.id)));
  });

  it("não monta `in (...)` gigante na URL com os ids excluídos", async () => {
    const { todos, cards } = base();
    const { pedidos } = instalar({ leads: todos, deals: cards });
    await chamar("no_deal=true");
    expect(pedidos.flatMap((p) => p.filtros).filter(([nome]) => nome === "not.in" || nome === "in")).toEqual([]);
  });

  it("erro ao ler os cards vira 500 (antes: seguia sem excluir ninguém)", async () => {
    const { todos, cards } = base();
    instalar(
      { leads: todos, deals: cards },
      { interceptar: (p) => (p.tabela === "deals" ? { data: null, error: { message: "timeout" } } : undefined) },
    );
    const res = await chamar("no_deal=true");
    expect(res.status).toBe(500);
  });

  it("respeita o filtro de data junto com o 'sem card'", async () => {
    const { todos, cards } = base();
    instalar({ leads: todos, deals: cards });
    const corte = todos[2500].created_at;
    const corpo: Lead[] = await (await chamar(`no_deal=true&created_after=${encodeURIComponent(corte)}`)).json();
    expect(corpo).toHaveLength(500);
  });
});

describe("GET /api/leads?pipeline_id= — público por funil, etapa e categoria", () => {
  it("funil com 1.030 cards de 1.028 leads devolve os 1.028", async () => {
    const todos = leads(1400);
    const cards = [
      ...todos.slice(0, 1028).map((l, i) => deal(i, l)),
      deal(1028, todos[0]),
      deal(1029, todos[1]),
      ...todos.slice(1028).map((l, i) => deal(2000 + i, l, { pipeline_id: "funil-b" })),
    ];
    instalar({ leads: todos, deals: cards });
    const corpo: Lead[] = await (await chamar("pipeline_id=funil-a")).json();
    expect(corpo).toHaveLength(1028);
    expect(new Set(corpo.map((l) => l.id))).toEqual(new Set(todos.slice(0, 1028).map((l) => l.id)));
  });

  it("etapa e categoria com mais de 1.000 cards: ninguém fica de fora, ninguém de outra etapa entra", async () => {
    const todos = leads(2600);
    const cards = todos.map((l, i) =>
      deal(i, l, i < 1300 ? { stage_id: "etapa-x", category: "atacado" } : { stage_id: "etapa-y", category: "consumo" }),
    );
    instalar({ leads: todos, deals: cards });
    const porEtapa: Lead[] = await (await chamar("stage_id=etapa-x")).json();
    expect(new Set(porEtapa.map((l) => l.id))).toEqual(new Set(todos.slice(0, 1300).map((l) => l.id)));
    const porCategoria: Lead[] = await (await chamar("deal_category=consumo")).json();
    expect(porCategoria).toHaveLength(1300);
  });

  it("erro na segunda página dos cards vira 500", async () => {
    const todos = leads(1500);
    instalar(
      { leads: todos, deals: todos.map((l, i) => deal(i, l)) },
      { interceptar: (p) => (p.de === 1000 ? { data: null, error: { message: "timeout" } } : undefined) },
    );
    expect((await chamar("pipeline_id=funil-a")).status).toBe(500);
  });
});
