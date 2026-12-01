-- supabase/migrations/20261201_f8_painel.sql
--
-- Frente F8 (30/11/2026) — "medição que não engana". Decisões 22, 46 e a da view do funil.
-- Diagnóstico: Canastra-Content-Creator/relatorios/crm-investigacao-2026-11-30/F8-kanban-metricas-higiene.md
--
-- O que estava errado na tela (novembro/2026, conferido por consulta independente):
--   "SLA humano 14 min"            → só o relógio do vendedor (10h–16h, seg–sex) e só quem foi
--                                    respondido. Em tempo corrido: mediana 9,2 h; 15% sem contato.
--   "Taxa de qualificação 34,6%"   → 272 de 272 "qualificados" são repasse: é a taxa de repasse.
--   "Conversas atendidas 62"       → só `sent_by='agent'`; com os botões são 787.
--   "Ganho 1" (out: 0)             → lê a coluna do Kanban; 12 e 17 leads dessas coortes compraram.
--   Funil B2B de out–nov           → o repasse dos botões não grava `leads.segmento`, e o lead caía
--                                    em "não B2B" (67 repasses na view, 279 reais em novembro).
--
-- O que muda:
--   1. fn_lead_b2b: onde `leads.segmento` é nulo, vale o ramo clicado nos botões
--      (`conversations.flow_state->>'ramo'`). Segmento gravado continua mandando.
--   2. dashboard_kpis: colunas NOVAS NO FIM (tempo corrido até o 1º contato, % sem contato em
--      24 h, qualificados pela regra da decisão 22, "pediu humano", leads atendidos).
--      `conversations_attended` passa a contar o fluxo de botões e `qualification_rate`
--      passa a ser repasses ÷ atendidos (era evento `qualificado` ÷ atendidos; ver o comentário
--      no SELECT). As 13 colunas de antes continuam na mesma ordem.
--   3. dashboard_funnel_conversion: colunas novas no fim — qualificados (regra 22), pediu humano,
--      compraram (venda real, Bling ou CRM, depois da entrada) e o valor.
--   4. analytics.vw_funil_mes: colunas novas no fim — qualificados_politica e pediram_humano.
--      "Comprou" já existe: `com_venda_qualquer`.
--
-- Contrato com a F2 (ela grava, a F8 lê):
--   qualificado (decisão 22) = lead_events.event_type='repasse'     com metadata.qualificado_regra=true
--   (a F2 grava a regra no PRÓPRIO evento de repasse, para não brigar com o dedupe do evento
--    `qualificado` antigo, que continua existindo com critério repasse/score. A chave só existe em
--    repasse dos botões feito depois do deploy da F2; repasse da IA e os antigos ficam NULL.)
--   pediu humano             = lead_events.event_type='repasse'     com metadata.pediu_humano=true
-- Enquanto a F2 não subir, as duas contagens ficam em 0 e a tela mostra "sem dado ainda".
--
-- DONO (igual à 20261022e): em produção as views `analytics.*` são de supabase_admin e
-- CREATE OR REPLACE VIEW exige o dono. APLICAR COMO supabase_admin (psql -U supabase_admin),
-- não como postgres: como postgres a parte 5 falha e a transação inteira é desfeita.
-- As três funções são do postgres, e duas são SECURITY DEFINER: para não passarem a rodar como
-- superusuário, as partes 1 a 4 rodam com SET LOCAL ROLE postgres; a parte 5 volta ao papel
-- de quem conectou.
--
-- NAO E APLICADA PELO DEPLOY. Aplicar à mão ANTES do push do frontend, pelo psql do supabase_db.
-- Reexecutar é seguro. Depois: recarregar o cache do PostgREST com SIGUSR1.
-- Desfazer: scripts/f8/rollback_20261201_painel.sql.

BEGIN;
SET LOCAL lock_timeout = '5s';

-- Partes 1 a 4: funções, com o postgres de dono (ver DONO no cabeçalho).
SET LOCAL ROLE postgres;

-- ── 1. fn_lead_b2b: segmento gravado ou, na falta, o ramo clicado ─────────────────────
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
      -- F8: repasse dos botões sem segmento gravado. O ramo que o lead tocou fica em
      -- conversations.flow_state. Só vale enquanto leads.segmento for nulo.
      SELECT 1 FROM leads l
        JOIN conversations c ON c.lead_id = l.id
       WHERE l.id = p_lead
         AND l.segmento IS NULL
         AND c.flow_state->>'ramo' IN ('atacado', 'private_label')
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

