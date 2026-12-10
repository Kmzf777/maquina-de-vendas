export interface Lead {
  id: string;
  phone: string;
  name: string | null;
  company: string | null;
  stage: string;
  /** Segmento (cartão b67f1c6b), separado da fase em `stage`. */
  segmento?: string | null;
  status: string;
  last_msg_at: string | null;
  last_customer_message_at: string | null;
  created_at: string;
  assigned_to: string | null;
  human_control: boolean;
  channel: string;
  // B2B fields
  cnpj: string | null;
  razao_social: string | null;
  nome_fantasia: string | null;
  endereco: string | null;
  /** Endereço estruturado (cartão b3788533); `endereco` vira o texto formatado dele. */
  cep?: string | null;
  logradouro?: string | null;
  numero?: string | null;
  complemento?: string | null;
  bairro?: string | null;
  municipio?: string | null;
  uf?: string | null;
  telefone_comercial: string | null;
  email: string | null;
  instagram: string | null;
  inscricao_estadual: string | null;
  // Metrics
  entered_stage_at: string | null;
  first_response_at: string | null;
  on_hold: boolean;
  ai_enabled: boolean;
  // Bloqueio do lead (hard opt-out): fonte canônica do "lead bloqueado". A UI de
  // /conversas trava o composer e troca o item do menu com base nele, então ele
  // PRECISA vir no select das conversas (ver conversationSelect).
  opt_out?: boolean;
  notes: string | null;
  metadata?: Record<string, unknown> | null;
  traffic_type?: "paid" | "organic" | null;
  utm_source?: string | null;
  utm_campaign?: string | null;
  // ERP
  bling_contact_id?: number | null;
}

export interface Pipeline {
  id: string;
  name: string;
  order_index: number;
  owner_user_id: string | null;
  is_universal: boolean;
  created_at: string;
  updated_at: string;
  /** F8: preenchido = funil de arquivo, fora do seletor do Kanban. Ausente em banco sem a coluna. */
  archived_at?: string | null;
}

export interface PipelineStage {
  id: string;
  pipeline_id: string;
  label: string;
  key: string | null; // 'fechado_ganho' | 'fechado_perdido' | null
  dot_color: string;
  order_index: number;
  is_protected: boolean;
  created_at: string;
}

export interface Deal {
  id: string;
  lead_id: string;
  pipeline_id: string | null;
  stage_id: string | null;
  title: string;
  value: number;
  stage: string;
  category: string | null;
  expected_close_date: string | null;
  /** uuid de `public.vendedores` (FK desde o cartão b67f1c6b); null = sem vendedor. */
  assigned_to: string | null;
  closed_at: string | null;
  lost_reason: string | null;
  /** F4: motivo estruturado (lib/lost-reason.ts). null = perda antiga ou deal aberto. */
  lost_reason_code?: string | null;
  lost_competitor?: string | null;
  created_at: string;
  updated_at: string;
  // Joined fields
  leads?: {
    id: string;
    name: string | null;
    company: string | null;
    phone: string;
    nome_fantasia: string | null;
    notes: string | null;
    /** S13: ramo do lead na frente do card (leitura do quadro traz os dois). */
    segmento?: string | null;
    stage?: string | null;
  };
  pipeline_stages?: PipelineStage | null;
}

export interface ReactionTarget {
  id: string;
  content: string | null;
  role: string;
  message_type?: string | null;
}

/** Badge de reação ancorado na bolha alvo (estilo WhatsApp). */
export interface MessageReaction {
  emoji: string;
  role: string; // "user" = lead reagiu; "assistant" = nós reagimos
}

export interface Message {
  id: string;
  lead_id: string;
  conversation_id?: string | null;
  role: string;       // "user" | "assistant" | "system"
  content: string;
  stage: string | null;
  sent_by: string;    // "agent" | "seller" | "cadence" | "user"
  created_at: string;
  message_type?: string;
  media_url?: string;
  document_name?: string | null;
  media_mime?: string | null;
  metadata?: Record<string, unknown> | null;
  wamid?: string | null;
  delivery_status?: "accepted" | "sent" | "delivered" | "read" | "failed" | "undelivered" | null;
  quoted_wamid?: string | null;
  quoted_message_id?: string | null;
  quoted_message?: QuotedMessage | null;
  reaction_target?: ReactionTarget | null;
  /** Reações recebidas por ESTA mensagem (derivado no client, não é coluna). */
  reactions?: MessageReaction[];
  /** true quando a reação já aparece como badge na bolha alvo (não renderizar bolha própria). */
  reaction_attached?: boolean;
}

