-- scripts/s16/desfazer_acerto_cards_reposicao_regua.sql
--
-- Desfaz scripts/s16/acerto_cards_reposicao_regua.sql: apaga os cards que o acerto criou e o evento
-- de etapa "criado" de cada um. SÓ apaga card que continua como nasceu: em "Cliente Ativo" e sem
-- outro evento de etapa (ninguém mexeu nele). Os mexidos ficam e aparecem na lista para conferir.
--
-- Simulação por padrão (ROLLBACK); para valer: `-v aplicar=1`.

\set ON_ERROR_STOP on
\pset pager off
\if :{?aplicar}
\else
  \set aplicar 0
\endif

begin;
set local lock_timeout = '5s';

create temp table s16_intactos on commit drop as
select r.deal_id, r.lead_id
from public.acerto_s16_cards_reposicao_20261209 r
join public.deals d on d.id = r.deal_id
where d.stage = 'novo'
  and d.stage_id = '07b4a308-c2ad-4896-99ee-caee30f926b8'
  and not exists (select 1 from public.lead_events e
                  where e.event_type = 'etapa' and e.dedupe_key like 'etapa:' || r.deal_id || ':%'
                    and e.dedupe_key <> 'etapa:' || r.deal_id || ':criado');

\echo '--- mexidos depois do acerto (ficam; conferir à mão) ---'
select left(r.lead_id::text, 8) lead, left(r.deal_id::text, 8) card, d.stage
from public.acerto_s16_cards_reposicao_20261209 r
left join public.deals d on d.id = r.deal_id
where r.deal_id not in (select deal_id from s16_intactos);

delete from public.lead_events e using s16_intactos i where e.dedupe_key = 'etapa:' || i.deal_id || ':criado';
delete from public.deals d using s16_intactos i where d.id = i.deal_id;
delete from public.acerto_s16_cards_reposicao_20261209 r using s16_intactos i where r.deal_id = i.deal_id;

select (select count(*) from s16_intactos) cards_apagados,
       (select count(*) from public.acerto_s16_cards_reposicao_20261209) cards_que_ficaram;

\if :aplicar
  commit;
\else
  rollback;
\endif
