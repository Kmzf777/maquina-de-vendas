import { afterEach, describe, expect, it, vi } from "vitest";
import type { NextRequest } from "next/server";

// Motivo de perda OBRIGATÓRIO na rota (F8, decisão 47). A validação de 04/12/2026 achou que só
// a função pura (`lib/lost-reason.ts`) tinha teste: a ligação na rota podia sumir sem nenhum
// teste acusar. Aqui o PATCH roda de verdade contra um Supabase falso.

const PERDIDO = "stage-perdido";
const GANHO = "stage-ganho";
const NOVO = "stage-novo";
const ETAPAS: Record<string, { key: string; pipeline_id: string }> = {
  [PERDIDO]: { key: "fechado_perdido", pipeline_id: "p-1" },
  [GANHO]: { key: "fechado_ganho", pipeline_id: "p-1" },
  [NOVO]: { key: "novo", pipeline_id: "p-1" },
};

let etapaAtual = NOVO;
const updates: Record<string, unknown>[] = [];

function tabela(nome: string) {
  const filtros: Record<string, unknown> = {};
  let escrevendo = false;
  const q: Record<string, unknown> = {};
  q.select = () => q;
  q.eq = (col: string, val: unknown) => {
    filtros[col] = val;
    return q;
  };
  q.update = (row: Record<string, unknown>) => {
    escrevendo = true;
    updates.push(row);
    return q;
  };
  q.maybeSingle = async () => ({ data: nome === "pipeline_stages" ? ETAPAS[String(filtros.id)] ?? null : null, error: null });
  q.single = async () =>
    escrevendo
      ? { data: { id: "deal-1", lead_id: null }, error: null }
      : { data: { stage_id: etapaAtual, lead_id: null, pipeline_id: "p-1" }, error: null };
  return q;
}

vi.mock("@/lib/supabase/api", () => ({
  getServiceSupabase: async () => ({ from: (nome: string) => tabela(nome) }),
}));
vi.mock("@/lib/supabase/pipeline-access", () => ({
  assertCanWriteDealsInPipeline: async () => ({ ok: true }),
  getAllowedPipelineIds: async () => null,
}));

import { PATCH } from "./route";

const patch = (body: Record<string, unknown>) =>
  PATCH(new Request("http://x/api/deals/deal-1", { method: "PATCH", body: JSON.stringify(body) }) as unknown as NextRequest, {
    params: Promise.resolve({ id: "deal-1" }),
  });

afterEach(() => {
  updates.length = 0;
  etapaAtual = NOVO;
});

describe("PATCH /api/deals/[id] — motivo de perda obrigatório", () => {
  it("recusa levar o card a Perdido sem motivo: 400 e nada gravado", async () => {
    const r = await patch({ stage_id: PERDIDO });
    expect(r.status).toBe(400);
    expect((await r.json()).error).toBe("Escolha o motivo da perda.");
    expect(updates).toHaveLength(0);
  });

  it("recusa também quando o motivo vem nulo", async () => {
    const r = await patch({ stage_id: PERDIDO, lost_reason_code: null });
    expect(r.status).toBe(400);
    expect(updates).toHaveLength(0);
  });

  it("aceita com motivo da lista e fecha o card", async () => {
    const r = await patch({ stage_id: PERDIDO, lost_reason_code: "sem_resposta" });
    expect(r.status).toBe(200);
    expect(updates).toHaveLength(1);
    expect(updates[0].lost_reason_code).toBe("sem_resposta");
    expect(updates[0].closed_at).toBeTruthy();
  });

  it("motivo fora da lista é recusado", async () => {
    const r = await patch({ stage_id: PERDIDO, lost_reason_code: "inventado" });
    expect(r.status).toBe(400);
    expect(updates).toHaveLength(0);
  });

  it("não cobra motivo para etapa que não é de perda", async () => {
    const r = await patch({ stage_id: GANHO });
    expect(r.status).toBe(200);
    expect(updates).toHaveLength(1);
  });

  it("não cobra de novo ao editar um card que já está em Perdido", async () => {
    etapaAtual = PERDIDO;
    const r = await patch({ stage_id: PERDIDO, title: "Novo título" });
    expect(r.status).toBe(200);
    expect(updates).toHaveLength(1);
  });
});

// H95 (Rafael, 09/12/2026, "25 A"): arrastar no Kanban para fora de Ganho/Perdido deixava o
// `closed_at` antigo, e o sistema seguia lendo o card como fechado (29 cards em 08/12/2026).
describe("PATCH /api/deals/[id] — reabrir pelo quadro limpa o fechamento", () => {
  it("de Perdido para uma etapa aberta: closed_at e lost_reason vão a null", async () => {
    etapaAtual = PERDIDO;
    const r = await patch({ stage_id: NOVO });
    expect(r.status).toBe(200);
    expect(updates[0]).toHaveProperty("closed_at", null);
    expect(updates[0]).toHaveProperty("lost_reason", null);
  });

  it("de Ganho para uma etapa aberta também limpa", async () => {
    etapaAtual = GANHO;
    await patch({ stage_id: NOVO });
    expect(updates[0]).toHaveProperty("closed_at", null);
  });

  it("editar o card sem trocar de etapa não mexe no fechamento", async () => {
    etapaAtual = NOVO;
    await patch({ stage_id: NOVO, title: "x" });
    expect(updates[0]).not.toHaveProperty("closed_at");
    expect(updates[0]).not.toHaveProperty("lost_reason");
  });

  it("ir para Ganho continua gravando closed_at", async () => {
    await patch({ stage_id: GANHO });
    expect(updates[0].closed_at).toBeTruthy();
  });
});