export interface QuotedMessage {
  id: string;
  content: string | null;
  role: string;
  message_type?: string | null;
}

export interface Tag {
  id: string;
  name: string;
  color: string;
  created_at: string;
}

export interface QuickReply {
  id: string;
  shortcut: string | null;
  title: string;
  content: string;
  created_at: string;
  updated_at: string;
}

export interface Broadcast {
  id: string;
  name: string;
  channel_id: string | null;
  template_name: string;
  template_preset_id: string | null;
  template_variables: Record<string, unknown>;
  total_leads: number;
  sent: number;
  failed: number;
  delivered: number;
  template_language_code: string;
  status: "draft" | "scheduled" | "running" | "paused" | "completed" | "failed";
  scheduled_at: string | null;
  send_interval_min: number;
  send_interval_max: number;
  cadence_id: string | null;
  agent_profile_id: string | null;
  move_to_stage_id: string | null;
  created_at: string;
  updated_at: string;
  // Joined
  move_to_stage?: {
    id: string;
    label: string;
    pipeline_id: string;
    pipelines: { name: string } | null;
  } | null;
}

export interface BroadcastLead {
  id: string;
  broadcast_id: string;
  lead_id: string;
  status: "pending" | "sent" | "failed" | "delivered";
  sent_at: string | null;
  error_message: string | null;
  deal_moved_at: string | null;
  first_replied_at: string | null;
  leads?: { id: string; name: string | null; phone: string };
}

export interface BroadcastMetrics {
  replied_count: number;
  reply_rate: number;        // 0–100
  avg_reply_secs: number | null;
  median_reply_secs: number | null;
}


export interface MessageTemplate {
  id: string;
  channel_id: string;
  name: string;
  language: string;
  category: string | null;
  requested_category: string | null;
  status: string;
  created_at: string;
  // Campos enriquecidos (parseados de components — presentes quando retornados por /api/templates)
  body?: string;
  header?: { type: "TEXT" | "IMAGE" | "VIDEO" | "DOCUMENT"; text?: string; example?: string } | null;
  footer?: string | null;
  buttons?: { type: string; text: string }[];
  params?: { index: number; paramName: string; example: string }[];
  paramsType?: "positional" | "named" | "none";
}

export interface TemplatePreset {
  id: string;
  name: string;
  template_name: string;
  variables: Record<string, unknown>;
  created_at: string;
  updated_at: string;
}

export interface LeadNote {
  id: string;
  lead_id: string;
  author: string;
  content: string;
  created_at: string;
}

export interface LeadEvent {
  id: string;
  lead_id: string;
  event_type: string;
  old_value: string | null;
  new_value: string | null;
  metadata: Record<string, unknown> | null;
  created_at: string;
}

export interface Channel {
  id: string;
  name: string;
  phone: string;
  provider: "meta_cloud" | "evolution";
  provider_config: Record<string, string>;
  agent_profile_id: string | null;
  agent_profiles?: { id: string; name: string } | null;
  mode?: "ai" | "human";
  is_active: boolean;
  created_at: string;
}

/**
 * Eixo ORTOGONAL ao `prompt_key`: diz QUEM atende, não que persona atende.
 * `llm` = orquestrador Gemini; `button_flow` = fluxo determinístico de botões
 * (backend/app/button_flow), que roda inclusive em canal `mode='human'`.
 * Coluna criada por supabase/migrations/20260820_button_flow_agent.sql.
 */
export type AgentKind = "llm" | "button_flow";

export interface AgentProfile {
  id: string;
  name: string;
  /** Opcional: `GET /api/agent-profiles` preenche 'llm' quando o banco ainda não tem a coluna. */
  kind?: AgentKind;
  model: string;
  stages: Record<string, {
    prompt: string;
    model: string;
    tools: string[];
  }>;
  base_prompt: string;
  created_at: string;
  updated_at: string;
}

