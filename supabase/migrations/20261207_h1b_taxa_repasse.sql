-- supabase/migrations/20261207_h1b_taxa_repasse.sql
--
-- H1(b) (decisão do Rafael, 07/12/2026): o painel mostrou "Taxa de repasse 244,8%" em 06/12/2026.
--
-- Causa: `dashboard_kpis.qualification_rate` dividia TODOS os repasses do período (`rep`: 1º
-- repasse de cada lead, pela mensagem de sistema `[encaminhar_humano]`) pelos leads ATENDIDOS no
-- período (lead que escreveu e teve resposta da IA ou dos botões). Em 06/12 foram 71 repasses,
-- dos quais 61 eram o resgate de madrugada dos leads presos nos botões (acerto 3 do deploy), gente
-- que conversou dias ou meses antes. Atendidos no dia: 29. 71 ÷ 29 = 2,4483.
--
-- Correção: o numerador passa a ser o repasse de lead atendido no mesmo período (`rep_atendidos`).
-- Em 06/12: 10 ÷ 29 = 34,5%. A taxa não passa mais de 100% e não há teto artificial.
--
-- O que NÃO muda: assinatura, colunas e ordem; `handoffs` ("Repassados") continua contando todo
-- repasse, resgate incluído; SLA, "sem contato em 24 h", custo por repasse, qualificados e
-- "pediu humano" ficam como estão. CREATE OR REPLACE: dono e permissões são preservados.
-- Só altera a função; não escreve em dado. Desfazer: scripts/f8/rollback_20261207_h1b_taxa_repasse.sql
--
-- Aplicar como supabase_admin (igual à 20261201_f8_painel.sql).

BEGIN;

CREATE OR REPLACE FUNCTION public.dashboard_kpis(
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
  -- H1(b): numerador da taxa de repasse = repasse do período DE LEAD ATENDIDO no período.
  -- `rep` inteiro continua valendo para o cartão "Repassados", SLA e custo por repasse.
  rep_atendidos AS (
    SELECT rep.lead_id FROM rep
    WHERE rep.lead_id IN (SELECT lead_id FROM attended_leads)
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
         -- H1(b), 07/12/2026: só repasse de quem foi atendido no período (`rep_atendidos`).
         -- Com `rep` inteiro, o resgate de 61 leads presos em 06/12 deu 71 ÷ 29 = 244,8%.
         THEN round((SELECT count(*) FROM rep_atendidos)::numeric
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

COMMIT;
