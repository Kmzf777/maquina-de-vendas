/**
 * Pop-up "estes clientes pararam de comprar e foram para Em atenção" (S16b; H79, respostas 12 e
 * 13 A). Leitura e gravação no servidor; só o service role toca nas tabelas.
 *
 * Os avisos nascem no backend (`app/em_atencao`): pela régua automática (S3b) e pela varredura do
 * alerta de ciclo. Cada pessoa (João e admins) vê os que ainda não marcou "Vi". Aviso de cliente
 * SEM card continua na tela até alguém escolher onde o card fica (resposta 12).
 */
import type { SupabaseClient } from "@supabase/supabase-js";
import { SemPermissaoAlertaCiclo, podeUsarAlertaCiclo } from "@/lib/alerta-ciclo-leitura";

/** Os dois funis de Reposição, por UUID (o nome é editável pela tela; o id, não). */
export const FUNIL_REPOSICAO = {
  atacado: "79e35e6b-01d1-482a-bdf0-64c733ff1ca4",
  private_label: "9c027143-72f6-42d6-861f-a494ba5bbb4f",
} as const;
export type FunilReposicao = keyof typeof FUNIL_REPOSICAO;

/** Só os avisos dos últimos 90 dias aparecem: o pop-up não vira arquivo morto. */
const JANELA_DIAS = 90;

export interface AvisoBanco {
  id: string;
  lead_id: string;
  deal_id: string | null;
  origem: "regua" | "alerta";
  precisa_card: boolean;
  episodio: string;
  contexto: { valor_12m?: number; dias_sem_pedido?: number; ciclo_dias?: number } | null;
  criado_em: string;
  card_criado_em: string | null;
  card_criado_por: string | null;
}

export interface ItemAviso {
  id: string;
  lead_id: string;
  deal_id: string | null;
  origem: "regua" | "alerta";
  precisa_card: boolean;
  nome: string | null;
  empresa: string | null;
  valor_12m: number;
  dias_sem_pedido: number | null;
  criado_em: string;
}

export class AvisoInvalido extends Error {
  constructor(motivo: string) {
    super(motivo);
    this.name = "AvisoInvalido";
  }
}

const faltaCard = (a: Pick<AvisoBanco, "precisa_card" | "deal_id">) => a.precisa_card && !a.deal_id;

/** O que a pessoa ainda tem de ver: não marcou "Vi", ou o card ainda não foi escolhido. PURA. */
export function pendentesPara(
  avisos: AvisoBanco[], vistos: Array<{ aviso_id: string; user_id: string }>, userId: string,
): AvisoBanco[] {
  const meus = new Set(vistos.filter((v) => v.user_id === userId).map((v) => v.aviso_id));
  return avisos
    .filter((a) => faltaCard(a) || !meus.has(a.id))
    .sort((a, b) => (Number(b.contexto?.valor_12m) || 0) - (Number(a.contexto?.valor_12m) || 0)
      || b.criado_em.localeCompare(a.criado_em));
}

async function linhas<T>(consulta: PromiseLike<{ data: unknown; error: { message: string } | null }>): Promise<T[]> {
  const { data, error } = await consulta;
  if (error) throw new Error(error.message);
  return (data ?? []) as T[];
}

async function exigirPermissao(sb: SupabaseClient, userId: string, admin: boolean) {
  if (!(await podeUsarAlertaCiclo(sb, { userId, admin }))) throw new SemPermissaoAlertaCiclo();
}