export interface Conversation {
  id: string;
  lead_id: string;
  channel_id: string;
  stage: string;
  status: string;
  last_msg_at: string | null;
  created_at: string;
  agent_profile_id: string | null;
  last_message_text: string | null;
  unread_count: number;
  // Janela de 24h POR CANAL: última mensagem do cliente NESTA conversa (lead+canal).
  // Fonte da janela independente por canal — não confundir com Lead.last_customer_message_at (global).
  last_customer_message_at: string | null;
  whatsapp_window_expires_at: string | null;
  followup_enabled: boolean;
  deal_pipeline_name?: string | null;
  deal_stage_label?: string | null;
  deal_stage_dot_color?: string | null;
  first_seller_response_at: string | null;
  last_seller_response_at: string | null;
  leads?: Lead;
  channels?: {
    id: string;
    name: string;
    phone: string;
    provider: string;
    agent_profile_id: string | null;
    mode?: "ai" | "human";
    // Persona default do canal — fallback quando a conversa não fixou agent_profile_id.
    agent_profiles?: { id: string; name: string; prompt_key: string } | null;
  } | null;
  // prompt_key distingue a persona da IA: 'valeria_inbound' (receptiva) vs 'valeria_outbound' (ativa).
  agent_profiles?: { id: string; name: string; prompt_key?: string } | null;
  // Persona EFETIVA da última resposta da IA (denormalizada pelo backend a cada turno).
  // Fonte de verdade do display — reflete a persona que realmente rodou, não o pin estático.
  // NULL quando a IA ainda não respondeu (cai no fallback do pin/canal).
  agent_persona?: string | null;
  // Direção derivada da ÚLTIMA mensagem (RPC get_last_messages): "inbound" = lead falou
  // por último; "outbound" = IA/vendedor/disparo. Fallback de direção quando a persona
  // não resolve. NULL quando não há mensagens ou provider sem info de role (Evolution).
  last_message_direction?: "inbound" | "outbound" | null;
}

export interface LeadBroadcastEntry {
  id: string;
  broadcast_id: string;
  broadcast_name: string;
  broadcast_status: string;
  message_status: string; // pending | sent | delivered | failed
  sent_at: string | null;
  first_replied_at: string | null;
}

export interface SpamConflict {
  lead_id: string;
  lead_name: string | null;
  lead_phone: string;
  last_broadcast_id: string;
  last_broadcast_name: string;
  last_sent_at: string;
}

// ─── Campaigns ────────────────────────────────────────────────────────────────

export type CampaignNodeType = "trigger" | "send" | "send_text" | "wait" | "condition" | "action" | "end";

export interface CampaignNode {
  id: string;
  campaign_id: string;
  type: CampaignNodeType;
  config: Record<string, unknown>;
  position_x: number;
  position_y: number;
  next_node_id: string | null;
  yes_node_id: string | null;
  no_node_id: string | null;
  created_at: string;
}

export interface Campaign {
  id: string;
  name: string;
  description: string | null;
  status: "draft" | "active" | "paused" | "archived";
  priority?: number;
  frequency_cap?: number;
  channel_id: string | null;
  send_start_hour?: number;
  send_end_hour?: number;
  skip_weekends?: boolean;
  env_tag: string;
  start_date: string | null;
  created_at: string;
  updated_at: string;
  nodes?: CampaignNode[];
  /** Contagem agregada de nós (rota de LISTAGEM via embed campaign_nodes(count)) —
   *  o detalhe embute `nodes` completos; use campaignNodeCount() para exibir. */
  nodes_count?: number;
}

export interface CampaignEnrollment {
  id: string;
  campaign_id: string;
  lead_id: string;
  deal_id: string | null;
  status: "active" | "paused" | "completed" | "failed" | "removed" | "cancelled";
  current_node_id: string | null;
  next_execute_at: string | null;
  enrolled_at: string;
  completed_at: string | null;
  paused_at: string | null;
  env_tag: string;
  retry_count?: number;
  last_error?: string | null;
  leads?: {
    id: string;
    name: string | null;
    phone: string;
    company: string | null;
    stage: string | null;
  } | null;
  current_node?: {
    id: string;
    type: string;
    config: Record<string, unknown>;
  } | null;
  campaigns?: { id: string; name: string; status: string; created_at: string } | null;
}

