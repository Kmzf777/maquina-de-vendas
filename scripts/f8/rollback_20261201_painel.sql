-- scripts/f8/rollback_20261201_painel.sql
--
-- Desfaz supabase/migrations/20261201_f8_painel.sql: volta fn_lead_b2b, dashboard_kpis,
-- dashboard_funnel_conversion e analytics.vw_funil_mes ao que estava em produção em 30/11/2026
-- (definições lidas com pg_get_functiondef / pg_get_viewdef naquele dia).
--
-- Rodar ANTES de voltar o frontend, ou junto: o frontend novo aceita a RPC antiga (as colunas
-- novas viram "—"), então a ordem não quebra a tela.
-- Depois: recarregar o cache do PostgREST com SIGUSR1.

-- DONO: rodar como supabase_admin (dono da view). As funções voltam com o postgres de dono.

BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL ROLE postgres;

-- 1. fn_lead_b2b (definição de 20261022b_segmento.sql)
CREATE OR REPLACE FUNCTION public.fn_lead_b2b(p_lead uuid)
RETURNS boolean
LANGUAGE sql STABLE
SET search_path = public
AS $$
  SELECT
    EXISTS (
      SELECT 1 FROM leads l
       WHERE l.id = p_lead AND l.segmento IN ('atacado', 'private_label')
    )
    OR EXISTS (
      SELECT 1 FROM deals d
        JOIN pipelines p ON p.id = d.pipeline_id
       WHERE d.lead_id = p_lead
         AND p.name ~* '(atacado|private label)'
    )
    OR EXISTS (
      SELECT 1 FROM lead_bling_contacts lbc
        JOIN bling_contacts bc ON bc.account = lbc.account AND bc.id = lbc.bling_contact_id
       WHERE lbc.lead_id = p_lead
         AND length(bc.doc_digits) = 14
    )
    OR EXISTS (
      SELECT 1 FROM leads l
        JOIN bling_contacts bc ON bc.account = 'default' AND bc.id = l.bling_contact_id
       WHERE l.id = p_lead
         AND length(bc.doc_digits) = 14
    );
$$;

-- 2. As duas RPCs perdem colunas: DROP + CREATE.
DROP FUNCTION IF EXISTS public.dashboard_kpis(date, date, text);
CREATE OR REPLACE FUNCTION public.dashboard_kpis(p_start date, p_end date, p_tz text DEFAULT 'America/Sao_Paulo'::text)
 RETURNS TABLE(leads_new bigint, leads_prev bigint, active_with_ai bigint, active_awaiting_lead bigint, conversations_attended bigint, handoffs bigint, qualification_rate numeric, sla_median_minutes numeric, sla_p95_minutes numeric, sla_samples bigint, cost_per_handoff_usd numeric, cost_per_atendimento_usd numeric, contacts_new bigint)
 LANGUAGE sql
 STABLE SECURITY DEFINER
 SET search_path TO 'public'
