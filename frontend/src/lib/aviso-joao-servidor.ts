/**
 * Servidor do aviso "João, leia" (S12; decisões H5 e H27 a H31 do Rafael, 07/12/2026).
 *
 * Lê a fila de pendências do vendedor, grava a resposta de um toque (e o que ela muda no
 * cliente, na venda ou no card), desfaz e resume para o administrador. Roda só no servidor,
 * com o client de serviço: a tela nunca fala direto com `pendencias_vendedor`.
 *
 * As regras (ordem, botões, o que cada toque grava, quando uma pendência caduca) moram em
 * `aviso-joao.ts`; aqui fica só o banco.
 */
import type { SupabaseClient } from "@supabase/supabase-js";
import { LOST_REASONS } from "@/lib/lost-reason";
import {
  MARCA_DESFAZER,
  type Acao,
  type AlvoAgora,
  type ContextoDaCarga,
  type Pendencia,
  type TipoPendencia,
  aindaVale,
  fila,
  planoDeGravacao,
  podeDesfazer,
  rotuloDaResposta,
  voltaDoNaoSei,
} from "@/lib/aviso-joao";

type Sb = SupabaseClient;
type Linha = Record<string, unknown>;

const TABELA = "pendencias_vendedor";
const PAGINA = 1000;
/** Itens que vão ao navegador por consulta: o da tela e os próximos (troca sem espera). */
export const ITENS_POR_CONSULTA = 3;
const MOTIVOS_OFICIAIS: readonly string[] = LOST_REASONS.map((r) => r.code);

export interface ContextoTela extends ContextoDaCarga {
  primeiro_nome?: string;
  /** Duas ou três linhas: o que comprou, quanto, o que disse e quando. */
  linhas?: string[];
  /** Valor do botão que o sistema sugere (fica em destaque). */
  sugestao?: string | null;
  /** Só em "é a mesma pessoa?": o outro cadastro. */
  outro?: { primeiro_nome?: string; linhas?: string[] };
}

/** O que o navegador recebe de cada pendência: nada de "antes", nem de quem respondeu. */
export interface ItemTela {
  id: string;
  tipo: TipoPendencia;
  lead_id: string;
  alvo_id: string;
  outro_lead_id: string | null;
  contexto: ContextoTela;
}

export interface Resultado {
  status: number;
  corpo: Record<string, unknown>;
}

/** Troca de segmento pelo serviço da S5 (FastAPI): ele grava o manual e leva os cards junto. */
export type SegmentoNoBackend = (
  leadId: string,
  segmento: string,
  por: string,
) => Promise<{ ok: true } | { ok: false; erro: string }>;

interface LinhaPendencia extends Pendencia {
  outro_lead_id: string | null;
  contexto: ContextoTela | null;
  resposta: string | null;
  antes: Antes | null;
}

interface Antes {
  lead?: Linha;
  cards?: Linha[];
  venda?: Linha;
  card?: Linha;
}

const CAMPOS_LEAD = "id, segmento, segmento_fonte, segmento_por, segmento_em";
const CAMPOS_CARD =
  "id, pipeline_id, stage_id, stage, category, entered_stage_at, closed_at, lost_reason, lost_reason_code, updated_at";

// ── Leitura ────────────────────────────────────────────────────────────────

async function lerPendenciasDoVendedor(sb: Sb, userId: string): Promise<LinhaPendencia[]> {
  const todas: LinhaPendencia[] = [];
  for (let de = 0; ; de += PAGINA) {
    const { data, error } = await sb
      .from(TABELA)
      .select("*")
      .eq("vendedor_id", userId)
      .in("estado", ["aberta", "nao_sei"])
      .order("id", { ascending: true })
      .range(de, de + PAGINA - 1);
    if (error) throw new Error(error.message);
    const linhas = (data ?? []) as LinhaPendencia[];
    todas.push(...linhas);
    if (linhas.length < PAGINA) return todas;
  }
}

function emLotes<T>(itens: T[], tamanho = 100): T[][] {
  const lotes: T[][] = [];
  for (let i = 0; i < itens.length; i += tamanho) lotes.push(itens.slice(i, i + tamanho));
  return lotes;
}

async function lerPorIds(sb: Sb, tabela: string, campos: string, ids: string[]): Promise<Map<string, Linha>> {
  const mapa = new Map<string, Linha>();
  const unicos = [...new Set(ids.filter(Boolean))];
  for (const lote of emLotes(unicos)) {
    const { data, error } = await sb.from(tabela).select(campos).in("id", lote);
    if (error) throw new Error(error.message);
    for (const l of (data ?? []) as unknown as Linha[]) mapa.set(String(l.id), l);
  }
  return mapa;
}

