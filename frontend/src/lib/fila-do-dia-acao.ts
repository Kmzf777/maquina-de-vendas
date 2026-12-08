/**
 * Servidor da fatia 2 da fila do dia (decisões H2 e H13): "Adiar", "Liguei" e "Encerrar".
 *
 * O que entra em `fila_do_dia_acoes` e de quem. A data de volta é calculada aqui, pelo horário
 * do vendedor (J2), nunca pelo relógio do navegador. Mover card para Perdido NÃO é feito aqui:
 * o navegador usa a rota de cards de sempre (`PATCH /api/deals/[id]`), com as mesmas travas e
 * gatilhos do quadro; daqui sai só a lista de cards que "Encerrar" deve mover.
 */
import type { SupabaseClient } from "@supabase/supabase-js";
import { GRUPOS, instanteDoRetorno, proximoDiaUtil, type Grupo, type TipoAcao } from "@/lib/fila-do-dia";
import { isLostReasonCode, LOST_STAGE_KEYS, validateLostReason, type LostReasonCode } from "@/lib/lost-reason";
import type { Janela } from "@/lib/repasse-popup";

/** Mais longe que isto, adiar vira esquecer: o lead esfria e ninguém lembra por quê. */
export const MAX_DIAS_ADIAMENTO = 180;
/** "Liguei" e não atendeu: o item volta sozinho depois deste número de dias de trabalho. */
export const DIAS_UTEIS_NAO_ATENDEU = 2;
export const MAX_NOTA = 500;

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const TIPOS: readonly TipoAcao[] = ["adiado", "nao_atendeu", "encerrado"];
/** Etapas em que o card já não está aberto: "Encerrar" não mexe nele. */
const ETAPAS_FECHADAS = new Set<string>(["fechado_ganho", "recuperado", ...LOST_STAGE_KEYS]);

export function ehUuid(v: unknown): v is string {
  return typeof v === "string" && UUID.test(v);
}

/** A linha que vai para `fila_do_dia_acoes` (sem vendedor e autor, que vêm do login). */
export interface LinhaAcao {
  lead_id: string;
  tipo: TipoAcao;
  por_ligacao: boolean;
  grupo: Grupo | null;
  retornar_em: string | null;
  motivo_codigo: LostReasonCode | null;
  nota: string | null;
}

export type ResultadoValidacao = { ok: true; linha: LinhaAcao } | { ok: false; erro: string };

/** De quem é o item em que este login age (N53). Vendedor: o próprio. Admin: o do item. */
export function vendedorDaAcao(
  { userId, admin, pedido }: { userId: string; admin: boolean; pedido: unknown },
): { ok: true; vendedorId: string } | { ok: false; status: 400 | 403 } {
  const pedidoTexto = typeof pedido === "string" && pedido.trim() ? pedido.trim() : null;
  if (!admin) return pedidoTexto && pedidoTexto !== userId ? { ok: false, status: 403 } : { ok: true, vendedorId: userId };
  return pedidoTexto ? { ok: true, vendedorId: pedidoTexto } : { ok: false, status: 400 };
}

const texto = (v: unknown): string => (typeof v === "string" ? v.trim() : "");

export function validarAcao(corpo: unknown, { agora, janela }: { agora: Date; janela: Janela | undefined }): ResultadoValidacao {
  if (!corpo || typeof corpo !== "object") return { ok: false, erro: "Pedido vazio." };
  const c = corpo as Record<string, unknown>;

  if (!ehUuid(c.lead_id)) return { ok: false, erro: "Lead inválido." };
  if (!TIPOS.includes(c.tipo as TipoAcao)) return { ok: false, erro: "Ação desconhecida." };
  const tipo = c.tipo as TipoAcao;

  let grupo: Grupo | null = null;
  if (c.grupo !== undefined && c.grupo !== null) {
    if (!GRUPOS.includes(c.grupo as Grupo)) return { ok: false, erro: "Grupo desconhecido." };
    grupo = c.grupo as Grupo;
  }

  let nota: string | null = texto(c.nota) || null;
  if (nota && nota.length > MAX_NOTA) return { ok: false, erro: `Anotação com mais de ${MAX_NOTA} caracteres.` };

  const base = { lead_id: c.lead_id, tipo, grupo, por_ligacao: c.por_ligacao === true };

  if (tipo === "nao_atendeu") {
    // A data é do sistema: volta em 2 dias de trabalho, na abertura. O que vier do navegador é ignorado.
    const retornar = proximoDiaUtil(agora, janela, DIAS_UTEIS_NAO_ATENDEU);
    return { ok: true, linha: { ...base, por_ligacao: true, retornar_em: retornar.toISOString(), motivo_codigo: null, nota } };
  }

  if (tipo === "adiado") {
    const dia = texto(c.retornar_dia);
    if (!dia) return { ok: false, erro: "Escolha a data em que o item volta." };
    let retornar: Date;
    try {
      retornar = instanteDoRetorno(dia, janela);
    } catch {
      return { ok: false, erro: "Data inválida." };
    }
    if (retornar.getTime() <= agora.getTime()) {
      return { ok: false, erro: "Essa data já passou: o item volta no começo do expediente do dia escolhido." };
    }
    if (retornar.getTime() > agora.getTime() + MAX_DIAS_ADIAMENTO * 86_400_000) {
      return { ok: false, erro: `Escolha uma data em até ${MAX_DIAS_ADIAMENTO} dias.` };
    }
    return { ok: true, linha: { ...base, retornar_em: retornar.toISOString(), motivo_codigo: null, nota } };
  }

  // encerrado
  const motivo = texto(c.motivo_codigo);
  const concorrente = texto(c.concorrente);
  const erroMotivo = validateLostReason(motivo, concorrente);
  if (erroMotivo || !isLostReasonCode(motivo)) return { ok: false, erro: erroMotivo ?? "Escolha o motivo." };
  if (motivo === "comprou_outro") {
    nota = [`Comprou de: ${concorrente}`, nota].filter(Boolean).join(" · ");
    if (nota.length > MAX_NOTA) return { ok: false, erro: `Anotação com mais de ${MAX_NOTA} caracteres.` };
  }
  return { ok: true, linha: { ...base, retornar_em: null, motivo_codigo: motivo, nota } };
}

