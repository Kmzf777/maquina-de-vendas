/**
 * Leitura, no servidor, dos repasses que ainda esperam um humano (pop-up de repasse, E24/E27).
 *
 * Por que no servidor: o repasse acontece na conversa do número da Valéria, que o login do
 * vendedor não lê (RLS `messages_select_scope`), e `lead_events` não tem política de leitura
 * nem está na publicação do realtime. A rota confere o login e devolve só o que cabe a ele.
 *
 * Só leitura. Do lead sai apenas o primeiro nome.
 */
import type { SupabaseClient } from "@supabase/supabase-js";
import { primeiroNome, resumoDaNota, type Janela, type RepassePendente } from "@/lib/repasse-popup";

/**
 * Repasse mais velho que isto não entra (nem na lista). 96 h cobre o fim de semana com
 * folga: de sexta 16h a segunda 10h são 66 h, e 48 h esconderia o lead de sexta à noite.
 */
export const JANELA_HORAS = 96;
/** Mensagem do vendedor que conta como resposta: não falhou na Meta (o nulo das antigas passa). */
export const FILTRO_ENTREGUE = "delivery_status.is.null,delivery_status.not.in.(failed,undelivered)";
const LIMITE_EVENTOS = 300;
const NOTA_TRANSBORDO = "[button_flow] ➡️ [TRANSBORDO%";

export interface JanelaDoVendedor extends Janela {
  user_id: string;
}

export interface RepassesPendentes {
  user_id: string;
  papel: "admin" | "vendedor";
  /** O usuário é um vendedor que atende no CRM: é para ele que som e notificação existem. */
  recebe_repasse: boolean;
  janelas: JanelaDoVendedor[];
  repasses: RepassePendente[];
}

interface EventoRow {
  id: string;
  lead_id: string;
  occurred_at: string;
  metadata: Record<string, unknown> | null;
}

const texto = (v: unknown): string | null => (typeof v === "string" && v ? v : null);
const logico = (v: unknown): boolean | null => (typeof v === "boolean" ? v : null);

function diasEntre(inicio: string, fim: string): string[] {
  const dias: string[] = [];
  const ultimo = new Date(`${fim}T12:00:00Z`).getTime();
  for (let t = new Date(`${inicio}T12:00:00Z`).getTime(); t <= ultimo && dias.length < 400; t += 86_400_000) {
    dias.push(new Date(t).toISOString().slice(0, 10));
  }
  return dias;
}

async function linhas<T>(consulta: PromiseLike<{ data: unknown; error: { message: string } | null }>): Promise<T[]> {
  const { data, error } = await consulta;
  if (error) throw new Error(error.message);
  return (data ?? []) as T[];
}

const PAGINA = 1000;
const MAX_PAGINAS = 20;

/**
 * O PostgREST devolve no máximo 1.000 linhas por pedido, qualquer que seja o `limit`. Lê em
 * páginas, em ordem estável, até a página vir incompleta: resposta do vendedor que ficasse
 * depois da linha 1.000 deixaria um lead já atendido na lista de espera.
 */
async function emPaginas<T>(
  pagina: (de: number, ate: number) => PromiseLike<{ data: unknown; error: { message: string } | null }>,
): Promise<T[]> {
  const todas: T[] = [];
  for (let n = 0; n < MAX_PAGINAS; n++) {
    const lote = await linhas<T>(pagina(n * PAGINA, (n + 1) * PAGINA - 1));
    todas.push(...lote);
    if (lote.length < PAGINA) break;
  }
  return todas;
}

