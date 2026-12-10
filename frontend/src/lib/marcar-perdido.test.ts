/**
 * H69 (08/12/2026): botão "Marcar como perdido" no painel do lead em /conversas.
 * Regras puras: quais cards entram, qual é a etapa de perda de cada funil e como desfazer.
 */
import { describe, expect, it } from "vitest";
import { cardsParaPerder, etapaDePerda, patchDesfazerPerda } from "./marcar-perdido";
import type { LeadDeal, StagesByPipeline } from "./deal-rows";

const deal = (id: string, pipeline: string, stageKey: string, extra: Partial<LeadDeal> = {}): LeadDeal => ({
  id, title: `card ${id}`, value: 0, category: null, stage_id: `st-${stageKey}-${pipeline}`, pipeline_id: pipeline,
  updated_at: "2026-12-07T12:00:00Z", lost_reason: null,
  pipeline_stages: { id: `st-${stageKey}-${pipeline}`, label: stageKey, dot_color: "#dedbd6", key: stageKey, is_protected: false },
  pipelines: { id: pipeline, name: `Funil ${pipeline}` },
  ...extra,
} as LeadDeal);

const etapas = (pipeline: string, keys: string[]) =>
  keys.map((key, i) => ({ id: `st-${key}-${pipeline}`, label: key, dot_color: "#dedbd6", order_index: i, is_protected: key.startsWith("fechado"), key }));

describe("cardsParaPerder", () => {
  it("só cards abertos; o mais recente primeiro", () => {
    const deals = [
      deal("a", "p1", "novo", { updated_at: "2026-12-01T00:00:00Z" }),
      deal("b", "p2", "fechado_ganho", { pipeline_stages: { id: "x", label: "Ganho", dot_color: "#dedbd6", key: "fechado_ganho", is_protected: true } }),
      deal("c", "p3", "em_conversa", { updated_at: "2026-12-05T00:00:00Z" }),
      deal("d", "p1", "perdido", { pipeline_stages: { id: "y", label: "Perdido", dot_color: "#dedbd6", key: "perdido", is_protected: false } }),
    ];
    expect(cardsParaPerder(deals).map((d) => d.id)).toEqual(["c", "a"]);
  });
  it("card sem funil fica de fora (não há etapa de perda para ele)", () => {
    expect(cardsParaPerder([deal("a", "", "novo", { pipeline_id: null })])).toEqual([]);
  });
});

describe("etapaDePerda", () => {
  const stages: StagesByPipeline = {
    joao: etapas("joao", ["novo", "em_conversa", "fechado_ganho", "fechado_perdido"]),
    valeria: etapas("valeria", ["novo", "perdido"]),
    sem: etapas("sem", ["novo", "fechado_ganho"]),
  };
  it("acha 'fechado_perdido' ou 'perdido' (as duas keys de perda)", () => {
    expect(etapaDePerda(stages, "joao")?.id).toBe("st-fechado_perdido-joao");
    expect(etapaDePerda(stages, "valeria")?.id).toBe("st-perdido-valeria");
  });
  it("funil sem etapa de perda ou sem etapas carregadas: null", () => {
    expect(etapaDePerda(stages, "sem")).toBeNull();
    expect(etapaDePerda(stages, "outro")).toBeNull();
    expect(etapaDePerda(stages, null)).toBeNull();
  });
});

describe("patchDesfazerPerda", () => {
  it("volta à etapa anterior e limpa fechamento e motivo", () => {
    expect(patchDesfazerPerda("st-novo")).toEqual({
      stage_id: "st-novo", closed_at: null, lost_reason: null, lost_reason_code: null, lost_competitor: null,
    });
  });
});
