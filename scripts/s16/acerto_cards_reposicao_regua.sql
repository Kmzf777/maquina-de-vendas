-- scripts/s16/acerto_cards_reposicao_regua.sql
--
-- S16b — acerto das respostas 14 A e 5 A do Rafael (09/12/2026): criar o card de Reposição de cada
-- cliente da régua automática que não tem card e COMPROU NOS ÚLTIMOS 180 DIAS ("5 A": só esses; quem
-- passou de 180 dias já passou do corte e a régua não o chama) (atacado com 1 ou 2 pedidos, sem kit, B2B, fora de private
-- label, Praça da Moça, consumo, exportação e Blacklist). Sem card a régua não matricula o cliente.
-- O card nasce em "João - Reposição Atacado" / "Cliente Ativo", título "Reposição", como o card que
-- nasce de uma venda. NENHUMA MENSAGEM É ENVIADA: a régua está desligada (e só a S3b liga).
--
-- SIMULAÇÃO POR PADRÃO: tudo numa transação que termina em ROLLBACK.
--   ssh ... 'docker exec -i $(docker ps -q -f name=supabase_db | head -1) psql -U supabase_admin -d postgres -X -v ON_ERROR_STOP=1 -P pager=off -f -' < acerto_cards_reposicao_regua.sql
-- APLICAR (só com o ok da coordenadora e do Rafael para este passo): mesma linha com `-v aplicar=1`.
-- Desfazer: scripts/s16/desfazer_acerto_cards_reposicao_regua.sql (usa a tabela de registro abaixo).
--
-- Aprovado = nenhuma linha REPROVADO.

\set ON_ERROR_STOP on
\pset pager off
\if :{?aplicar}
\else
  \set aplicar 0
\endif

begin;
set local lock_timeout = '5s';

\echo '=== 1. Quem recebe o card ==='
create temp table s16_alvo on commit drop as
with ped as (
  select s.lead_id, (coalesce(s.sold_at, s.created_at) at time zone 'America/Sao_Paulo')::date dia
  from sales s
  where s.lead_id is not null and coalesce(s.status, '') not ilike 'cancel%'
    and not exists (select 1 from sale_items i where i.sale_id = s.id and fn_bling_produto_e_kit(i.bling_product_id))),
pl as (select lead_id, count(*) n_pedidos, max(dia) ultimo from ped group by 1),
pdm as (
  select distinct s.lead_id from sales s join sale_items i on i.sale_id = s.id
  where coalesce(s.status, '') not ilike 'cancel%' and i.descricao ~* 'pra[çc]a da mo[çc]a'),
abertos as (
  select d.lead_id, p.name funil
  from deals d join pipelines p on p.id = d.pipeline_id join pipeline_stages ps on ps.id = d.stage_id
  where coalesce(ps.key, '') not in ('fechado_ganho', 'fechado_perdido'))
select pl.lead_id, pl.n_pedidos, pl.ultimo, l.segmento
from pl join leads l on l.id = pl.lead_id
where pl.n_pedidos <= 2
  and current_date - pl.ultimo <= 180                       -- "5 A": comprou nos últimos 180 dias
  and pl.lead_id not in (select lead_id from pdm)
  and coalesce(l.segmento, '') not in ('private_label', 'consumo', 'exportacao')
  and fn_lead_b2b(pl.lead_id)
  and not exists (select 1 from abertos a where a.lead_id = pl.lead_id
                  and a.funil in ('João - Reposição Atacado', 'João - Reposição Private Label', 'Blacklist'));

select count(*) clientes,
       count(*) filter (where n_pedidos = 1) um_pedido,
       count(*) filter (where n_pedidos = 2) dois_pedidos,
       count(*) filter (where segmento is null) sem_segmento,
       count(*) filter (where current_date - ultimo <= 180) ultimo_pedido_ate_180_dias,
       count(*) filter (where current_date - ultimo > 180) ultimo_pedido_mais_de_180_dias
from s16_alvo;

\echo '=== 2. Registro (para desfazer) e criação dos cards ==='
create table if not exists public.acerto_s16_cards_reposicao_20261209 (
  deal_id   uuid primary key,
  lead_id   uuid not null,
  criado_em timestamptz not null default now()
);
alter table public.acerto_s16_cards_reposicao_20261209 enable row level security;
revoke all on public.acerto_s16_cards_reposicao_20261209 from anon, authenticated;

with novos as (
  insert into public.deals (lead_id, pipeline_id, stage_id, stage, title)
  select a.lead_id,
         '79e35e6b-01d1-482a-bdf0-64c733ff1ca4',            -- João - Reposição Atacado
         '07b4a308-c2ad-4896-99ee-caee30f926b8',            -- Cliente Ativo (key novo)
         'novo', 'Reposição'
  from s16_alvo a
  returning id, lead_id)
insert into public.acerto_s16_cards_reposicao_20261209 (deal_id, lead_id)
select id, lead_id from novos;

\echo '=== 3. Conferências ==='
select case when (select count(*) from public.acerto_s16_cards_reposicao_20261209 r join s16_alvo a using (lead_id))
               = (select count(*) from s16_alvo) then 'OK' else 'REPROVADO' end resultado,
       'um card criado para cada cliente da lista' o_que;

select case when count(*) = 0 then 'OK' else 'REPROVADO' end resultado,
       'nenhum cliente com dois cards abertos em Reposição Atacado' o_que
from (select d.lead_id from deals d join pipeline_stages ps on ps.id = d.stage_id
      where d.pipeline_id = '79e35e6b-01d1-482a-bdf0-64c733ff1ca4'
        and ps.key not in ('fechado_ganho', 'fechado_perdido')
        and d.lead_id in (select lead_id from s16_alvo)
      group by d.lead_id having count(*) > 1) x;

select case when count(*) = (select count(*) from s16_alvo) then 'OK' else 'REPROVADO' end resultado,
       'o gatilho gravou o evento de etapa de cada card novo' o_que
from lead_events e join public.acerto_s16_cards_reposicao_20261209 r on e.dedupe_key = 'etapa:' || r.deal_id || ':criado';

select case when count(*) = 0 then 'OK' else 'REPROVADO' end resultado,
       'nenhum job de follow-up criado (nenhuma mensagem)' o_que
from follow_up_jobs j where j.lead_id in (select lead_id from s16_alvo) and j.created_at >= now() - interval '5 minutes';

select case when conversion_event is null then 'OK' else 'REPROVADO' end resultado,
       'etapa Cliente Ativo não dispara conversão para Meta/Google' o_que
from pipeline_stages where id = '07b4a308-c2ad-4896-99ee-caee30f926b8';

\echo '--- amostra (id curto, sem nome) ---'
select left(r.lead_id::text, 8) lead, a.n_pedidos, a.ultimo, coalesce(a.segmento, '(sem)') segmento
from public.acerto_s16_cards_reposicao_20261209 r join s16_alvo a using (lead_id)
order by a.ultimo desc limit 10;

\if :aplicar
  \echo '=== APLICADO (COMMIT) ==='
  commit;
\else
  \echo '=== SIMULAÇÃO: ROLLBACK (nada ficou gravado) ==='
  rollback;
\endif

\echo '=== 4. Depois ==='
select case when to_regclass('public.acerto_s16_cards_reposicao_20261209') is null then 'nada ficou (simulação)'
            else 'registro existe (aplicado)' end estado;
