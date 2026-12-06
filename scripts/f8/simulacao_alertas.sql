-- scripts/f8/simulacao_alertas.sql
--
-- F8, decisão 50: quantos alertas abertos fechariam hoje pela regra de
-- backend/app/alerts/auto_resolve.py, por tipo e motivo. SÓ LEITURA.
-- A regra aqui é a mesma do Python (se mudar lá, mude aqui).

begin read only;

with a as (
  select id, type, created_at, metadata
    from system_alerts
   where not resolved
     and type in ('handoff_sla_breach','handoff_sla_escalation','lead_post_handoff_complaint',
                  'lead_complaint_escalation','followup_jobs_stuck','cadence_dead','llm_down',
                  'channel_delivery_silent','memory_parse_fail','ai_unresponsive','daily_qa_report')
), ac as (   -- alerta × conversa (lista, ou a conversa única)
  select a.id as alert_id, x.cid
    from a, lateral jsonb_array_elements_text(a.metadata->'conversation_ids') as x(cid)
   where jsonb_typeof(a.metadata->'conversation_ids') = 'array'
  union all
  select a.id, a.metadata->>'conversation_id'
    from a
   where jsonb_typeof(a.metadata->'conversation_ids') is distinct from 'array'
     and a.metadata->>'conversation_id' is not null
), acc as (  -- só as conversas que ainda existem
  select ac.alert_id, c.id as cid, c.lead_id, c.last_msg_at, c.last_customer_message_at
    from ac join conversations c on c.id::text = ac.cid
), al as (   -- alerta × lead (das conversas + metadata.lead_id)
  select alert_id, lead_id from acc where lead_id is not null
  union
  select a.id, (a.metadata->>'lead_id')::uuid from a
   where a.metadata->>'lead_id' ~* '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
), rv as (   -- última mensagem do vendedor por lead, em qualquer conversa
  select lead_id, max(last_seller_response_at) as quando
    from conversations where last_seller_response_at is not null group by 1
), lead_ok as (
  select al.alert_id,
         count(*) as leads,
         count(*) filter (where rv.quando > a.created_at) as respondidos
    from al join a on a.id = al.alert_id left join rv on rv.lead_id = al.lead_id
   group by 1
), ia as (
  select acc.alert_id,
         count(*) as convs,
         count(*) filter (where acc.last_customer_message_at is null
                             or acc.last_msg_at > acc.last_customer_message_at
                             or acc.last_customer_message_at <= now() - interval '24 hours') as sem_pendencia,
         count(*) filter (where acc.last_customer_message_at is not null
                            and acc.last_msg_at > acc.last_customer_message_at) as respondidas,
         count(*) filter (where acc.last_customer_message_at is not null) as com_msg
    from acc group by 1
), ult as (
  select type, max(created_at) as ultimo from system_alerts group by 1
), d as (
  select a.type,
         case
           when a.type = 'daily_qa_report' then
             case when now() - a.created_at >= interval '7 days' then 'relatorio_antigo' end
           when a.type in ('followup_jobs_stuck','cadence_dead','llm_down','channel_delivery_silent','memory_parse_fail') then
             case when now() - ult.ultimo >= interval '24 hours' then 'parou_de_ocorrer' end
           when a.type in ('handoff_sla_breach','handoff_sla_escalation','lead_post_handoff_complaint','lead_complaint_escalation') then
             case when lead_ok.leads > 0 and lead_ok.respondidos = lead_ok.leads then 'vendedor_respondeu'
                  when a.type like 'handoff_sla%' and now() - a.created_at >= interval '14 days' then 'expirado' end
           when a.type = 'ai_unresponsive' then
             case when ia.convs is null then
                    case when now() - a.created_at >= interval '24 hours' then 'janela_fechada' end
                  when ia.sem_pendencia = ia.convs then
                    case when ia.respondidas = ia.com_msg then 'respondida' else 'janela_fechada' end
             end
         end as motivo
    from a
    left join lead_ok on lead_ok.alert_id = a.id
    left join ia on ia.alert_id = a.id
    left join ult on ult.type = a.type
)
select type as tipo, coalesce(motivo, '(fica aberto)') as resultado, count(*) as alertas
  from d group by 1, 2 order by 1, 2;

rollback;
