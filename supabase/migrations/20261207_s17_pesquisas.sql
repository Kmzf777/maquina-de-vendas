-- supabase/migrations/20261207_s17_pesquisas.sql
--
-- Pesquisa de perda e NPS (decisões 33, "novo", N45, N47, N48, D5, E18, H50; sessão S17).
-- Desenho: Canastra-Content-Creator/relatorios/crm-investigacao-2026-11-30/S17-desenho-perda-nps.md
--
-- SÓ ACRESCENTA: uma tabela nova e duas funções de leitura. Não altera tabela existente e não
-- toca em dado. Desfazer: scripts/s17/rollback_20261207_s17_pesquisas.sql.
--
-- pesquisa_respostas   uma linha por pesquisa enviada (perda, nps) ou respondida (nps_kit,
--                      o clique do joao_kit_serviu). A linha com status 'enviada' é o estado
--                      da pesquisa: a resposta é casada com ela (backend/app/pesquisas/gravacao.py).
-- pesquisa_perda_publico()  quem pode receber a pesquisa de perda hoje.
-- nps_publico()             quem pode receber o NPS hoje (1ª compra ou semestral).
--
-- Ninguém além do servidor lê ou grava (RLS ligada, sem política; service_role só).

begin;

set local lock_timeout = '5s';

create table if not exists public.pesquisa_respostas (
  id               uuid primary key default gen_random_uuid(),
  lead_id          uuid not null references public.leads(id) on delete cascade,
  deal_id          uuid references public.deals(id) on delete set null,
  vendedor_id      uuid,
  tipo             text not null check (tipo in ('perda', 'nps', 'nps_kit')),
  ocasiao          text check (ocasiao in ('piloto', 'lote', 'perdido', 'primeira_compra', 'semestral', 'pos_kit')),
  template         text,
  status           text not null default 'enviada'
                   check (status in ('enviada', 'respondida', 'sem_resposta', 'saiu')),
  no_atual         text,
  enviada_em       timestamptz not null default now(),
  respondida_em    timestamptz,
  escolha          text check (escolha in ('quero_comprar', 'nao_vou_comprar', 'parar',
                                           'serviu', 'mais_ou_menos', 'nao_serviu')),
  motivo_code      text check (motivo_code in ('preco_margem', 'frete', 'pedido_minimo',
                                               'condicao_bonificacao', 'comprou_outro',
                                               'ainda_pesquisando', 'consumidor_final',
                                               'sem_resposta', 'outro')),
  concorrente      text check (char_length(concorrente) <= 120),
  nota             smallint check (nota between 0 and 10),
  faixa            text check (faixa in ('detrator', 'neutro', 'promotor',
                                         'serviu', 'mais_ou_menos', 'nao_serviu')),
  comentario       text check (char_length(comentario) <= 1000),
  observacao       text,
  quer_voltar      boolean not null default false,
  avisar_se_mudar  boolean not null default false,
  chamar_em        date,
  created_at       timestamptz not null default now(),
  updated_at       timestamptz not null default now()
);

comment on table public.pesquisa_respostas is
  'Pesquisa de perda e NPS (S17): uma linha por envio; status enviada = aberta, esperando resposta. Grava: backend/app/pesquisas/gravacao.py. Painel: /pesquisas.';

-- Uma pesquisa aberta por lead e tipo: um segundo envio sem fechar o primeiro falha aqui.
create unique index if not exists pesquisa_respostas_aberta_uniq
  on public.pesquisa_respostas (lead_id, tipo)
  where status = 'enviada';
create index if not exists pesquisa_respostas_tipo_enviada_idx
  on public.pesquisa_respostas (tipo, enviada_em desc);
create index if not exists pesquisa_respostas_lead_idx
  on public.pesquisa_respostas (lead_id, enviada_em desc);

alter table public.pesquisa_respostas enable row level security;
revoke all on public.pesquisa_respostas from anon, authenticated, service_role;
grant select, insert, update on public.pesquisa_respostas to service_role;