export async function buscarAvisosEmAtencao(
  sb: SupabaseClient, { userId, admin }: { userId: string; admin: boolean },
): Promise<{ itens: ItemAviso[] }> {
  await exigirPermissao(sb, userId, admin);
  const desde = new Date(Date.now() - JANELA_DIAS * 86_400_000).toISOString();
  const avisos = await linhas<AvisoBanco>(
    sb.from("avisos_em_atencao").select("*").gte("criado_em", desde).order("criado_em", { ascending: false }).limit(500),
  );
  if (!avisos.length) return { itens: [] };
  const vistos = await linhas<{ aviso_id: string; user_id: string }>(
    sb.from("avisos_em_atencao_vistos").select("aviso_id, user_id").eq("user_id", userId).in("aviso_id", avisos.map((a) => a.id)),
  );
  const pend = pendentesPara(avisos, vistos, userId);
  if (!pend.length) return { itens: [] };
  const leads = await linhas<{ id: string; name: string | null; nome_fantasia: string | null; company: string | null; razao_social: string | null }>(
    sb.from("leads").select("id, name, nome_fantasia, company, razao_social").in("id", [...new Set(pend.map((a) => a.lead_id))]),
  );
  const porId = new Map(leads.map((l) => [l.id, l]));
  return {
    itens: pend.map((a) => {
      const l = porId.get(a.lead_id);
      return {
        id: a.id, lead_id: a.lead_id, deal_id: a.deal_id, origem: a.origem, precisa_card: a.precisa_card,
        nome: l?.name?.trim() || null,
        empresa: l?.nome_fantasia?.trim() || l?.company?.trim() || l?.razao_social?.trim() || null,
        valor_12m: Number(a.contexto?.valor_12m) || 0,
        dias_sem_pedido: a.contexto?.dias_sem_pedido ?? null,
        criado_em: a.criado_em,
      };
    }),
  };
}

export async function marcarAvisosVistos(
  sb: SupabaseClient, { userId, admin, ids, agora }: { userId: string; admin: boolean; ids: unknown; agora: Date },
): Promise<void> {
  await exigirPermissao(sb, userId, admin);
  // O banco recusa id que não existe (chave estrangeira); aqui só se barra lixo e lista enorme.
  if (!Array.isArray(ids) || ids.length === 0 || ids.length > 500 || !ids.every((i) => typeof i === "string" && i.length > 0 && i.length <= 64)) {
    throw new AvisoInvalido("lista de avisos inválida");
  }
  const visto_em = agora.toISOString();
  const { error } = await sb.from("avisos_em_atencao_vistos").upsert(
    (ids as string[]).map((aviso_id) => ({ aviso_id, user_id: userId, visto_em })),
    { onConflict: "aviso_id,user_id", ignoreDuplicates: true },
  );
  if (error) throw new Error(error.message);
}

export async function criarCardDoAviso(
  sb: SupabaseClient,
  { userId, admin, avisoId, funil, agora }: { userId: string; admin: boolean; avisoId: string; funil: FunilReposicao; agora: Date },
): Promise<{ deal_id: string }> {
  await exigirPermissao(sb, userId, admin);
  if (!(funil in FUNIL_REPOSICAO)) throw new AvisoInvalido("funil inválido");
  const { data: aviso, error } = await sb.from("avisos_em_atencao")
    .select("id, lead_id, deal_id, precisa_card").eq("id", avisoId).maybeSingle();
  if (error) throw new Error(error.message);
  if (!aviso) throw new AvisoInvalido("aviso não encontrado");
  const a = aviso as Pick<AvisoBanco, "id" | "lead_id" | "deal_id" | "precisa_card">;
  if (a.deal_id) return { deal_id: a.deal_id };

  const pipelineId = FUNIL_REPOSICAO[funil];
  const etapas = await linhas<{ id: string; pipeline_id: string; key: string | null }>(
    sb.from("pipeline_stages").select("id, pipeline_id, key").eq("pipeline_id", pipelineId).eq("key", "em_atencao"),
  );
  const etapa = etapas[0];
  if (!etapa) throw new Error(`funil ${funil} sem a etapa em_atencao`);

  const { data: card, error: errCard } = await sb.from("deals")
    .insert({ lead_id: a.lead_id, pipeline_id: pipelineId, stage_id: etapa.id, stage: "em_atencao", title: "Reposição" })
    .select("id").single();
  if (errCard) throw new Error(errCard.message);
  const dealId = (card as { id: string }).id;

  const { error: errAviso } = await sb.from("avisos_em_atencao")
    .update({ deal_id: dealId, card_criado_em: agora.toISOString(), card_criado_por: userId })
    .eq("id", a.id).is("deal_id", null);
  if (errAviso) throw new Error(errAviso.message);
  return { deal_id: dealId };
}