/** Estado de hoje do alvo de cada pendência, para `aindaVale`. */
async function lerAlvos(sb: Sb, ps: LinhaPendencia[]): Promise<Map<string, AlvoAgora>> {
  const doLead = ps.filter((p) => ["segmento", "confirma_optout", "mesma_pessoa"].includes(p.tipo));
  const leads = await lerPorIds(
    sb,
    "leads",
    "id, segmento, segmento_fonte, segmento_por, opt_out",
    doLead.flatMap((p) => [p.lead_id, p.outro_lead_id ?? ""]),
  );
  const vendas = await lerPorIds(sb, "sales", "id, tipo, status", ps.filter((p) => p.tipo === "venda").map((p) => p.alvo_id));
  const cards = await lerPorIds(
    sb,
    "deals",
    "id, stage_id, lost_reason, lost_reason_code",
    ps.filter((p) => p.tipo === "ja_chamado" || p.tipo === "motivo_perda").map((p) => p.alvo_id),
  );
  const etapas = await lerPorIds(sb, "pipeline_stages", "id, key", [...cards.values()].map((c) => String(c.stage_id ?? "")));

  const alvos = new Map<string, AlvoAgora>();
  for (const p of ps) {
    switch (p.tipo) {
      case "segmento":
      case "confirma_optout": {
        const l = leads.get(p.lead_id);
        alvos.set(p.id, l
          ? {
              existe: true,
              segmento: (l.segmento as string | null) ?? null,
              segmento_fonte: (l.segmento_fonte as string | null) ?? null,
              segmento_por: (l.segmento_por as string | null) ?? null,
              opt_out: l.opt_out === true,
            }
          : { existe: false });
        break;
      }
      case "mesma_pessoa":
        alvos.set(p.id, { existe: leads.has(p.lead_id), outro_existe: !!p.outro_lead_id && leads.has(p.outro_lead_id) });
        break;
      case "venda": {
        const v = vendas.get(p.alvo_id);
        alvos.set(p.id, v ? { existe: true, tipo: (v.tipo as string | null) ?? null, status: (v.status as string | null) ?? null } : { existe: false });
        break;
      }
      case "ja_chamado":
      case "motivo_perda": {
        const c = cards.get(p.alvo_id);
        alvos.set(p.id, c
          ? {
              existe: true,
              etapa: (etapas.get(String(c.stage_id ?? ""))?.key as string | undefined) ?? null,
              tem_motivo: !!(c.lost_reason_code || c.lost_reason),
            }
          : { existe: false });
        break;
      }
    }
  }
  return alvos;
}

async function marcarCaducou(sb: Sb, ids: string[], agora: Date): Promise<void> {
  for (const lote of emLotes(ids)) {
    const { error } = await sb
      .from(TABELA)
      .update({ estado: "caducou", atualizado_em: agora.toISOString() })
      .in("id", lote)
      .in("estado", ["aberta", "nao_sei"]);
    if (error) throw new Error(error.message);
  }
}

function paraTela(p: LinhaPendencia): ItemTela {
  return {
    id: p.id,
    tipo: p.tipo,
    lead_id: p.lead_id,
    alvo_id: p.alvo_id,
    outro_lead_id: p.outro_lead_id ?? null,
    contexto: p.contexto ?? {},
  };
}

/**
 * Fila do vendedor: o total que falta e os próximos itens, já conferidos. Confere aos
 * poucos (de 20 em 20, na ordem), até juntar `quantos` que ainda valem; o que caducou é
 * gravado como tal e sai do total.
 */
export async function lerFila(
  sb: Sb,
  { userId, agora, quantos = ITENS_POR_CONSULTA }: { userId: string; agora: Date; quantos?: number },
): Promise<{ total: number; itens: ItemTela[] }> {
  const ordem = fila(await lerPendenciasDoVendedor(sb, userId), agora, userId) as LinhaPendencia[];
  const itens: ItemTela[] = [];
  let caducadas = 0;
  for (let i = 0; i < ordem.length && itens.length < quantos; i += 20) {
    const lote = ordem.slice(i, i + 20);
    const alvos = await lerAlvos(sb, lote);
    const mortas: string[] = [];
    for (const p of lote) {
      const alvo = alvos.get(p.id) ?? { existe: false };
      if (!aindaVale(p.tipo, p.contexto ?? {}, alvo)) mortas.push(p.id);
      else if (itens.length < quantos) itens.push(paraTela(p));
    }
    if (mortas.length) await marcarCaducou(sb, mortas, agora);
    caducadas += mortas.length;
  }
  return { total: ordem.length - caducadas, itens };
}

