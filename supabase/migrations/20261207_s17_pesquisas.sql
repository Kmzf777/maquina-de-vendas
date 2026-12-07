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
-- nps_publico()             quem pode receber o NPS pós-venda hoje (1ª compra, por segmento).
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
  ocasiao          text check (ocasiao in ('piloto', 'lote', 'perdido', 'pos_venda', 'semestral', 'pos_kit')),
  -- NPS: dois, um por segmento (H59). Perda e kit: nulo.
  segmento         text check (segmento in ('atacado', 'private_label')),
  -- Número que enviou: perda e kit pelo João; NPS pós-venda pela Valéria.
  canal            text not null default 'joao' check (canal in ('joao', 'valeria')),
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
  -- Data do novo contato pedido na pesquisa de perda; sai pelo joao_recontato (H62).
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

-- ── Público do NPS pós-venda (H59/H60: só a 1ª compra, dois NPS, sai pela Valéria) ──────
-- Primeira venda (não kit) do lead, pelo segmento do lead:
--   atacado        14 a 30 dias depois da 1ª venda;
--   private_label  45 a 60 dias depois (embalagem ~10 dias úteis + produção + entrega;
--                  45 é PROPOSTA, espera o Rafael).
-- Nunca recebeu NPS. Fora: sem telefone, opt-out, blacklist, número errado; kit comprado há
-- menos de 30 dias; orçamento nos últimos 14 dias sem venda; mensagem automática nos últimos
-- 7 dias; job de follow-up pendente; matrícula ativa; pesquisa de perda aberta.
create or replace function public.nps_publico(p_agora timestamptz default now())
returns table (
  lead_id     uuid,
  segmento    text,
  ocasiao     text,
  vendedor    text,
  venda_em    timestamptz
)
language sql
stable
security invoker
set search_path = public
as $$
  with v as (
    select s.lead_id, s.sold_at, s.sold_by,
           exists (select 1 from public.sale_items i
                    where i.sale_id = s.id and public.fn_bling_produto_e_kit(i.bling_product_id)) as e_kit
      from public.sales s
     where s.status <> 'cancelada'
       and s.lead_id is not null
  ), primeira as (
    select distinct on (v.lead_id) v.lead_id, v.sold_at, v.sold_by
      from v
     where not v.e_kit
     order by v.lead_id, v.sold_at
  ), cand as (
    select p.lead_id, l.segmento, p.sold_by, p.sold_at
      from primeira p
      join public.leads l on l.id = p.lead_id
     where l.segmento in ('atacado', 'private_label')
       and (   (l.segmento = 'atacado'
                and p.sold_at <= p_agora - interval '14 days'
                and p.sold_at >  p_agora - interval '30 days')
            or (l.segmento = 'private_label'
                and p.sold_at <= p_agora - interval '45 days'
                and p.sold_at >  p_agora - interval '60 days'))
       and l.phone is not null
       and not coalesce(l.opt_out, false)
       and (l.metadata->>'blacklisted_at') is null
       and (l.metadata->>'wrong_number_at') is null
  )
  select c.lead_id, c.segmento, 'pos_venda'::text, c.sold_by, c.sold_at
    from cand c
   where not exists (select 1 from public.pesquisa_respostas r
                      where r.lead_id = c.lead_id and r.tipo = 'nps')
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
   order by c.segmento, c.sold_at;
$$;

comment on function public.nps_publico(timestamptz) is
  'Quem pode receber o NPS pós-venda hoje (S17, H59/H60): 1ª compra, atacado 14 dias e private label 45 dias depois; sai pela Valéria. Só leitura.';

-- Só o servidor do CRM (service role) chama.
revoke all on function public.pesquisa_perda_publico(timestamptz) from public;
revoke all on function public.pesquisa_perda_publico(timestamptz) from anon, authenticated;
grant execute on function public.pesquisa_perda_publico(timestamptz) to service_role;
revoke all on function public.nps_publico(timestamptz) from public;
revoke all on function public.nps_publico(timestamptz) from anon, authenticated;
grant execute on function public.nps_publico(timestamptz) to service_role;

notify pgrst, 'reload schema';

commit;
