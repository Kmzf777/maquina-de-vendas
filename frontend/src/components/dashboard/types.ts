// Contratos das 4 rotas do dashboard principal (/api/dashboard/*).
// Fonte: spec docs/superpowers/specs/2026-07-12-fix-main-dashboard.md.
// Estes tipos espelham EXATAMENTE o JSON das rotas — não renomear campos aqui.

/** GET /api/dashboard/kpis?start=YYYY-MM-DD&end=YYYY-MM-DD */
export interface DashboardKpis {
  leads_new: number;
  leads_prev: number;
  leads_trend_pct: number | null;
  active_with_ai: number;
  active_awaiting_lead: number;
  conversations_attended: number;
  handoffs: number;
  /** 0..1 */
  qualification_rate: number;
  sla_median_minutes: number | null;
  sla_p95_minutes: number | null;
  sla_samples: number;
  cost_per_handoff_usd: number | null;
  cost_per_atendimento_usd: number | null;
  /** b67f1c6b: "Todos os contatos" (leads.created_at); null se a RPC ainda não tem a coluna */
  contacts_new: number | null;
  /** F8: repasse → 1ª mensagem humana em tempo corrido (minutos); null se a RPC é antiga ou não há amostra */
  sla_corrido_median_minutes: number | null;
  sla_corrido_p90_minutes: number | null;
  sla_corrido_samples: number;
  /** F8: 0..1 — repasses sem mensagem humana nas primeiras 24 h (só os que já têm 24 h) */
  no_contact_24h_rate: number | null;
  handoffs_24h_base: number;
  handoffs_sem_contato_24h: number;
  /** F8 (decisão 22): qualificados pela regra da política */
  qualified_politica: number | null;
  qualified_politica_rate: number | null;
  /** F8 (decisão 22): repasses marcados "pediu humano" */
  handoffs_pediu_humano: number | null;
}

/** GET /api/dashboard/conversion?start&end */
export interface DashboardConversion {
  leads_total: number;
  with_handoff: number;
  won: number;
  /** 0..1 — handoffs sobre o total de leads da coorte */
  handoff_rate: number;
  /** 0..1 — ganhos sobre o total de leads da coorte */
  win_rate: number;
  /** F8 (decisão 22): os três estados; null enquanto a RPC for a antiga */
  qualified_politica: number | null;
  pediu_humano: number | null;
  /** leads da coorte com venda real (Bling ou CRM) depois da entrada */
  bought: number | null;
  bought_value: number | null;
  bought_rate: number | null;
}

/** GET /api/dashboard/outbound?start&end */
export interface DashboardOutbound {
  sent: number;
  delivered: number;
  replied: number;
  /** 0..1 — entregues sobre enviados */
  delivery_rate: number;
  /** 0..1 — respostas sobre enviados */
  reply_rate: number;
}

export interface DashboardFollowupByType {
  job_type: string;
  scheduled: number;
  sent: number;
}

/** GET /api/dashboard/followups (ignora período) */
export interface DashboardFollowups {
  scheduled_today: number;
  sent_today: number;
  overdue_pending: number;
  by_type: DashboardFollowupByType[];
  returns_pending: number;
  /** ISO 8601 ou null */
  next_return_at: string | null;
}