// ── Responder ──────────────────────────────────────────────────────────────

async function lerPendencia(sb: Sb, id: string): Promise<LinhaPendencia | null> {
  const { data, error } = await sb.from(TABELA).select("*").eq("id", id).maybeSingle();
  if (error) throw new Error(error.message);
  return (data as LinhaPendencia | null) ?? null;
}

async function capturarAntes(sb: Sb, p: LinhaPendencia, acoes: Acao[]): Promise<Antes> {
  const antes: Antes = {};
  if (acoes.some((a) => a.acao === "segmento")) {
    const { data: lead } = await sb.from("leads").select(CAMPOS_LEAD).eq("id", p.lead_id).maybeSingle();
    if (lead) antes.lead = lead as Linha;
    // O serviço da S5 pode levar os cards do cliente para o funil do segmento novo.
    const { data: cards } = await sb.from("deals").select(CAMPOS_CARD).eq("lead_id", p.lead_id);
    antes.cards = (cards ?? []) as Linha[];
  }
  if (acoes.some((a) => a.acao === "tipo_venda")) {
    const { data } = await sb.from("sales").select("id, tipo, tipo_fonte").eq("id", p.alvo_id).maybeSingle();
    if (data) antes.venda = data as Linha;
  }
  if (acoes.some((a) => a.acao === "mover_card" || a.acao === "perder_card" || a.acao === "motivo_perda")) {
    const { data } = await sb.from("deals").select(CAMPOS_CARD).eq("id", p.alvo_id).maybeSingle();
    if (data) antes.card = data as Linha;
  }
  return antes;
}

async function etapaDoFunil(sb: Sb, pipelineId: string, chave: string): Promise<string | null> {
  const { data } = await sb
    .from("pipeline_stages")
    .select("id")
    .eq("pipeline_id", pipelineId)
    .eq("key", chave)
    .limit(1);
  return ((data ?? []) as Linha[])[0]?.id as string | undefined ?? null;
}

async function atualizar(sb: Sb, tabela: string, id: string, valores: Linha): Promise<void> {
  const { error } = await sb.from(tabela).update(valores).eq("id", id);
  if (error) throw new Error(error.message);
}

async function executar(
  sb: Sb,
  acao: Acao,
  { email, agora, segmentoNoBackend }: { email: string; agora: Date; segmentoNoBackend: SegmentoNoBackend },
): Promise<void> {
  const quando = agora.toISOString();
  switch (acao.acao) {
    case "segmento": {
      const r = await segmentoNoBackend(acao.lead_id, acao.segmento, email);
      if (!r.ok) throw new Error(r.erro);
      return;
    }
    case "tipo_venda":
      // Mesma regra do PATCH /api/sales/[id] (S3a, K5): correção à mão é `tipo_fonte = vendedor`.
      return atualizar(sb, "sales", acao.sale_id, { tipo: acao.tipo, tipo_fonte: "vendedor" });
    case "mover_card": {
      const { data: funis } = await sb.from("pipelines").select("id").eq("name", acao.funil).limit(1);
      const funil = ((funis ?? []) as Linha[])[0]?.id as string | undefined;
      if (!funil) throw new Error(`Funil "${acao.funil}" não encontrado.`);
      const etapa = await etapaDoFunil(sb, funil, acao.etapa);
      if (!etapa) throw new Error(`Etapa "${acao.etapa}" não encontrada em "${acao.funil}".`);
      return atualizar(sb, "deals", acao.deal_id, {
        pipeline_id: funil,
        stage_id: etapa,
        stage: acao.etapa,
        category: acao.funil.includes("Private Label") ? "private_label" : "atacado",
        entered_stage_at: quando,
        closed_at: null,
        updated_at: quando,
      });
    }
    case "perder_card": {
      const { data: card } = await sb.from("deals").select("id, pipeline_id").eq("id", acao.deal_id).maybeSingle();
      const funil = (card as Linha | null)?.pipeline_id as string | undefined;
      if (!funil) throw new Error("Card sem funil.");
      const etapa = await etapaDoFunil(sb, funil, "fechado_perdido");
      if (!etapa) throw new Error("Funil sem etapa Perdido.");
      return atualizar(sb, "deals", acao.deal_id, {
        stage_id: etapa,
        stage: "fechado_perdido",
        closed_at: quando,
        entered_stage_at: quando,
        lost_reason_code: acao.motivo,
        ...(acao.observacao ? { lost_reason: acao.observacao } : {}),
        updated_at: quando,
      });
    }
    case "motivo_perda":
      return atualizar(sb, "deals", acao.deal_id, { lost_reason_code: acao.motivo, updated_at: quando });
  }
}

