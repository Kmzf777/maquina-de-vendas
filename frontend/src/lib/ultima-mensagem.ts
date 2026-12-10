/**
 * Prévia da última mensagem de cada lead (S14, 07/12/2026).
 *
 * A tela de qualificação pedia "5 mensagens por lead" num pedido só (`.limit(leads × 5)`), com
 * todos os ids na URL. O PostgREST devolve 1.000 linhas no total: lead que conversa pouco ficava
 * sem prévia. Agora a função do banco `ultima_mensagem_por_lead` (migração
 * `20261207_s14_ultima_mensagem_por_lead.sql`) devolve UMA linha por lead; os ids vão no corpo
 * do pedido, em lotes menores que o teto.
 */
import type { SupabaseClient } from "@supabase/supabase-js";
import { emLotes, LeituraIncompletaError } from "@/lib/ler-em-paginas";

/** Leads por chamada: uma linha por lead, então a resposta nunca chega ao teto de 1.000. */
export const LOTE_DE_LEADS = 500;

interface UltimaMensagem {
  lead_id: string;
  content: string | null;
}

/** Mapa lead → texto da última mensagem (sem as de sistema). Lead sem mensagem fica de fora. */
export async function lerUltimasMensagens(
  supabase: SupabaseClient,
  leadIds: readonly string[],
): Promise<Record<string, string>> {
  const mapa: Record<string, string> = {};
  for (const lote of emLotes(leadIds, LOTE_DE_LEADS)) {
    const { data, error } = await supabase.rpc("ultima_mensagem_por_lead", { p_lead_ids: lote });
    if (error) throw new LeituraIncompletaError("última mensagem dos leads", error.message);
    if (!Array.isArray(data)) throw new LeituraIncompletaError("última mensagem dos leads", "sem dados");
    for (const linha of data as UltimaMensagem[]) {
      if (linha.content != null) mapa[linha.lead_id] = linha.content;
    }
  }
  return mapa;
}