COMMENT ON FUNCTION public.fn_lead_b2b(uuid) IS
  'D9 (b67f1c6b + F8): segmento atacado/private_label; OU, sem segmento gravado, ramo atacado/private_label '
  'clicado nos botões (conversations.flow_state); OU deal em funil Atacado/Private Label; OU contato Bling com CNPJ.';

-- ── 2. dashboard_kpis ─────────────────────────────────────────────────────────────────
-- O tipo de retorno muda (colunas novas no fim): DROP + CREATE, com os grants de hoje.
DROP FUNCTION IF EXISTS public.dashboard_kpis(date, date, text);

CREATE FUNCTION public.dashboard_kpis(
  p_start date,
  p_end   date,
  p_tz    text DEFAULT 'America/Sao_Paulo'
)
RETURNS TABLE (
  leads_new bigint, leads_prev bigint, active_with_ai bigint, active_awaiting_lead bigint,
  conversations_attended bigint, handoffs bigint, qualification_rate numeric,
  sla_median_minutes numeric, sla_p95_minutes numeric, sla_samples bigint,
  cost_per_handoff_usd numeric, cost_per_atendimento_usd numeric, contacts_new bigint,
  -- ── F8: sempre no fim ──
  sla_corrido_median_minutes numeric,   -- repasse → 1ª mensagem humana, relógio de parede
  sla_corrido_p90_minutes numeric,
  sla_corrido_samples bigint,
  handoffs_24h_base bigint,             -- repasses do período que já têm 24 h de idade
  handoffs_sem_contato_24h bigint,      -- desses, sem mensagem humana nas primeiras 24 h
  attended_leads bigint,                -- denominador das taxas (lead respondido por IA ou botões)
  qualified_politica bigint,            -- decisão 22: repasse com metadata.qualificado_regra = true
  handoffs_pediu_humano bigint          -- decisão 22: repasse marcado pediu_humano
)
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = public
AS $$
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
  -- F8: conversa atendida = o lead falou e a IA OU o fluxo de botões respondeu. Antes só
  -- `agent` contava, e novembro/2026 mostrava 62 conversas quando eram 787.
  attended AS (
    SELECT m.conversation_id
    FROM messages m, bounds
    WHERE m.created_at >= bounds.s AND m.created_at < bounds.e
    GROUP BY m.conversation_id
    HAVING bool_or(m.role = 'user')
       AND bool_or(m.role = 'assistant' AND m.sent_by IN ('agent','valeria_botoes'))
  ),
  -- D3: um repasse por lead, no instante do 1º repasse, quando ele cai no período.
  -- Lido UMA vez (a view é cara) e reaproveitado por handoffs, SLA útil e SLA corrido.
  rep AS (
    SELECT r.lead_id, r.repasse_em, r.primeira_resposta_em, r.minutos_uteis, r.respondeu,
           r.fora_do_crm
    FROM vw_repasse_resposta r, bounds
    WHERE r.repasse_em >= bounds.s AND r.repasse_em < bounds.e
  ),
  -- F8 (decisão 22): qualificado DE VERDADE, pela regra da política (a F2 grava o critério).
  qualified_pol AS (
    SELECT DISTINCT e.lead_id
    FROM lead_events e, bounds
    WHERE e.event_type = 'repasse'
      AND e.metadata->>'qualificado_regra' = 'true'
      AND e.occurred_at >= bounds.s AND e.occurred_at < bounds.e
  ),
  -- F8 (decisão 22): quem pediu humano passa sempre, mas é contado à parte.
  pediu_humano AS (
    SELECT DISTINCT e.lead_id
    FROM lead_events e, bounds
    WHERE e.event_type = 'repasse'
      AND e.metadata->>'pediu_humano' = 'true'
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
    SELECT rep.minutos_uteis * 60.0 AS busy_secs
    FROM rep
    WHERE rep.respondeu
  ),
  -- F8 (decisão 46): o mesmo intervalo no relógio de parede, que é o que o lead sente.
  -- Fora quem atende fora do CRM (Arthur): a mensagem dele não passa por aqui.
  sla_corrido AS (
    SELECT GREATEST(extract(epoch FROM rep.primeira_resposta_em - rep.repasse_em), 0) / 60.0 AS mins
    FROM rep
    WHERE rep.primeira_resposta_em IS NOT NULL AND NOT rep.fora_do_crm
  ),
  -- Só repasse que já completou 24 h entra na base: o de 2 h atrás ainda não "falhou".
  rep_24h AS (
    SELECT (rep.primeira_resposta_em IS NULL
            OR rep.primeira_resposta_em > rep.repasse_em + interval '24 hours') AS sem_contato
    FROM rep
    WHERE NOT rep.fora_do_crm AND rep.repasse_em <= now() - interval '24 hours'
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
    (SELECT count(*) FROM rep),
    CASE WHEN (SELECT count(*) FROM attended_leads) > 0
         -- F8: `qualification_rate` é a TAXA DE REPASSE e conta o próprio repasse (`rep`).
         -- Até aqui contava o evento `qualificado` antigo, que em nov/2026 era repasse em
         -- 272 de 272 casos. Com a F2 (VALERIA_QUALIFICADO_PELA_REGRA) esse evento deixa de
         -- ser gravado para quem não fecha a regra, e o cartão cairia sem o repasse ter caído.
         THEN round((SELECT count(*) FROM rep)::numeric
                    / (SELECT count(*) FROM attended_leads), 4)
         ELSE 0 END,
    (SELECT round((percentile_cont(0.5) WITHIN GROUP (ORDER BY busy_secs) / 60.0)::numeric, 1) FROM sla),
    (SELECT round((percentile_cont(0.95) WITHIN GROUP (ORDER BY busy_secs) / 60.0)::numeric, 1) FROM sla),
    (SELECT count(*) FROM sla),
    CASE WHEN (SELECT count(*) FROM rep) > 0
         THEN round((SELECT total FROM ia_cost) / (SELECT count(*) FROM rep), 4)
         ELSE NULL END,
    CASE WHEN (SELECT atendidos FROM ia_cost) > 0
         THEN round((SELECT resp_cost FROM ia_cost) / (SELECT atendidos FROM ia_cost), 4)
         ELSE NULL END,
    (SELECT n FROM new_contacts),
    -- ── F8 ──
    (SELECT round((percentile_cont(0.5) WITHIN GROUP (ORDER BY mins))::numeric, 1) FROM sla_corrido),
    (SELECT round((percentile_cont(0.9) WITHIN GROUP (ORDER BY mins))::numeric, 1) FROM sla_corrido),
    (SELECT count(*) FROM sla_corrido),
    (SELECT count(*) FROM rep_24h),
    (SELECT count(*) FROM rep_24h WHERE sem_contato),
    (SELECT count(*) FROM attended_leads),
    (SELECT count(*) FROM qualified_pol),
    (SELECT count(*) FROM pediu_humano);
$$;

-- ── 3. dashboard_funnel_conversion ────────────────────────────────────────────────────
DROP FUNCTION IF EXISTS public.dashboard_funnel_conversion(date, date, text);

CREATE FUNCTION public.dashboard_funnel_conversion(
  p_start date,
  p_end   date,
  p_tz    text DEFAULT 'America/Sao_Paulo'
)
RETURNS TABLE (
  leads_total bigint, with_handoff bigint, won bigint,
  -- ── F8: sempre no fim ──
  qualified_politica bigint,   -- decisão 22
  pediu_humano bigint,         -- decisão 22
  bought bigint,               -- leads da coorte com venda válida depois da entrada
  bought_value numeric         -- soma dessas vendas (sales.value)
)
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = public
AS $$
  WITH bounds AS (
    SELECT (p_start::timestamp AT TIME ZONE p_tz) AS s,
           (p_end::timestamp   AT TIME ZONE p_tz) AS e
  ),
  -- b67f1c6b (D1): mesmo conjunto de leads_new em dashboard_kpis
  cohort AS (
    SELECT e.lead_id AS id, min(e.occurred_at) AS em
    FROM lead_events e
    JOIN leads l ON l.id = e.lead_id, bounds
    WHERE e.event_type = 'entrada'
      AND l.origem_cadastro NOT IN ('bling_import','reativacao_import')
      AND COALESCE(l.ja_era_cliente, false) = false
    GROUP BY e.lead_id, bounds.s, bounds.e
    HAVING min(e.occurred_at) >= bounds.s AND min(e.occurred_at) < bounds.e
  ),
  -- F8: "comprou" é venda de verdade (Bling ou CRM), não a coluna do Kanban. Em out/2026 a
  -- coluna dizia 0 e 17 leads da coorte tinham comprado.
  compras AS (
    SELECT co.id, sum(s.value) AS valor
    FROM cohort co
    JOIN sales s ON s.lead_id = co.id
    WHERE s.status IS DISTINCT FROM 'cancelada'
      AND s.sold_at >= co.em
    GROUP BY co.id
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
       WHERE d.lead_id = co.id AND ps.key = 'fechado_ganho')),
    (SELECT count(*) FROM cohort co WHERE EXISTS (
       SELECT 1 FROM lead_events q
       WHERE q.lead_id = co.id AND q.event_type = 'repasse'
         AND q.metadata->>'qualificado_regra' = 'true')),
    (SELECT count(*) FROM cohort co WHERE EXISTS (
       SELECT 1 FROM lead_events r
       WHERE r.lead_id = co.id AND r.event_type = 'repasse'
         AND r.metadata->>'pediu_humano' = 'true')),
    (SELECT count(*) FROM compras),
    (SELECT COALESCE(sum(valor), 0) FROM compras);