/**
 * Linha de `sale_items` (20260818_bling_integration.sql) — item de um pedido
 * lançado no Bling, gravado no CRM na mesma transação da venda.
 */
export interface SaleItem {
  id: string;
  sale_id: string;
  bling_product_id: number | null;
  codigo: string | null;
  descricao: string;
  quantidade: number;
  valor_unitario: number;
  desconto_percentual: number;
  total: number;
  ordem: number;
}

export interface Sale {
  id: string;
  lead_id: string;
  sold_at: string;
  value: number;
  product: string;
  sold_by: string | null;
  deal_id: string | null;
  conversation_id: string | null;
  notes: string | null;
  created_at: string;
  // Projeção do pedido no Bling (20260818_bling_integration.sql). Opcionais
  // porque vendas anteriores à integração não têm nada disso preenchido.
  bling_order_id?: number | null;
  bling_order_number?: number | null;
  bling_situacao_id?: number | null;
  bling_situacao_nome?: string | null;
  // Slug da conta Bling que recebeu o pedido (20260913_bling_multi_conta.sql).
  // Null nas vendas fora do Bling, mesma regra de bling_order_id. Usado por
  // accountLabel (sale-display.ts) para o rotulo de conta no deep link.
  bling_account?: string | null;
  origin?: "crm" | "bling" | "manual";
  // S3a (20261205_s3a_degustacao.sql): kit = tem um kit degustação; pedido = tem itens e nenhum
  // é kit; null = não classificada (manual antiga, sem item). Fonte: itens (gatilho) ou vendedor.
  tipo?: "kit" | "pedido" | null;
  tipo_fonte?: "itens" | "vendedor" | null;
  status?: "registrada" | "cancelada" | "pendente_bling";
  payment_method_id?: number | null;
  payment_terms?: string | null;
  // Frete do pedido (20261013_sales_freight.sql), para a edicao nascer com ele
  // e o PUT no Bling nao apagar o frete. `value` ja inclui o frete. Opcionais
  // porque rotas antigas/selects parciais nao trazem as colunas.
  freight?: number | null;
  freight_mode?: number | null;
  // Divergencia entre o que o CRM guarda e o que o Bling aceitou, quando uma
  // edicao foi salva so no CRM porque o Bling recusou (20260821_sales_divergencia_bling.sql).
  bling_divergent?: boolean | null;
  bling_divergence?: {
    fields: string[];
    bling: Record<string, unknown>;
    crm: Record<string, unknown>;
    at: string;
  } | null;
  leads?: { id: string; name: string | null; phone: string; company: string | null } | null;
  deals?: { id: string; title: string } | null;
  /** Itens do pedido, quando a rota que devolveu a venda os embute. Ausente
   *  (não `[]`) em rotas que não fazem esse select — ver `linesFromSaleItems`. */
  sale_items?: SaleItem[];
}

export interface TeamUser {
  id: string;
  email: string;
  name: string;
}

/** Uma conversa com mensagem(ns) do cliente que casaram a busca por conteúdo. */
export interface MessageSearchResult {
  conversation_id: string;
  message_id: string;
  snippet: string;
  match_created_at: string;
  match_count: number;
  lead_name: string | null;
  lead_phone: string | null;
  channel_id: string;
  channel_name: string | null;
  /** Quem enviou a mensagem que casou: "user" (cliente), "seller" (vendedor) ou "agent" (IA). */
  sent_by: string | null;
}

export interface LeadSearchResult {
  id: string;
  name: string | null;
  company: string | null;
  phone: string;
  status: string;
  stage: string;
  nome_fantasia: string | null;
  cnpj: string | null;
  created_at: string;
  total_count: number;
}

export interface DealSearchResult {
  id: string;
  title: string;
  value: number;
  pipeline_id: string | null;
  pipeline_name: string | null;
  stage_id: string | null;
  stage_label: string | null;
  lead_id: string;
  lead_name: string | null;
  lead_phone: string;
  created_at: string;
  total_count: number;
}