AS $function$
  WITH bounds AS (
    SELECT (p_start::timestamp AT TIME ZONE p_tz) AS s,
           (p_end::timestamp   AT TIME ZONE p_tz) AS e
  ),
  prev_bounds AS (
    SELECT s - (e - s) AS ps, s AS pe FROM bounds
  ),
  -- b67f1c6b (D1): lead de marketing = 1ª `entrada` do lead, sem importados e sem quem já
  -- era cliente. Reentrada não conta de novo: vale só a 1ª entrada de cada lead.
  first_entrada AS (
    SELECT e.lead_id, min(e.occurred_at) AS em
    FROM lead_events e
    JOIN leads l ON l.id = e.lead_id
    WHERE e.event_type = 'entrada'
      AND l.origem_cadastro NOT IN ('bling_import','reativacao_import')
      AND COALESCE(l.ja_era_cliente, false) = false
    GROUP BY e.lead_id
  ),
  new_leads AS (
    SELECT count(*) AS n FROM first_entrada, bounds
    WHERE em >= bounds.s AND em < bounds.e
  ),
  prev_leads AS (
    SELECT count(*) AS n FROM first_entrada, prev_bounds
    WHERE em >= prev_bounds.ps AND em < prev_bounds.pe
  ),
  -- "Todos os contatos": a contagem antiga de leads_new (leads.created_at no período)
  new_contacts AS (
    SELECT count(*) AS n FROM leads, bounds
    WHERE created_at >= bounds.s AND created_at < bounds.e
  ),
  -- snapshot: leads em conversa ativa com a IA (msg do cliente nas ultimas 24h)
  ai_active AS (
    SELECT l.id,
           (SELECT m.role FROM messages m
             JOIN conversations c2 ON c2.id = m.conversation_id
            WHERE c2.lead_id = l.id AND m.role IN ('user','assistant')
            ORDER BY m.created_at DESC LIMIT 1) AS last_role
    FROM leads l
    WHERE l.ai_enabled = true
      AND COALESCE(l.opt_out, false) = false
      AND COALESCE(l.stage, '') <> 'perdido'
      AND EXISTS (
        SELECT 1 FROM conversations c
        JOIN messages m ON m.conversation_id = c.id
        WHERE c.lead_id = l.id AND m.role = 'user'
          AND m.created_at > now() - interval '24 hours'
      )
  ),
  attended AS (
    SELECT m.conversation_id
    FROM messages m, bounds
    WHERE m.created_at >= bounds.s AND m.created_at < bounds.e
    GROUP BY m.conversation_id
    HAVING bool_or(m.role = 'user')
       AND bool_or(m.role = 'assistant' AND m.sent_by = 'agent')
  ),
  -- D3: um handoff por lead, no instante do 1º repasse, quando ele cai no período
  handoff_msgs AS (
    SELECT r.lead_id, r.repasse_em AS created_at
    FROM vw_repasse_resposta r, bounds
    WHERE r.repasse_em >= bounds.s AND r.repasse_em < bounds.e
  ),
  -- b67f1c6b (D2): leads distintos com o evento `qualificado` no período ...
  qualified AS (
    SELECT DISTINCT e.lead_id
    FROM lead_events e, bounds
    WHERE e.event_type = 'qualificado'
      AND e.occurred_at >= bounds.s AND e.occurred_at < bounds.e
  ),
  -- ... ÷ leads atendidos no período: mensagem do lead respondida pela IA ou pelo bot de botões
  attended_leads AS (
    SELECT DISTINCT c.lead_id
    FROM messages m
    JOIN conversations c ON c.id = m.conversation_id, bounds
    WHERE m.created_at >= bounds.s AND m.created_at < bounds.e
      AND c.lead_id IS NOT NULL
    GROUP BY m.conversation_id, c.lead_id
    HAVING bool_or(m.role = 'user')
       AND bool_or(m.role = 'assistant' AND m.sent_by IN ('agent','valeria_botoes'))
  ),
  -- D4: 1ª resposta seller em qualquer conversa do lead, minutos no horário do vendedor
  sla AS (
    SELECT r.minutos_uteis * 60.0 AS busy_secs
    FROM vw_repasse_resposta r, bounds
    WHERE r.repasse_em >= bounds.s AND r.repasse_em < bounds.e
      AND r.respondeu
  ),
  ia_cost AS (
    SELECT COALESCE(sum(total_cost), 0) AS total,
           COALESCE(sum(total_cost) FILTER (WHERE call_type LIKE 'response%'), 0) AS resp_cost,
           count(DISTINCT lead_id) FILTER (WHERE call_type LIKE 'response%') AS atendidos
    FROM token_usage, bounds
    WHERE created_at >= bounds.s AND created_at < bounds.e
  )
  SELECT
    (SELECT n FROM new_leads),
    (SELECT n FROM prev_leads),
    (SELECT count(*) FROM ai_active),
    (SELECT count(*) FROM ai_active WHERE last_role = 'assistant'),
    (SELECT count(*) FROM attended),
    (SELECT count(*) FROM handoff_msgs),
    CASE WHEN (SELECT count(*) FROM attended_leads) > 0
         THEN round((SELECT count(*) FROM qualified)::numeric
                    / (SELECT count(*) FROM attended_leads), 4)
         ELSE 0 END,
    (SELECT round((percentile_cont(0.5) WITHIN GROUP (ORDER BY busy_secs) / 60.0)::numeric, 1) FROM sla),
    (SELECT round((percentile_cont(0.95) WITHIN GROUP (ORDER BY busy_secs) / 60.0)::numeric, 1) FROM sla),
    (SELECT count(*) FROM sla),
    CASE WHEN (SELECT count(*) FROM handoff_msgs) > 0
         THEN round((SELECT total FROM ia_cost) / (SELECT count(*) FROM handoff_msgs), 4)
         ELSE NULL END,
    CASE WHEN (SELECT atendidos FROM ia_cost) > 0
         THEN round((SELECT resp_cost FROM ia_cost) / (SELECT atendidos FROM ia_cost), 4)
         ELSE NULL END,
    (SELECT n FROM new_contacts);
$function$;

DROP FUNCTION IF EXISTS public.dashboard_funnel_conversion(date, date, text);
CREATE OR REPLACE FUNCTION public.dashboard_funnel_conversion(p_start date, p_end date, p_tz text DEFAULT 'America/Sao_Paulo'::text)
 RETURNS TABLE(leads_total bigint, with_handoff bigint, won bigint)
 LANGUAGE sql
 STABLE SECURITY DEFINER
 SET search_path TO 'public'