const CAMPOS_RESTAURAR_CARD = [
  "pipeline_id", "stage_id", "stage", "category", "entered_stage_at", "closed_at", "lost_reason", "lost_reason_code",
] as const;

/** Devolve o que o toque mudou. Cards e venda voltam como estavam; o segmento volta como manual carimbado. */
async function restaurar(sb: Sb, antes: Antes | null, { email, agora }: { email: string; agora: Date }): Promise<void> {
  if (!antes) return;
  const quando = agora.toISOString();
  const cards = [...(antes.cards ?? []), ...(antes.card ? [antes.card] : [])];
  for (const c of cards) {
    const valores: Linha = { updated_at: quando };
    for (const k of CAMPOS_RESTAURAR_CARD) if (k in c) valores[k] = c[k];
    await atualizar(sb, "deals", String(c.id), valores);
  }
  if (antes.venda) {
    await atualizar(sb, "sales", String(antes.venda.id), { tipo: antes.venda.tipo ?? null, tipo_fonte: antes.venda.tipo_fonte ?? null });
  }
  if (antes.lead) {
    const { data: hoje } = await sb.from("leads").select(CAMPOS_LEAD).eq("id", String(antes.lead.id)).maybeSingle();
    const h = (hoje ?? {}) as Linha;
    const igual = (h.segmento ?? null) === (antes.lead.segmento ?? null) && (h.segmento_fonte ?? null) === (antes.lead.segmento_fonte ?? null);
    if (!igual) {
      // O gatilho da S5 só deixa mudar um manual com outro manual de carimbo novo.
      await atualizar(sb, "leads", String(antes.lead.id), {
        segmento: antes.lead.segmento ?? null,
        segmento_fonte: "manual",
        segmento_por: `${MARCA_DESFAZER} ${email}`,
        segmento_em: quando,
      });
    }
  }
}

export async function responder(
  sb: Sb,
  {
    id,
    userId,
    email,
    resposta,
    agora,
    segmentoNoBackend,
  }: { id: string; userId: string; email: string; resposta: string; agora: Date; segmentoNoBackend: SegmentoNoBackend },
): Promise<Resultado> {
  const p = await lerPendencia(sb, id);
  if (!p) return { status: 404, corpo: { error: "Pendência não encontrada." } };
  if (p.vendedor_id !== userId) return { status: 403, corpo: { error: "Esta pergunta é de outro vendedor." } };

  const plano = planoDeGravacao(p, resposta, MOTIVOS_OFICIAIS);
  if (!plano.ok) {
    const jaFoi = p.estado !== "aberta" && p.estado !== "nao_sei";
    return { status: jaFoi ? 409 : 400, corpo: { error: plano.erro } };
  }

  const alvo = (await lerAlvos(sb, [p])).get(p.id) ?? { existe: false };
  if (!aindaVale(p.tipo, p.contexto ?? {}, alvo)) {
    await marcarCaducou(sb, [p.id], agora);
    return { status: 409, corpo: { error: "Isso já foi resolvido por outro caminho.", caducou: true } };
  }

  const antes = await capturarAntes(sb, p, plano.acoes);
  const quando = agora.toISOString();

  // Trava: só grava se a pendência ainda está como foi lida (dois toques não gravam duas vezes).
  const { data: travada, error: erroTrava } = await sb
    .from(TABELA)
    .update({
      estado: plano.estado,
      resposta,
      respondida_por: userId,
      respondida_em: quando,
      volta_em: plano.estado === "nao_sei" ? voltaDoNaoSei(agora).toISOString() : null,
      antes,
      atualizado_em: quando,
    })
    .eq("id", p.id)
    .eq("estado", p.estado)
    .select("id");
  if (erroTrava) throw new Error(erroTrava.message);
  if (!travada || (travada as Linha[]).length === 0) {
    return { status: 409, corpo: { error: "Esta pendência já foi respondida." } };
  }

  try {
    for (const acao of plano.acoes) await executar(sb, acao, { email, agora, segmentoNoBackend });
  } catch (err) {
    // Falhou no meio: devolve o que deu tempo de mudar e reabre a pergunta.
    console.error("[aviso-joao] gravação falhou:", err);
    try {
      await restaurar(sb, antes, { email, agora });
    } catch (e) {
      console.error("[aviso-joao] volta depois da falha também falhou:", e);
    }
    await sb
      .from(TABELA)
      .update({ estado: p.estado, resposta: p.resposta ?? null, respondida_por: p.respondida_por ?? null, respondida_em: p.respondida_em ?? null, volta_em: p.volta_em ?? null, antes: null, atualizado_em: quando })
      .eq("id", p.id);
    return { status: 502, corpo: { error: "Não deu para gravar agora. Tente de novo." } };
  }

  return { status: 200, corpo: { ok: true, estado: plano.estado } };
}