export interface SaleSearchResult {
  id: string;
  product: string;
  value: number;
  sold_at: string;
  notes: string | null;
  lead_id: string;
  lead_name: string | null;
  lead_phone: string;
  deal_id: string | null;
  deal_title: string | null;
  total_count: number;
  /** D7: vêm da `search_sales` nova; ausentes na função antiga. */
  status?: string | null;
  freight?: number | string | null;
}

export interface ConversationSearchResult {
  conversation_id: string;
  message_id: string;
  snippet: string;
  match_created_at: string;
  match_count: number;
  lead_id: string | null;
  lead_name: string | null;
  lead_phone: string | null;
  channel_id: string | null;
  channel_name: string | null;
  /** Nullable: `messages.sent_by` tem DEFAULT 'agent' mas aceita NULL (002_crm_enrichment.sql).
   *  Mesma nullability de `MessageSearchResult.sent_by`, que vem do mesmo RPC. */
  sent_by: string | null;
  total_count: number;
}

/**
 * Linha de `quote_items` (20260825_quotes.sql) — item de uma proposta comercial
 * do Bling, gravado no CRM junto com o orçamento.
 *
 * Difere de `SaleItem` em `unidade`: a proposta comercial exige o campo no item,
 * então ele é guardado aqui e volta preenchido na edição (`linesFromQuoteItems`).
 */
export interface QuoteItem {
  id: string;
  quote_id: string;
  bling_product_id: number | null;
  codigo: string | null;
  descricao: string;
  unidade: string | null;
  quantidade: number;
  valor_unitario: number;
  desconto_percentual: number;
  total: number;
  ordem: number;
}

/**
 * Orçamento (`quotes`, 20260825_quotes.sql) — a proposta comercial do Bling
 * projetada no CRM.
 */
export interface Quote {
  id: string;
  lead_id: string;
  deal_id: string | null;
  conversation_id: string | null;
  /** E-mail do vendedor. É a base do escopo por vendedor — sem a exceção de
   *  `origin='bling'` que `sales` tem, porque não existe orçamento importado. */
  created_by: string | null;
  quoted_at: string;
  /** Situação nossa, não a do Bling — o mapeamento para `bling_situacao` está
   *  na §3 da spec do orçamento. */
  status: "rascunho" | "enviado" | "aprovado" | "nao_aprovado" | "convertido" | "cancelado";
  /** O POST da proposta devolve só o `id`; o `numero` (que vai no PDF) exige um
   *  GET seguinte, que é best-effort — daí os dois serem nulos. */
  bling_proposal_id: number | null;
  bling_proposal_number: number | null;
  bling_contact_id: number | null;
  /** Espelho da última situação enviada ao Bling. */
  bling_situacao: string | null;
  subtotal: number;
  /** SEMPRE em reais — é o que entrou no total e foi para o ERP. */
  discount_value: number;
  /** Unidade e número que o vendedor digitou, guardados para a edição reexibir
   *  "10%" no campo onde ele digitou 10, em vez do valor já convertido. */
  discount_unit: "REAL" | "PERCENTUAL";
  discount_input: number;
  freight: number;
  /** 0 CIF · 1 FOB · 2 Terceiros · 3 Próprio remetente · 4 Próprio destinatário · 9 Sem transporte. */
  freight_mode: number | null;
  total: number;
  payment_method_id: number | null;
  /** "30/60/90" — o mesmo formato que `parseTerms` lê. */
  payment_terms: string | null;
  /** Sai no PDF e no Bling. */
  notes: string | null;
  /** Só no Bling — nunca entra no PDF que o cliente recebe. */
  internal_notes: string | null;
  /** Preenchidos na conversão em venda; depois disso o orçamento não é editável. */
  sale_id: string | null;
  converted_at: string | null;
  created_at: string;
  updated_at: string;
  leads?: { id: string; name: string | null; phone: string; company: string | null } | null;
  deals?: { id: string; title: string } | null;
  /** Itens, quando a rota que devolveu o orçamento os embute. Ausente (não `[]`)
   *  em rotas que não fazem esse select — ver `linesFromQuoteItems`. */
  quote_items?: QuoteItem[];
}
