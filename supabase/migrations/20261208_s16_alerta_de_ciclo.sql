-- supabase/migrations/20261208_s16_alerta_de_ciclo.sql
--
-- Alerta de ciclo ao João (decisões 34, 35, N21, N44, A4 e H50 do Rafael).
--
-- SÓ ACRESCENTA: uma função de leitura. Não cria tabela, não altera tabela, não toca em dado.
-- Desfazer: scripts/s16/rollback_20261208_s16_alerta_de_ciclo.sql (drop function).
--
-- A função devolve os FATOS de cada cliente candidato ao alerta; grupo, ciclo, estado e ordem são
-- decididos no frontend (`frontend/src/lib/alerta-ciclo.ts`), onde há teste.
--
-- "Pedido" = o mesmo da régua automática do backend (`follow_up/service.py`, `_pedidos`): venda
-- não cancelada e sem item de kit de degustação (`fn_bling_produto_e_kit`). `n_pedidos` conta
-- vendas (como a régua); `dias_pedido` são os dias distintos (Brasília), de onde sai o ciclo.
--
-- Card "aberto" é decidido pela ETAPA (não está em fechado_ganho nem fechado_perdido), nunca por
-- `deals.closed_at`: o Kanban não limpa `closed_at` quando o card volta a uma etapa aberta (achado
-- da S19, 08/12/2026: 14 cards de Reposição nessa situação).
--
-- Candidato: cliente B2B (`fn_lead_b2b`) ou da Praça da Moça, fora de consumo e exportação, sem
-- card aberto na Blacklist, e que seja recorrente (3+ pedidos), private label (segmento ou card
-- aberto em "João - Reposição Private Label") ou Praça da Moça (pedido com produto "Praça da Moça").
--
-- Contato do João: a última mensagem dele (`messages.sent_by = 'seller'`), o último orçamento ou
-- o último "falei com ele" do alerta. As ações do alerta ficam em `lead_events` com
-- `event_type = 'alerta_ciclo'` e `new_value` em ('contato', 'adiar', 'perdido'); o "adiar" leva
-- a data em `metadata->>'ate'`. Nenhuma tela grava isso ainda: hoje a função lê zero ações.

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
      (select max(m.created_at) from messages m where m.lead_id = k.lead_id and m.sent_by = 'seller'),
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