// ── Desfazer ───────────────────────────────────────────────────────────────

export async function desfazer(
  sb: Sb,
  { id, userId, admin, email, agora }: { id: string; userId: string; admin: boolean; email: string; agora: Date },
): Promise<Resultado> {
  const p = await lerPendencia(sb, id);
  if (!p) return { status: 404, corpo: { error: "Pendência não encontrada." } };
  if (p.estado !== "resolvida" && p.estado !== "nao_sei") {
    return { status: 409, corpo: { error: "Não há resposta para desfazer." } };
  }
  if (!podeDesfazer(p, { userId, admin, agora })) {
    return { status: 403, corpo: { error: "O prazo para desfazer passou. Peça ao Rafael." } };
  }
  await restaurar(sb, p.antes, { email, agora });
  const { error } = await sb
    .from(TABELA)
    .update({ estado: "aberta", resposta: null, respondida_por: null, respondida_em: null, volta_em: null, antes: null, atualizado_em: agora.toISOString() })
    .eq("id", p.id)
    .eq("estado", p.estado);
  if (error) throw new Error(error.message);
  return { status: 200, corpo: { ok: true } };
}

// ── Resumo do administrador ────────────────────────────────────────────────

export interface ResumoPorTipo {
  total: number;
  faltam: number;
  resolvidas: number;
  nao_sei: number;
  caducaram: number;
}

export interface Resumo extends ResumoPorTipo {
  por_tipo: Partial<Record<TipoPendencia, ResumoPorTipo>>;
  ultimas: {
    id: string;
    tipo: TipoPendencia;
    primeiro_nome: string;
    resposta: string | null;
    rotulo: string;
    estado: string;
    respondida_em: string | null;
  }[];
}

function contar(alvo: ResumoPorTipo, estado: string): void {
  alvo.total += 1;
  if (estado === "aberta" || estado === "nao_sei") alvo.faltam += 1;
  if (estado === "resolvida") alvo.resolvidas += 1;
  if (estado === "nao_sei") alvo.nao_sei += 1;
  if (estado === "caducou") alvo.caducaram += 1;
}

const zero = (): ResumoPorTipo => ({ total: 0, faltam: 0, resolvidas: 0, nao_sei: 0, caducaram: 0 });

export async function resumoAdmin(sb: Sb, { agora }: { agora: Date }): Promise<Resumo> {
  void agora;
  const todas: LinhaPendencia[] = [];
  for (let de = 0; ; de += PAGINA) {
    const { data, error } = await sb
      .from(TABELA)
      .select("id, tipo, estado, resposta, respondida_em, contexto")
      .order("id", { ascending: true })
      .range(de, de + PAGINA - 1);
    if (error) throw new Error(error.message);
    const linhas = (data ?? []) as LinhaPendencia[];
    todas.push(...linhas);
    if (linhas.length < PAGINA) break;
  }
  const resumo: Resumo = { ...zero(), por_tipo: {}, ultimas: [] };
  for (const p of todas) {
    contar(resumo, p.estado);
    contar((resumo.por_tipo[p.tipo] ??= zero()), p.estado);
  }
  resumo.ultimas = todas
    .filter((p) => (p.estado === "resolvida" || p.estado === "nao_sei") && p.respondida_em)
    .sort((a, b) => String(b.respondida_em).localeCompare(String(a.respondida_em)))
    .slice(0, 15)
    .map((p) => ({
      id: p.id,
      tipo: p.tipo,
      primeiro_nome: p.contexto?.primeiro_nome ?? "Cliente",
      resposta: p.resposta,
      rotulo: rotuloDaResposta(p.tipo, p.resposta),
      estado: p.estado,
      respondida_em: p.respondida_em ?? null,
    }));
  return resumo;
}