AS $function$
  WITH bounds AS (
    SELECT (p_start::timestamp AT TIME ZONE p_tz) AS s,
           (p_end::timestamp   AT TIME ZONE p_tz) AS e
  ),
  -- b67f1c6b (D1): mesmo conjunto de leads_new em dashboard_kpis
  cohort AS (
    SELECT e.lead_id AS id
    FROM lead_events e
    JOIN leads l ON l.id = e.lead_id, bounds
    WHERE e.event_type = 'entrada'
      AND l.origem_cadastro NOT IN ('bling_import','reativacao_import')
      AND COALESCE(l.ja_era_cliente, false) = false
    GROUP BY e.lead_id, bounds.s, bounds.e
    HAVING min(e.occurred_at) >= bounds.s AND min(e.occurred_at) < bounds.e
  )
  SELECT
    (SELECT count(*) FROM cohort),
    (SELECT count(*) FROM cohort co WHERE EXISTS (
       SELECT 1 FROM conversations c
       JOIN messages m ON m.conversation_id = c.id
       WHERE c.lead_id = co.id AND m.role = 'system'
         AND m.content LIKE '[encaminhar\_humano] Lead encaminhado%')),
    (SELECT count(*) FROM cohort co WHERE EXISTS (
       SELECT 1 FROM deals d
       JOIN pipeline_stages ps ON ps.id = d.stage_id
       WHERE d.lead_id = co.id AND ps.key = 'fechado_ganho'));
$function$;

-- 3. A view perde as duas colunas do fim: CREATE OR REPLACE não remove coluna, então DROP + CREATE.
--    A view é do supabase_admin: volta ao papel de quem conectou.
RESET ROLE;
DROP VIEW IF EXISTS analytics.vw_funil_mes;
CREATE VIEW analytics.vw_funil_mes WITH (security_invoker = true) AS
WITH v AS (
         SELECT f.lead_id,
            bool_or(f.tem_deal) AS com_deal,
            sum(f.receita) AS receita
           FROM analytics.fct_vendas f
          WHERE NOT f.cancelada AND f.dentro_janela_atribuicao
          GROUP BY f.lead_id
        )
 SELECT date_trunc('month'::text, l.entrada_data::timestamp with time zone)::date AS mes,
    l.b2b,
    count(*)::integer AS leads_marketing,
    count(*) FILTER (WHERE l.qualificado)::integer AS qualificados,
    count(*) FILTER (WHERE l.repassado)::integer AS repassados,
    count(*) FILTER (WHERE v.com_deal)::integer AS com_venda,
    count(v.lead_id)::integer AS com_venda_qualquer,
    COALESCE(sum(v.receita), 0::numeric) AS receita,
    round(100.0 * count(*) FILTER (WHERE l.qualificado)::numeric / NULLIF(count(*), 0)::numeric, 1) AS taxa_qualificacao_pct,
    round(100.0 * count(*) FILTER (WHERE l.repassado)::numeric / NULLIF(count(*), 0)::numeric, 1) AS taxa_repasse_pct,
    round(100.0 * count(*) FILTER (WHERE v.com_deal AND l.repassado)::numeric / NULLIF(count(*) FILTER (WHERE l.repassado), 0)::numeric, 1) AS taxa_venda_sobre_repasse_pct,
    round(100.0 * count(*) FILTER (WHERE v.com_deal)::numeric / NULLIF(count(*), 0)::numeric, 1) AS taxa_venda_sobre_lead_pct
   FROM analytics.vw_leads l
     LEFT JOIN v ON v.lead_id = l.lead_id
  WHERE l.eh_lead_marketing
  GROUP BY (date_trunc('month'::text, l.entrada_data::timestamp with time zone)::date), l.b2b;

COMMENT ON VIEW analytics.vw_funil_mes IS 'Funil por coorte: mês da entrada x B2B/B2C, só leads de marketing (D1). Conta quantos desses leads foram qualificados (D2), repassados ao closer (D3) e compraram dentro da janela D10. com_venda segue D7 (só venda ligada a card/deal conta na conversão do funil); com_venda_qualquer inclui vendas sem deal (ex.: pedidos do Bling). receita = receita sem frete das vendas na janela, com ou sem deal. Taxas em %. Meses recentes ainda estão amadurecendo.';

-- 4. Grants
GRANT EXECUTE ON FUNCTION public.dashboard_kpis(date, date, text) TO anon, authenticated, service_role;
GRANT EXECUTE ON FUNCTION public.dashboard_funnel_conversion(date, date, text) TO anon, authenticated, service_role;
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'consulta_ro') THEN
    GRANT EXECUTE ON FUNCTION public.dashboard_kpis(date, date, text) TO consulta_ro;
    GRANT EXECUTE ON FUNCTION public.dashboard_funnel_conversion(date, date, text) TO consulta_ro;
    GRANT SELECT ON analytics.vw_funil_mes TO consulta_ro;
  END IF;
END $$;

COMMIT;