export async function buscarRepassesPendentes(
  sb: SupabaseClient,
  { userId, admin, agora }: { userId: string; admin: boolean; agora: Date },
): Promise<RepassesPendentes> {
  const desde = new Date(agora.getTime() - JANELA_HORAS * 3_600_000).toISOString();

  let consultaEventos = sb
    .from("lead_events")
    .select("id, lead_id, occurred_at, metadata")
    .eq("event_type", "repasse")
    .gte("occurred_at", desde)
    .order("occurred_at", { ascending: true })
    .limit(LIMITE_EVENTOS);
  if (!admin) consultaEventos = consultaEventos.eq("metadata->>vendedor_id", userId);

  const [eventos, vendedores, configs, overrides] = await Promise.all([
    linhas<EventoRow>(consultaEventos),
    linhas<{ id: string; atende_no_crm: boolean | null; ativo: boolean | null }>(
      sb.from("vendedores").select("id, atende_no_crm, ativo"),
    ),
    linhas<{ user_id: string; window_start_minute: number; window_end_minute: number; active_weekdays: number[] }>(
      sb.from("sla_seller_config")
        .select("user_id, window_start_minute, window_end_minute, active_weekdays")
        .eq("active", true),
    ),
    linhas<{ user_id: string | null; start_date: string; end_date: string }>(
      sb.from("sla_overrides").select("user_id, start_date, end_date"),
    ),
  ]);

  const foraDoCrm = new Set(vendedores.filter((v) => v.atende_no_crm === false).map((v) => v.id));
  const eu = vendedores.find((v) => v.id === userId);
  const recebeRepasse = !!eu && eu.atende_no_crm !== false && eu.ativo !== false;

  const janelas: JanelaDoVendedor[] = configs.map((c) => ({
    user_id: c.user_id,
    startMin: c.window_start_minute,
    endMin: c.window_end_minute,
    weekdays: c.active_weekdays ?? [],
    excludedDates: overrides
      .filter((o) => o.user_id === null || o.user_id === c.user_id)
      .flatMap((o) => diasEntre(o.start_date, o.end_date)),
  }));

  // Do usuário (ou, para admin, de quem atende no CRM); um por lead, o mais recente.
  const porLead = new Map<string, EventoRow>();
  for (const e of eventos) {
    const vendedorId = texto(e.metadata?.vendedor_id);
    if (admin ? vendedorId !== null && foraDoCrm.has(vendedorId) : vendedorId !== userId) continue;
    const atual = porLead.get(e.lead_id);
    if (!atual || atual.occurred_at < e.occurred_at) porLead.set(e.lead_id, e);
  }
  const base: RepassesPendentes = {
    user_id: userId, papel: admin ? "admin" : "vendedor", recebe_repasse: recebeRepasse, janelas, repasses: [],
  };
  if (porLead.size === 0) return base;

  const leadIds = [...porLead.keys()];
  const conversaIds = [...porLead.values()]
    .map((e) => texto(e.metadata?.conversation_id))
    .filter((c): c is string => c !== null);
  const maisAntigo = [...porLead.values()].reduce((m, e) => (e.occurred_at < m ? e.occurred_at : m), agora.toISOString());

  const [respostas, leads, notas] = await Promise.all([
    // Resposta humana = mensagem enviada pelo vendedor no CRM (`sent_by = 'seller'`).
    // Disparo automático (`followup`) não conta: o lead continua esperando gente.
    // Mensagem que a Meta não entregou (failed/undelivered) também não conta (H93, 09/12/2026):
    // o cliente ficou sem resposta. O nulo (mensagens antigas, sem status) continua contando.
    emPaginas<{ lead_id: string; created_at: string }>((de, ate) =>
      sb.from("messages")
        .select("lead_id, created_at")
        .in("lead_id", leadIds)
        .eq("sent_by", "seller")
        .or(FILTRO_ENTREGUE)
        .gte("created_at", maisAntigo)
        .order("created_at", { ascending: false })
        .order("id", { ascending: false })
        .range(de, ate),
    ),
    linhas<{ id: string; name: string | null; segmento: string | null }>(
      sb.from("leads").select("id, name, segmento").in("id", leadIds),
    ),
    conversaIds.length
      ? linhas<{ conversation_id: string; content: string; created_at: string }>(
          sb.from("messages")
            .select("conversation_id, content, created_at")
            .in("conversation_id", conversaIds)
            .eq("role", "system")
            .like("content", NOTA_TRANSBORDO)
            .gte("created_at", maisAntigo)
            .order("created_at", { ascending: true })
            .limit(1000),
        )
      : Promise.resolve([]),
  ]);

  const leadPorId = new Map(leads.map((l) => [l.id, l]));
  const repasses: RepassePendente[] = [];
  for (const e of porLead.values()) {
    const quando = new Date(e.occurred_at).getTime();
    const respondido = respostas.some((m) => m.lead_id === e.lead_id && new Date(m.created_at).getTime() > quando);
    if (respondido) continue;
    const meta = e.metadata ?? {};
    const conversaId = texto(meta.conversation_id);
    // A nota é gravada logo depois do marcador do repasse: a primeira a partir dele
    // (folga de 5 s para relógios) é a deste repasse.
    const nota = notas.find(
      (n) => n.conversation_id === conversaId && new Date(n.created_at).getTime() >= quando - 5000,
    );
    const lead = leadPorId.get(e.lead_id);
    const vendedorId = texto(meta.vendedor_id);
    repasses.push({
      id: e.id,
      lead_id: e.lead_id,
      primeiro_nome: primeiroNome(lead?.name),
      segmento: texto(meta.segmento) ?? lead?.segmento ?? null,
      motivo_codigo: texto(meta.motivo_codigo),
      motivo: texto(meta.motivo),
      qualificado_regra: logico(meta.qualificado_regra),
      pediu_humano: logico(meta.pediu_humano),
      resumo: resumoDaNota(nota?.content),
      occurred_at: e.occurred_at,
      vendedor_id: vendedorId,
      vendedor: texto(meta.vendedor),
      meu: vendedorId === userId,
    });
  }
  repasses.sort((a, b) => a.occurred_at.localeCompare(b.occurred_at));
  return { ...base, repasses };
}