-- ── Público da pesquisa de perda ─────────────────────────────────────────────────────────
-- Repassado ao João há 14 a 60 dias (primeiro repasse do lead); o João escreveu depois do
-- repasse; nunca comprou; calado há 14 dias; sem opt-out, blacklist, número errado ou
-- "parar mensagens"; nada automático nos últimos 7 dias; sem job de follow-up pendente nem
-- matrícula ativa; nenhuma pesquisa de perda nos últimos 180 dias.
create or replace function public.pesquisa_perda_publico(p_agora timestamptz default now())
returns table (
  lead_id      uuid,
  deal_id      uuid,
  vendedor_id  uuid,
  segmento     text,
  repasse_em   timestamptz,
  etapa        text
)
language sql
stable
security invoker
set search_path = public
as $$
  with rep as (
    select distinct on (m.lead_id) m.lead_id, m.created_at as repasse_em, m.content
      from public.messages m
     where m.role = 'system'
       and m.content like '[encaminhar\_humano] Lead encaminhado%'
       and m.lead_id is not null
     order by m.lead_id, m.created_at, m.id
  ), janela as (
    select rep.lead_id, rep.repasse_em
      from rep
     where rep.content not ilike '%encaminhado para arthur%'
       and rep.repasse_em >= p_agora - interval '60 days'
       and rep.repasse_em <  p_agora - interval '14 days'
  )
  select j.lead_id, c.deal_id, c.vendedor_id, l.segmento, j.repasse_em, c.etapa
    from janela j
    join public.leads l on l.id = j.lead_id
    left join lateral (
      select d.id as deal_id, d.assigned_to as vendedor_id, p.name || ' / ' || ps.label as etapa
        from public.deals d
        join public.pipeline_stages ps on ps.id = d.stage_id
        join public.pipelines p on p.id = ps.pipeline_id
       where d.lead_id = j.lead_id
         and p.name like 'João%'
       order by d.updated_at desc nulls last
       limit 1
    ) c on true
   where not coalesce(l.opt_out, false)
     and (l.metadata->>'blacklisted_at') is null
     and (l.metadata->>'wrong_number_at') is null
     and exists (select 1 from public.messages m
                  where m.lead_id = j.lead_id and m.sent_by = 'seller' and m.created_at > j.repasse_em)
     and not exists (select 1 from public.sales s
                      where s.lead_id = j.lead_id and s.status <> 'cancelada')
     and not exists (select 1 from public.messages m
                      where m.lead_id = j.lead_id and m.role = 'user'
                        and m.created_at >= p_agora - interval '14 days')
     and not exists (select 1 from public.messages m
                      where m.lead_id = j.lead_id and m.role = 'user' and m.created_at > j.repasse_em
                        and m.content ilike '%parar mensagens%')
     and not exists (select 1 from public.messages m
                      where m.lead_id = j.lead_id and m.role = 'assistant'
                        and m.sent_by in ('followup', 'broadcast', 'campaign', 'automation')
                        and m.created_at >= p_agora - interval '7 days')
     and not exists (select 1 from public.follow_up_jobs f
                      where f.lead_id = j.lead_id and f.status = 'pending')
     and not exists (select 1 from public.campaign_enrollments ce
                      where ce.lead_id = j.lead_id and ce.status in ('active', 'paused'))
     and not exists (select 1 from public.pesquisa_respostas r
                      where r.lead_id = j.lead_id and r.tipo = 'perda'
                        and r.enviada_em >= p_agora - interval '180 days')
   order by j.repasse_em desc;
$$;

comment on function public.pesquisa_perda_publico(timestamptz) is
  'Quem pode receber a pesquisa de perda hoje (S17). Só leitura. Desenho: S17-desenho-perda-nps.md §2 e §7.';

