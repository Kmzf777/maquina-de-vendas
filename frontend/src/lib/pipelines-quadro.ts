/**
 * F8 (decisão 48, 30/11/2026): funil arquivado sai do quadro do dia a dia.
 *
 * `pipelines.archived_at` preenchido = funil de arquivo (ex.: "Importação Leads Frios" e
 * "Reativação Bling", 1.971 cards que nunca andaram). Nada é apagado: o funil continua
 * existindo para disparos, automações e consulta; só deixa de aparecer no seletor do Kanban,
 * a não ser que a pessoa peça para ver os arquivados.
 */
import type { Pipeline } from "./types";

export function isPipelineArquivado(p: Pick<Pipeline, "archived_at">): boolean {
  return Boolean(p.archived_at);
}

/**
 * Funis que o seletor do Kanban oferece. O funil selecionado nunca some da lista
 * (se alguém arquivar o funil que está aberto na tela, o seletor não fica em branco).
 */
export function pipelinesDoQuadro<T extends Pick<Pipeline, "id" | "archived_at">>(
  pipelines: T[],
  mostrarArquivados: boolean,
  selecionadoId: string | null = null,
): T[] {
  if (mostrarArquivados) return pipelines;
  return pipelines.filter((p) => !isPipelineArquivado(p) || p.id === selecionadoId);
}

export function contarArquivados(pipelines: Pick<Pipeline, "archived_at">[]): number {
  return pipelines.filter(isPipelineArquivado).length;
}