$$;

-- ── 4. Grants (os de hoje; consulta_ro quando existir) ───────────────────────────────
GRANT EXECUTE ON FUNCTION public.dashboard_kpis(date, date, text) TO anon, authenticated, service_role;
GRANT EXECUTE ON FUNCTION public.dashboard_funnel_conversion(date, date, text) TO anon, authenticated, service_role;
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'consulta_ro') THEN
    GRANT EXECUTE ON FUNCTION public.dashboard_kpis(date, date, text) TO consulta_ro;
    GRANT EXECUTE ON FUNCTION public.dashboard_funnel_conversion(date, date, text) TO consulta_ro;
  END IF;
END $$;

-- ── 5. analytics.vw_funil_mes: três estados ──────────────────────────────────────────
-- De volta ao papel de quem conectou (supabase_admin, dono da view).
RESET ROLE;

-- As 12 colunas de antes ficam como estão (definição lida de produção em 30/11/2026). No fim:
--   qualificados_politica  decisão 22 (repasse com metadata.qualificado_regra = true)
--   pediram_humano         decisão 22 (repasse com pediu_humano)
-- "Repassado" = `repassados`; "comprou" = `com_venda_qualquer` (venda real, com ou sem card).
-- O b2b vem de fn_lead_b2b, que agora lê o ramo clicado (item 1).
CREATE OR REPLACE VIEW analytics.vw_funil_mes WITH (security_invoker = true) AS
WITH v AS (
  SELECT f.lead_id,
         bool_or(f.tem_deal) AS com_deal,
         sum(f.receita) AS receita
    FROM analytics.fct_vendas f
   WHERE NOT f.cancelada AND f.dentro_janela_atribuicao
   GROUP BY f.lead_id
), qp AS (
  SELECT DISTINCT e.lead_id
    FROM public.lead_events e
   WHERE e.event_type = 'repasse' AND e.metadata->>'qualificado_regra' = 'true'
), ph AS (
  SELECT DISTINCT e.lead_id
    FROM public.lead_events e
   WHERE e.event_type = 'repasse' AND e.metadata->>'pediu_humano' = 'true'
)
SELECT date_trunc('month', l.entrada_data::timestamp with time zone)::date AS mes,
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
       round(100.0 * count(*) FILTER (WHERE v.com_deal)::numeric / NULLIF(count(*), 0)::numeric, 1) AS taxa_venda_sobre_lead_pct,
       -- ── F8: sempre no fim ──
       count(qp.lead_id)::integer AS qualificados_politica,
       count(ph.lead_id)::integer AS pediram_humano
  FROM analytics.vw_leads l
  LEFT JOIN v  ON v.lead_id  = l.lead_id
  LEFT JOIN qp ON qp.lead_id = l.lead_id
  LEFT JOIN ph ON ph.lead_id = l.lead_id
 WHERE l.eh_lead_marketing
 GROUP BY (date_trunc('month', l.entrada_data::timestamp with time zone)::date), l.b2b;

COMMENT ON VIEW analytics.vw_funil_mes IS
  'Funil por coorte: mês da entrada x B2B/B2C, só leads de marketing (D1). Três estados (decisão 22 do '
  'Rafael, 30/11/2026): repassados (chegou ao closer, D3), qualificados_politica (regra da política: tipo '
  'de negócio, intenção de R$ 500+, viu preço e mínimo, prazo, CNPJ/MEI se revende) e com_venda_qualquer '
  '(comprou: venda real, com ou sem card). pediram_humano = repasse marcado "pediu humano". '
  '`qualificados` e `taxa_qualificacao_pct` são a definição ANTIGA (D2: score ou repasse) e hoje equivalem '
  'à taxa de repasse. com_venda segue D7 (só venda ligada a card). B2B = fn_lead_b2b, que desde a F8 lê '
  'também o ramo clicado nos botões quando leads.segmento é nulo. Taxas em %. Meses recentes ainda amadurecem.';

COMMIT;
