-- supabase/migrations/20261207_s11_fila_do_dia.sql
--
-- Fila do dia do vendedor (decisões 28, 30, N17, N52, N53, H2 e H13 do Rafael).
--
-- SÓ ACRESCENTA: uma função de leitura. Não cria tabela, não altera tabela, não toca em dado.
-- Desfazer: scripts/s11/rollback_20261207_s11_fila_do_dia.sql (drop function).
--
-- A função devolve os FATOS de cada lead candidato à fila de um vendedor; o grupo, a ordem, a
-- ação e o prazo são decididos no frontend (`frontend/src/lib/fila-do-dia.ts`), onde há teste.
-- Ela existe no banco porque "a última mensagem de cada conversa" não cabe numa consulta pelo
-- PostgREST, que corta toda resposta em 1.000 linhas.
--
-- Quem entra (por vendedor ativo que atende no CRM):
--   esperando  conversa no número do vendedor (canal de `sla_seller_config`) com mensagem nos
--              últimos 14 dias, cuja última mensagem é do cliente e sem "Finalizar" depois
--   repasse    último repasse ao vendedor nos últimos 14 dias, sem mensagem dele depois, sem
--              venda depois e sem card dele fechado (ganho ou perdido) depois
--   proposta   orçamento mais recente do vendedor com 3+ dias, sem venda desde a véspera do
--              primeiro orçamento em aberto e sem card dele em Perdido depois do orçamento
-- Quem não entra nunca: lead que pediu para parar (`opt_out`), lead com card aberto na
-- Blacklist, conversa bloqueada.
--
-- `p_vendedor` nulo devolve a fila de todos (uso do administrador; a rota decide quem pode).

begin;

