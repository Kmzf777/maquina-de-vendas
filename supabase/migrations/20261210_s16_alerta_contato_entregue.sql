-- supabase/migrations/20261210_s16_alerta_contato_entregue.sql
--
-- Alerta de ciclo (S16): mensagem do vendedor que a Meta NÃO entregou deixa de contar como contato
-- (decisão H93, "18 A", 09/12/2026). Antes, uma mensagem 'failed' virava `ultimo_contato_em` e
-- adiava o alerta. Passa a contar só a mensagem com delivery_status diferente de 'failed' e
-- 'undelivered'; o nulo (mensagens antigas, antes do status) continua contando.
--
-- Recria a função de 20261208_s16_alerta_de_ciclo.sql (já aplicada) com essa ÚNICA mudança.
-- Só leitura: não toca em dado. Desfazer: scripts/s16/rollback_20261210_s16_alerta_contato_entregue.sql
-- (recria a função como estava).

begin;

create or replace function public.alerta_de_ciclo_fatos()
returns table (
  lead_id           uuid,
  nome              text,
  empresa           text,
  telefone          text,
  segmento          text,
  eh_pdm            boolean,
  opt_out           boolean,
  n_pedidos         integer,
  dias_pedido       date[],
  valor_12m         numeric,
  card_id           uuid,
  card_funil        text,
  ultimo_contato_em timestamptz,
  adiar_ate         date,
  perdido_em        timestamptz
)
language sql
stable
set search_path = public
as $$
  with ped as (
    select s.lead_id, s.value,
           coalesce(s.sold_at, s.created_at) as em,
           (coalesce(s.sold_at, s.created_at) at time zone 'America/Sao_Paulo')::date as dia
    from sales s
    where s.lead_id is not null
      and coalesce(s.status, '') not ilike 'cancel%'
      and not exists (
            select 1 from sale_items i
            where i.sale_id = s.id and fn_bling_produto_e_kit(i.bling_product_id))
  ),
  porlead as (
    select p.lead_id,
           count(*)::int as n_pedidos,
           array_agg(distinct p.dia order by p.dia) as dias_pedido,
           coalesce(sum(p.value) filter (where p.em >= now() - interval '365 days'), 0) as valor_12m
    from ped p
    group by p.lead_id
  ),
  pdm as (
    select distinct s.lead_id
    from sales s
    join sale_items i on i.sale_id = s.id
    where s.lead_id is not null
      and coalesce(s.status, '') not ilike 'cancel%'
      and i.descricao ~* 'pra[çc]a da mo[çc]a'
  ),
  card as (
    select distinct on (d.lead_id)
           d.lead_id, d.id as card_id,
           case when p.name = 'João - Reposição Private Label' then 'private_label' else 'atacado' end as card_funil
    from deals d
    join pipelines p on p.id = d.pipeline_id
    join pipeline_stages ps on ps.id = d.stage_id
    where p.name in ('João - Reposição Atacado', 'João - Reposição Private Label')
      and coalesce(ps.key, '') not in ('fechado_ganho', 'fechado_perdido')
    order by d.lead_id, (p.name = 'João - Reposição Private Label') desc, d.updated_at desc
  ),
  cand as (
    select pl.*, (pdm.lead_id is not null) as eh_pdm, c.card_id, c.card_funil
    from porlead pl
    join leads l on l.id = pl.lead_id
    left join pdm on pdm.lead_id = pl.lead_id
    left join card c on c.lead_id = pl.lead_id
    where (pl.n_pedidos >= 3
           or pdm.lead_id is not null
           or l.segmento = 'private_label'
           or c.card_funil = 'private_label')
      and (pdm.lead_id is not null or fn_lead_b2b(pl.lead_id))
      and coalesce(l.segmento, '') not in ('consumo', 'exportacao')
      and not exists (
            select 1 from deals d
            join pipelines p on p.id = d.pipeline_id
            join pipeline_stages ps on ps.id = d.stage_id
            where d.lead_id = pl.lead_id and p.name = 'Blacklist'
              and coalesce(ps.key, '') not in ('fechado_ganho', 'fechado_perdido'))
  )
  select
    k.lead_id,
    nullif(btrim(l.name), '') as nome,
    coalesce(nullif(btrim(l.nome_fantasia), ''), nullif(btrim(l.company), ''), nullif(btrim(l.razao_social), '')) as empresa,
    nullif(btrim(l.phone), '') as telefone,
    l.segmento,
    k.eh_pdm,
    coalesce(l.opt_out, false) as opt_out,
    k.n_pedidos,
    k.dias_pedido,
    k.valor_12m,
    k.card_id,
    k.card_funil,
    greatest(
      (select max(m.created_at) from messages m where m.lead_id = k.lead_id and m.sent_by = 'seller'
         and m.delivery_status is distinct from 'failed'
         and m.delivery_status is distinct from 'undelivered'),
      (select max(q.created_at) from quotes q where q.lead_id = k.lead_id),
      (select max(e.occurred_at) from lead_events e
        where e.lead_id = k.lead_id and e.event_type = 'alerta_ciclo' and e.new_value = 'contato')
    ) as ultimo_contato_em,
    (select case when (e.metadata->>'ate') ~ '^\d{4}-\d{2}-\d{2}$' then (e.metadata->>'ate')::date end
       from lead_events e
      where e.lead_id = k.lead_id and e.event_type = 'alerta_ciclo' and e.new_value = 'adiar'
      order by e.occurred_at desc
      limit 1) as adiar_ate,
    (select max(e.occurred_at) from lead_events e
      where e.lead_id = k.lead_id and e.event_type = 'alerta_ciclo' and e.new_value = 'perdido') as perdido_em
  from cand k
  join leads l on l.id = k.lead_id
  order by k.lead_id
  limit 2000;
$$;

comment on function public.alerta_de_ciclo_fatos() is
  'Alerta de ciclo (A4): fatos de cada cliente recorrente, de private label e da Praça da Moça. Só leitura. Ciclo, estado e ordem: frontend/src/lib/alerta-ciclo.ts.';

-- Só o servidor do CRM (service role) chama; a rota /api/me/alerta-ciclo confere o login.
revoke all on function public.alerta_de_ciclo_fatos() from public;
revoke all on function public.alerta_de_ciclo_fatos() from anon, authenticated;
grant execute on function public.alerta_de_ciclo_fatos() to service_role;

commit;

notify pgrst, 'reload schema';
