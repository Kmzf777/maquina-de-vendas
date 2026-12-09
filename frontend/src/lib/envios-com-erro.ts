import type { SupabaseClient } from "@supabase/supabase-js";
import { primeiroNome } from "@/lib/repasse-popup";
import { tipoDaMensagem, type EnvioComErro, type Papel } from "@/lib/erro-envio";

/**
 * Envios do vendedor que a Meta não entregou, para o pop-up de envio com erro (H83). Só leitura.
 *
 * - Vendedor: só os do número dele (`channels.owner_user_id`). Admin: de todos os números.
 * - Só envio feito à mão no CRM (`sent_by = 'seller'`, inclui modelo mandado à mão).
 * - Some sozinho quando o vendedor mandou depois, na mesma conversa, algo que a Meta aceitou.
 */
/** Rafael, 09/12/2026 ("17 B"): olhar 30 dias para trás (pega os 5 sem reenvio de 23/11 a 01/12). */
export const JANELA_DIAS = 30;
/** Teto de segurança: 6 falhas em 30 dias até 08/12; 200 no mês já é outro problema. */
const MAX_FALHAS = 200;
const STATUS_FALHA = ["failed", "undelivered"];
const STATUS_ACEITO = ["accepted", "sent", "delivered", "read"];

export interface EnviosComErro {
  user_id: string;
  papel: Papel;
  envios: EnvioComErro[];
}

async function linhas<T>(consulta: PromiseLike<{ data: unknown; error: { message: string } | null }>): Promise<T[]> {
  const { data, error } = await consulta;
  if (error) throw new Error(error.message);
  return (data as T[] | null) ?? [];
}

interface Falha {
  id: string;
  conversation_id: string | null;
  lead_id: string;
  created_at: string;
  message_type: string | null;
  delivery_status: "failed" | "undelivered";
  metadata: Record<string, unknown> | null;
}

export async function buscarEnviosComErro(
  sb: SupabaseClient,
  { userId, admin, agora }: { userId: string; admin: boolean; agora: Date },
): Promise<EnviosComErro> {
  const papel: Papel = admin ? "admin" : "vendedor";
  const vazio: EnviosComErro = { user_id: userId, papel, envios: [] };

  const canais = await linhas<{ id: string; owner_user_id: string | null }>(
    sb.from("channels").select("id, owner_user_id"),
  );
  const meus = new Set(canais.filter((c) => admin || c.owner_user_id === userId).map((c) => c.id));
  if (meus.size === 0) return vazio;

  const desde = new Date(agora.getTime() - JANELA_DIAS * 86_400_000).toISOString();
  const falhas = await linhas<Falha>(
    sb.from("messages")
      .select("id, conversation_id, lead_id, created_at, message_type, delivery_status, metadata")
      .eq("role", "assistant")
      .eq("sent_by", "seller")
      .in("delivery_status", STATUS_FALHA)
      .gte("created_at", desde)
      .order("created_at", { ascending: false })
      .limit(MAX_FALHAS),
  );
  const comConversa = falhas.filter((f) => f.conversation_id);
  if (comConversa.length === 0) return vazio;

  const conversaIds = [...new Set(comConversa.map((f) => f.conversation_id as string))];
  const conversas = await linhas<{ id: string; channel_id: string | null }>(
    sb.from("conversations").select("id, channel_id").in("id", conversaIds),
  );
  const daMinhaConta = new Set(conversas.filter((c) => c.channel_id && meus.has(c.channel_id)).map((c) => c.id));
  const minhas = comConversa.filter((f) => daMinhaConta.has(f.conversation_id as string));
  if (minhas.length === 0) return vazio;

  const idsMinhas = [...new Set(minhas.map((f) => f.conversation_id as string))];
  const maisAntiga = minhas.reduce((m, f) => (f.created_at < m ? f.created_at : m), minhas[0].created_at);
  const [aceitas, leads] = await Promise.all([
    linhas<{ conversation_id: string; created_at: string }>(
      sb.from("messages")
        .select("conversation_id, created_at")
        .in("conversation_id", idsMinhas)
        .eq("role", "assistant")
        .eq("sent_by", "seller")
        .in("delivery_status", STATUS_ACEITO)
        .gt("created_at", maisAntiga)
        .order("created_at", { ascending: false })
        .limit(1000),
    ),
    linhas<{ id: string; name: string | null }>(
      sb.from("leads").select("id, name").in("id", [...new Set(minhas.map((f) => f.lead_id))]),
    ),
  ]);

  const ultimaAceita = new Map<string, string>();
  for (const a of aceitas) {
    const atual = ultimaAceita.get(a.conversation_id);
    if (!atual || a.created_at > atual) ultimaAceita.set(a.conversation_id, a.created_at);
  }
  const nomes = new Map(leads.map((l) => [l.id, l.name]));

  const envios: EnvioComErro[] = minhas
    .filter((f) => {
      const depois = ultimaAceita.get(f.conversation_id as string);
      return !depois || depois <= f.created_at;
    })
    .map((f) => {
      const erro = (f.metadata?.delivery_error ?? null) as { code?: number | string | null; title?: string | null } | null;
      const codigo = erro?.code != null && !Number.isNaN(Number(erro.code)) ? Number(erro.code) : null;
      return {
        id: f.id,
        conversation_id: f.conversation_id as string,
        lead_id: f.lead_id,
        primeiro_nome: primeiroNome(nomes.get(f.lead_id)),
        tipo: tipoDaMensagem(f.message_type, f.metadata),
        codigo,
        titulo: erro?.title ?? null,
        status: f.delivery_status,
        origem: "meta" as const,
        created_at: f.created_at,
      };
    });

  return { user_id: userId, papel, envios };
}