// ── Leituras ───────────────────────────────────────────────────────────────

async function linhas<T>(consulta: PromiseLike<{ data: unknown; error: { message: string } | null }>): Promise<T[]> {
  const { data, error } = await consulta;
  if (error) throw new Error(error.message);
  return (data ?? []) as T[];
}

function diasEntre(inicio: string, fim: string): string[] {
  const dias: string[] = [];
  const ultimo = new Date(`${fim}T12:00:00Z`).getTime();
  for (let t = new Date(`${inicio}T12:00:00Z`).getTime(); t <= ultimo && dias.length < 400; t += 86_400_000) {
    dias.push(new Date(t).toISOString().slice(0, 10));
  }
  return dias;
}

/** Horário do vendedor (`sla_seller_config` + `sla_overrides`). Sem cadastro: `undefined`. */
export async function janelaDoVendedor(sb: SupabaseClient, vendedorId: string): Promise<Janela | undefined> {
  const [configs, overrides] = await Promise.all([
    linhas<{ user_id: string; window_start_minute: number; window_end_minute: number; active_weekdays: number[] }>(
      sb.from("sla_seller_config")
        .select("user_id, window_start_minute, window_end_minute, active_weekdays")
        .eq("user_id", vendedorId)
        .eq("active", true),
    ),
    linhas<{ user_id: string | null; start_date: string; end_date: string }>(
      sb.from("sla_overrides").select("user_id, start_date, end_date"),
    ),
  ]);
  const c = configs.find((x) => x.user_id === vendedorId);
  if (!c) return undefined;
  return {
    startMin: c.window_start_minute,
    endMin: c.window_end_minute,
    weekdays: c.active_weekdays ?? [],
    excludedDates: overrides
      .filter((o) => o.user_id === null || o.user_id === vendedorId)
      .flatMap((o) => diasEntre(o.start_date, o.end_date)),
  };
}

export interface CardAberto {
  deal_id: string;
  pipeline_id: string;
  /** Etapa de Perdido do funil do card; `null` se o funil não tiver uma. */
  perdido_stage_id: string | null;
}

/** Cards abertos do lead nos funis do vendedor: os que "Encerrar" leva a Perdido. */
export async function buscarCardsAbertos(
  sb: SupabaseClient,
  { leadId, vendedorId }: { leadId: string; vendedorId: string },
): Promise<CardAberto[]> {
  const funis = await linhas<{ id: string }>(sb.from("pipelines").select("id").eq("owner_user_id", vendedorId));
  const ids = funis.map((f) => f.id);
  if (ids.length === 0) return [];

  const [deals, etapas] = await Promise.all([
    linhas<{ id: string; pipeline_id: string; stage_id: string | null }>(
      sb.from("deals")
        .select("id, pipeline_id, stage_id")
        .eq("lead_id", leadId)
        .in("pipeline_id", ids)
        .is("closed_at", null),
    ),
    linhas<{ id: string; pipeline_id: string; key: string }>(
      sb.from("pipeline_stages").select("id, pipeline_id, key").in("pipeline_id", ids),
    ),
  ]);

  const chaveDaEtapa = new Map(etapas.map((e) => [e.id, e.key]));
  const perdidoDoFunil = new Map<string, string>();
  for (const e of etapas) {
    if ((LOST_STAGE_KEYS as readonly string[]).includes(e.key) && !perdidoDoFunil.has(e.pipeline_id)) {
      perdidoDoFunil.set(e.pipeline_id, e.id);
    }
  }

  return deals
    .filter((d) => !ETAPAS_FECHADAS.has(chaveDaEtapa.get(d.stage_id ?? "") ?? ""))
    .map((d) => ({ deal_id: d.id, pipeline_id: d.pipeline_id, perdido_stage_id: perdidoDoFunil.get(d.pipeline_id) ?? null }));
}
