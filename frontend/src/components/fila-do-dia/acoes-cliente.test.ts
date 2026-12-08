/**
 * @vitest-environment jsdom
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { encerrarItem, EVENTO_FILA_MUDOU, registrarAdiamento, registrarNaoAtendeu } from "@/components/fila-do-dia/acoes-cliente";
import type { ItemFila } from "@/lib/fila-do-dia";

/** Navegador da fatia 2: a ordem das chamadas e o que acontece quando uma falha. */

const ITEM = { lead_id: "lead-1", vendedor_id: "joao", grupo: "proposta" } as ItemFila;

type Resposta = { status: number; corpo?: unknown };
let respostas: Array<[RegExp, string, Resposta]> = [];
let chamadas: Array<{ url: string; metodo: string; corpo: unknown }> = [];

beforeEach(() => {
  respostas = [];
  chamadas = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const metodo = init?.method ?? "GET";
    chamadas.push({ url, metodo, corpo: init?.body ? JSON.parse(String(init.body)) : undefined });
    const achada = respostas.find(([re, m]) => re.test(url) && m === metodo);
    const r = achada?.[2] ?? { status: 404, corpo: { error: "sem dublê" } };
    return new Response(JSON.stringify(r.corpo ?? {}), { status: r.status });
  }));
});
afterEach(() => vi.unstubAllGlobals());

const responder = (re: RegExp, metodo: string, r: Resposta) => respostas.push([re, metodo, r]);

describe("registrarAdiamento", () => {
  it("manda o dia, o grupo, a nota e o vendedor do item; avisa a fila", async () => {
    responder(/\/api\/me\/fila-do-dia\/acoes$/, "POST", { status: 201 });
    const ouvinte = vi.fn();
    window.addEventListener(EVENTO_FILA_MUDOU, ouvinte);
    await registrarAdiamento({ item: ITEM, retornarDia: "2026-12-10", nota: "pediu dia 10" });
    window.removeEventListener(EVENTO_FILA_MUDOU, ouvinte);
    expect(chamadas).toEqual([{
      url: "/api/me/fila-do-dia/acoes", metodo: "POST",
      corpo: { lead_id: "lead-1", vendedor_id: "joao", grupo: "proposta", tipo: "adiado", retornar_dia: "2026-12-10", nota: "pediu dia 10", por_ligacao: false },
    }]);
    expect(ouvinte).toHaveBeenCalledTimes(1);
  });

  it("erro do servidor vira exceção com a mensagem dele", async () => {
    responder(/acoes$/, "POST", { status: 400, corpo: { error: "Escolha uma data a partir de amanhã." } });
    await expect(registrarAdiamento({ item: ITEM, retornarDia: "2026-12-01" })).rejects.toThrow("Escolha uma data a partir de amanhã.");
  });
});

describe("registrarNaoAtendeu", () => {
  it("manda só o tipo: a data de volta é o servidor quem calcula", async () => {
    responder(/acoes$/, "POST", { status: 201 });
    await registrarNaoAtendeu({ item: ITEM });
    expect(chamadas[0].corpo).toEqual({ lead_id: "lead-1", vendedor_id: "joao", grupo: "proposta", tipo: "nao_atendeu" });
  });
});

describe("encerrarItem", () => {
  it("move cada card aberto para Perdido com o motivo e só depois registra a ação", async () => {
    responder(/\/cards\?/, "GET", { status: 200, corpo: { cards: [
      { deal_id: "d1", pipeline_id: "p1", perdido_stage_id: "s-p1" },
      { deal_id: "d2", pipeline_id: "p2", perdido_stage_id: "s-p2" },
    ] } });
    responder(/\/api\/deals\/d[12]$/, "PATCH", { status: 200 });
    responder(/acoes$/, "POST", { status: 201 });

    await encerrarItem({ item: ITEM, motivo: "comprou_outro", concorrente: "Café X", nota: "fechou com outro", porLigacao: true });

    expect(chamadas.map((c) => `${c.metodo} ${c.url}`)).toEqual([
      "GET /api/me/fila-do-dia/cards?lead_id=lead-1&vendedor=joao",
      "PATCH /api/deals/d1",
      "PATCH /api/deals/d2",
      "POST /api/me/fila-do-dia/acoes",
    ]);
    expect(chamadas[1].corpo).toEqual({
      stage_id: "s-p1", lost_reason_code: "comprou_outro", lost_competitor: "Café X", lost_reason: "fechou com outro",
    });
    expect(chamadas[3].corpo).toEqual({
      lead_id: "lead-1", vendedor_id: "joao", grupo: "proposta", tipo: "encerrado", motivo_codigo: "comprou_outro",
      concorrente: "Café X", nota: "fechou com outro", por_ligacao: true,
    });
  });

  it("lead sem card aberto: só registra a ação", async () => {
    responder(/\/cards\?/, "GET", { status: 200, corpo: { cards: [] } });
    responder(/acoes$/, "POST", { status: 201 });
    await encerrarItem({ item: ITEM, motivo: "sem_resposta" });
    expect(chamadas.map((c) => c.metodo)).toEqual(["GET", "POST"]);
  });

  it("card que não mudou de etapa: para, não registra, e diz para mover no quadro", async () => {
    responder(/\/cards\?/, "GET", { status: 200, corpo: { cards: [{ deal_id: "d1", pipeline_id: "p1", perdido_stage_id: "s1" }] } });
    responder(/\/api\/deals\/d1$/, "PATCH", { status: 403, corpo: { error: "Sem permissão" } });
    await expect(encerrarItem({ item: ITEM, motivo: "frete" })).rejects.toThrow(/quadro/);
    expect(chamadas.some((c) => c.metodo === "POST")).toBe(false);
  });

  it("funil sem etapa de Perdido: para antes de mexer em qualquer card", async () => {
    responder(/\/cards\?/, "GET", { status: 200, corpo: { cards: [
      { deal_id: "d1", pipeline_id: "p1", perdido_stage_id: "s1" },
      { deal_id: "d2", pipeline_id: "p2", perdido_stage_id: null },
    ] } });
    await expect(encerrarItem({ item: ITEM, motivo: "frete" })).rejects.toThrow(/quadro/);
    expect(chamadas.map((c) => c.metodo)).toEqual(["GET"]);
  });
});
