/**
 * "Marcar como perdido" no painel do lead em /conversas (H69, pedido do João, 08/12/2026).
 *
 * Nada de regra nova de perda: a etapa de perda é a mesma do quadro (`isLostStage`), o motivo
 * sai da mesma janela (`LostReasonModal`) e a gravação é o mesmo `PATCH /api/deals/:id` do
 * arrastar, que exige o motivo e grava `closed_at`. Aqui só se escolhe o card e se desfaz.
 */
import { isLostStage } from "@/lib/lost-reason";
import { isDealClosed, type LeadDeal, type StageOption, type StagesByPipeline } from "@/lib/deal-rows";

/** Cards que podem ir para Perdido: abertos e com funil. O mais recente primeiro. */
export function cardsParaPerder(deals: LeadDeal[]): LeadDeal[] {
  return deals
    .filter((d) => !!d.pipeline_id && !isDealClosed(d) && !isLostStage(d.pipeline_stages))
    .sort((a, b) => (a.updated_at < b.updated_at ? 1 : a.updated_at > b.updated_at ? -1 : 0));
}

/** Etapa de perda do funil ("fechado_perdido" ou "perdido"); null se não houver ou não carregou. */
export function etapaDePerda(stages: StagesByPipeline, pipelineId: string | null): StageOption | null {
  if (!pipelineId) return null;
  return (stages[pipelineId] ?? []).find((s) => isLostStage(s)) ?? null;
}

/** Desfazer: volta à etapa anterior e limpa o que a perda gravou. */
export function patchDesfazerPerda(etapaAnteriorId: string): Record<string, unknown> {
  return { stage_id: etapaAnteriorId, closed_at: null, lost_reason: null, lost_reason_code: null, lost_competitor: null };
}