-- ── Público do NPS ──────────────────────────────────────────────────────────────────────
-- Cliente B2B = venda (não kit) com vendedor João ou lead de segmento atacado/private label.
-- primeira_compra: 14 a 30 dias depois da 1ª compra B2B, sem NPS anterior.
-- semestral:       compra B2B nos últimos 6 meses e nenhum NPS nos últimos 6 meses.
-- Fora: sem telefone, opt-out, blacklist, número errado; kit comprado há menos de 30 dias;
-- orçamento nos últimos 14 dias sem venda; mensagem automática nos últimos 7 dias; job de
-- follow-up pendente; matrícula ativa; pesquisa de perda aberta.
create or replace function public.nps_publico(p_agora timestamptz default now())
returns table (
  lead_id             uuid,
  ocasiao             text,
  vendedor            text,
  primeira_compra_em  timestamptz,
  ultima_compra_em    timestamptz
)
language sql
stable
security invoker
set search_path = public
as $$
  with v as (
    select s.lead_id, s.sold_at, s.sold_by, l.segmento,
           exists (select 1 from public.sale_items i
                    where i.sale_id = s.id and public.fn_bling_produto_e_kit(i.bling_product_id)) as e_kit
      from public.sales s
      join public.leads l on l.id = s.lead_id
     where s.status <> 'cancelada'
  ), b2b as (
    select v.lead_id, min(v.sold_at) as primeira, max(v.sold_at) as ultima,
           (array_agg(v.sold_by order by v.sold_at desc))[1] as vendedor
      from v
     where not v.e_kit
       and (v.sold_by ilike 'joao%' or v.segmento in ('atacado', 'private_label'))
     group by v.lead_id
  ), ultimo as (
    select r.lead_id, max(r.enviada_em) as em
      from public.pesquisa_respostas r
     where r.tipo = 'nps'
     group by r.lead_id
  ), cand as (
    select b.lead_id, b.vendedor, b.primeira, b.ultima,
           case
             when u.em is null
              and b.primeira <= p_agora - interval '14 days'
              and b.primeira >  p_agora - interval '30 days' then 'primeira_compra'
             when b.ultima >= p_agora - interval '6 months'
              and b.primeira <= p_agora - interval '14 days'
              and (u.em is null or u.em <= p_agora - interval '6 months') then 'semestral'
           end as ocasiao
      from b2b b
      left join ultimo u on u.lead_id = b.lead_id
  )
  select c.lead_id, c.ocasiao, c.vendedor, c.primeira, c.ultima
    from cand c
    join public.leads l on l.id = c.lead_id
   where c.ocasiao is not null
     and l.phone is not null
     and not coalesce(l.opt_out, false)
     and (l.metadata->>'blacklisted_at') is null
     and (l.metadata->>'wrong_number_at') is null
     and not exists (select 1 from v where v.lead_id = c.lead_id and v.e_kit
                        and v.sold_at >= p_agora - interval '30 days')
     and not exists (select 1 from public.quotes q
                      where q.lead_id = c.lead_id and q.sale_id is null
                        and q.created_at >= p_agora - interval '14 days')
     and not exists (select 1 from public.messages m
                      where m.lead_id = c.lead_id and m.role = 'assistant'
                        and m.sent_by in ('followup', 'broadcast', 'campaign', 'automation')
                        and m.created_at >= p_agora - interval '7 days')
     and not exists (select 1 from public.follow_up_jobs f
                      where f.lead_id = c.lead_id and f.status = 'pending')
     and not exists (select 1 from public.campaign_enrollments ce
                      where ce.lead_id = c.lead_id and ce.status in ('active', 'paused'))
     and not exists (select 1 from public.pesquisa_respostas r
                      where r.lead_id = c.lead_id and r.tipo = 'perda' and r.status = 'enviada')
   order by c.ocasiao, c.ultima desc;
$$;

comment on function public.nps_publico(timestamptz) is
  'Quem pode receber o NPS hoje (S17): primeira_compra ou semestral. Só leitura. Desenho: S17-desenho-perda-nps.md §2, §4 e §7.';

-- Só o servidor do CRM (service role) chama.
revoke all on function public.pesquisa_perda_publico(timestamptz) from public;
revoke all on function public.pesquisa_perda_publico(timestamptz) from anon, authenticated;
grant execute on function public.pesquisa_perda_publico(timestamptz) to service_role;
revoke all on function public.nps_publico(timestamptz) from public;
revoke all on function public.nps_publico(timestamptz) from anon, authenticated;
grant execute on function public.nps_publico(timestamptz) to service_role;

notify pgrst, 'reload schema';

commit;
