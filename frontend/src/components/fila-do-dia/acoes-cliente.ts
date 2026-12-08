/**
 * Navegador da fatia 2 (H2): o que cada botão da fila do dia chama, e em que ordem.
 * Falha vira exceção com a mensagem que a tela mostra. Sucesso avisa a fila para reler.
 */
import type { ItemFila } from "@/lib/fila-do-dia";
import type { LostReasonCode } from "@/lib/lost-reason";

/** Evento de janela que a fila escuta para reler depois de uma ação. */
export const EVENTO_FILA_MUDOU = "fila-do-dia:mudou";

const ROTA_ACOES = "/api/me/fila-do-dia/acoes";

function avisarQueFilaMudou(): void {
  if (typeof window !== "undefined") window.dispatchEvent(new Event(EVENTO_FILA_MUDOU));
}

async function erroDe(res: Response, padrao: string): Promise<string> {
  try {
    const corpo = (await res.json()) as { error?: unknown };
    return typeof corpo.error === "string" && corpo.error ? corpo.error : padrao;
  } catch {
    return padrao;
  }
}

async function enviarAcao(corpo: Record<string, unknown>): Promise<void> {
  const res = await fetch(ROTA_ACOES, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(corpo),
  });
  if (!res.ok) throw new Error(await erroDe(res, "Não consegui gravar agora. Tente de novo."));
}

const doItem = (item: ItemFila) => ({ lead_id: item.lead_id, vendedor_id: item.vendedor_id, grupo: item.grupo });

/** "Adiar" (ou "Liguei → falei e marcamos retorno"): some até o dia escolhido. */
export async function registrarAdiamento(
  { item, retornarDia, nota = "", porLigacao = false }: { item: ItemFila; retornarDia: string; nota?: string; porLigacao?: boolean },
): Promise<void> {
  await enviarAcao({ ...doItem(item), tipo: "adiado", retornar_dia: retornarDia, nota, por_ligacao: porLigacao });
  avisarQueFilaMudou();
}

/** "Liguei → não atendeu": a volta (2 dias de trabalho) é o servidor quem calcula. */
export async function registrarNaoAtendeu({ item }: { item: ItemFila }): Promise<void> {
  await enviarAcao({ ...doItem(item), tipo: "nao_atendeu" });
  avisarQueFilaMudou();
}

interface CardAberto {
  deal_id: string;
  pipeline_id: string;
  perdido_stage_id: string | null;
}

const MOVER_NO_QUADRO = "Mova o card no quadro e tente de novo.";

/**
 * "Encerrar": leva cada card aberto do lead (nos funis do vendedor) a Perdido com o motivo,
 * pela rota de cards de sempre, e só então registra a ação. Se um card não mudar, para sem
 * registrar: o item fica na fila e a tela manda mover no quadro.
 */
export async function encerrarItem(
  { item, motivo, concorrente = "", nota = "", porLigacao = false }:
  { item: ItemFila; motivo: LostReasonCode; concorrente?: string; nota?: string; porLigacao?: boolean },
): Promise<void> {
  const query = `lead_id=${encodeURIComponent(item.lead_id)}&vendedor=${encodeURIComponent(item.vendedor_id)}`;
  const resCards = await fetch(`/api/me/fila-do-dia/cards?${query}`, { cache: "no-store" });
  if (!resCards.ok) throw new Error(await erroDe(resCards, "Não consegui ler os cards deste lead."));
  const { cards } = (await resCards.json()) as { cards: CardAberto[] };

  if (cards.some((c) => !c.perdido_stage_id)) {
    throw new Error(`Um card deste lead está num funil sem etapa de Perdido. ${MOVER_NO_QUADRO}`);
  }

  for (const card of cards) {
    const res = await fetch(`/api/deals/${card.deal_id}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        stage_id: card.perdido_stage_id,
        lost_reason_code: motivo,
        lost_competitor: concorrente.trim() || null,
        lost_reason: nota.trim() || null,
      }),
    });
    if (!res.ok) {
      const motivoErro = await erroDe(res, "erro ao mover");
      throw new Error(`O card não foi para Perdido (${motivoErro}). ${MOVER_NO_QUADRO}`);
    }
  }

  await enviarAcao({
    ...doItem(item), tipo: "encerrado", motivo_codigo: motivo, concorrente, nota, por_ligacao: porLigacao,
  });
  avisarQueFilaMudou();
}