create or replace function public.fila_do_dia(p_vendedor uuid default null)
returns table (
  vendedor_id          uuid,
  lead_id              uuid,
  nome                 text,
  empresa              text,
  telefone             text,
  segmento             text,
  conversa_id          uuid,
  cliente_por_ultimo   boolean,
  ultima_do_cliente_em timestamptz,
  ultima_do_cliente    text,
  repasse_em           timestamptz,
  repasse_motivo       text,
  repasse_preso        boolean,
  orcamento_em         timestamptz,
  orcamento_valor      numeric,
  orcamento_numero     integer
)
language sql
stable
set search_path = public
as $$
  with vend as (
    select v.id, lower(v.email) as email, c.channel_id
    from vendedores v
    left join sla_seller_config c on c.user_id = v.id and c.active
    where coalesce(v.ativo, true)
      and coalesce(v.atende_no_crm, true)
      and (p_vendedor is null or v.id = p_vendedor)
  ),
  -- 1. Cliente escreveu por último no número do vendedor.
  conv as (
    select v.id as vendedor_id, c.id as conversa_id, c.lead_id, c.last_seller_response_at,
           u.role as ult_role, u.created_at as ult_em
    from vend v
    join conversations c on c.channel_id = v.channel_id
    cross join lateral (
      select m.role, m.created_at
      from messages m
      where m.conversation_id = c.id
        and m.role in ('user', 'assistant')
        and coalesce(m.message_type, '') <> 'reaction'
      order by m.created_at desc
      limit 1
    ) u
    where c.last_msg_at >= now() - interval '14 days'
      and coalesce(c.status, '') <> 'blocked'
      and c.lead_id is not null
  ),
  esperando as (
    select vendedor_id, lead_id
    from conv
    where ult_role = 'user'
      and ult_em >= now() - interval '14 days'
      and (last_seller_response_at is null or last_seller_response_at <= ult_em)
  ),
  -- 2. Último repasse ao vendedor, ainda sem resposta humana.
  rep0 as (
    select distinct on (e.lead_id, v.id)
           v.id as vendedor_id, e.lead_id, e.occurred_at,
           e.metadata->>'motivo_codigo' as motivo_codigo,
           coalesce(e.metadata->>'motivo', '') like '%resgate%preso%' as preso
    from lead_events e
    join vend v on v.id::text = e.metadata->>'vendedor_id'
    where e.event_type = 'repasse'
      and e.occurred_at >= now() - interval '14 days'
    order by e.lead_id, v.id, e.occurred_at desc
  ),
  rep as (
    select r.*
    from rep0 r
    where not exists (
            select 1 from messages m
            where m.lead_id = r.lead_id and m.sent_by = 'seller' and m.created_at > r.occurred_at)
      and not exists (
            select 1 from sales s
            where s.lead_id = r.lead_id and s.status <> 'cancelada' and s.sold_at > r.occurred_at)
      and not exists (
            select 1
            from deals d
            join pipelines p on p.id = d.pipeline_id
            join pipeline_stages ps on ps.id = d.stage_id
            where d.lead_id = r.lead_id
              and p.owner_user_id = r.vendedor_id
              and ps.key in ('fechado_ganho', 'fechado_perdido')
              and coalesce(d.entered_stage_at, d.updated_at) > r.occurred_at)
  ),
  -- 3. Proposta aberta: orçamento do vendedor sem venda depois.
  orc0 as (
    select v.id as vendedor_id, q.lead_id, q.created_at, q.total, q.bling_proposal_number
    from quotes q
    join vend v on v.email = lower(q.created_by)
    where not exists (
            select 1 from sales s
            where s.lead_id = q.lead_id and s.status <> 'cancelada'
              and s.sold_at >= q.created_at - interval '1 day')
  ),
  orc as (
    select distinct on (o.lead_id, o.vendedor_id) o.*
    from orc0 o
    order by o.lead_id, o.vendedor_id, o.created_at desc
  ),
  proposta as (
    select o.*
    from orc o
    where o.created_at <= now() - interval '3 days'
      and not exists (
            select 1
            from deals d
            join pipelines p on p.id = d.pipeline_id
            join pipeline_stages ps on ps.id = d.stage_id
            where d.lead_id = o.lead_id
              and p.owner_user_id = o.vendedor_id
              and ps.key = 'fechado_perdido'
              and coalesce(d.entered_stage_at, d.updated_at) > o.created_at)
  ),
  cand as (
    select vendedor_id, lead_id from esperando
    union
    select vendedor_id, lead_id from rep
    union
    select vendedor_id, lead_id from proposta
  )
  select
    k.vendedor_id,
    k.lead_id,
    nullif(btrim(l.name), '') as nome,
    coalesce(nullif(btrim(l.nome_fantasia), ''), nullif(btrim(l.company), ''), nullif(btrim(l.razao_social), '')) as empresa,
    nullif(btrim(l.phone), '') as telefone,
    l.segmento,
    cv.id as conversa_id,
    (es.lead_id is not null) as cliente_por_ultimo,
    uc.created_at as ultima_do_cliente_em,
    uc.texto as ultima_do_cliente,
    r.occurred_at as repasse_em,
    r.motivo_codigo as repasse_motivo,
    coalesce(r.preso, false) as repasse_preso,
    pr.created_at as orcamento_em,
    pr.total as orcamento_valor,
    pr.bling_proposal_number as orcamento_numero
  from cand k
  join leads l on l.id = k.lead_id
  join vend v on v.id = k.vendedor_id
  left join conversations cv on cv.lead_id = k.lead_id and cv.channel_id = v.channel_id
  left join esperando es on es.vendedor_id = k.vendedor_id and es.lead_id = k.lead_id
  left join rep r on r.vendedor_id = k.vendedor_id and r.lead_id = k.lead_id
  left join proposta pr on pr.vendedor_id = k.vendedor_id and pr.lead_id = k.lead_id
  left join lateral (
    select m.created_at,
           left(regexp_replace(
             coalesce(nullif(m.content, ''), '[' || coalesce(m.message_type, 'mídia') || ']'),
             '[\r\n\t]+', ' ', 'g'), 160) as texto
    from messages m
    where m.conversation_id = cv.id
      and m.role = 'user'
      and coalesce(m.message_type, '') <> 'reaction'
    order by m.created_at desc
    limit 1
  ) uc on true
  where not coalesce(l.opt_out, false)
    and not exists (
          select 1
          from deals d
          join pipelines p on p.id = d.pipeline_id
          where d.lead_id = k.lead_id and p.name = 'Blacklist' and d.closed_at is null)
  order by k.vendedor_id, k.lead_id
  limit 1000;
$$;

comment on function public.fila_do_dia(uuid) is
  'Fila do dia do vendedor: fatos de cada lead candidato (cliente esperando, repasse sem resposta, proposta aberta). Só leitura. Grupo, ordem e prazo: frontend/src/lib/fila-do-dia.ts.';

-- Só o servidor do CRM (service role) chama. O navegador nunca chama direto: a rota
-- /api/me/fila-do-dia confere o login e decide de quem é a fila.
revoke all on function public.fila_do_dia(uuid) from public;
revoke all on function public.fila_do_dia(uuid) from anon, authenticated;
grant execute on function public.fila_do_dia(uuid) to service_role;

commit;

notify pgrst, 'reload schema';
