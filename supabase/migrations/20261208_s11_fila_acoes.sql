-- supabase/migrations/20261208_s11_fila_acoes.sql
--
-- Fila do dia, fatia 2 (decisões H2 e H13 do Rafael): os botões "Adiar", "Liguei" e "Encerrar".
--
-- O QUE FAZ
--   1. Cria a tabela `fila_do_dia_acoes`: o que o vendedor fez com um item da fila. Só acrescenta.
--   2. Recria a função `fila_do_dia` com quatro colunas a mais (a última ação e a última mensagem
--      do vendedor) e com os retornos marcados que venceram entre os candidatos.
--      Mudar o tipo de retorno exige DROP + CREATE; os dois vão na mesma transação, então quem
--      chama a função nunca a encontra ausente. O frontend que está no ar ignora colunas a mais:
--      a migração pode ir ANTES do push sem quebrar a tela de hoje.
--   3. (H93, "18 A", 09/12) Mensagem do vendedor que a Meta não entregou (`delivery_status` 'failed'
--      ou 'undelivered') deixa de contar como resposta, em todo lugar da função. O nulo das
--      mensagens antigas (de antes do status) continua contando.
--   Não altera nenhuma tabela existente nem dado.
--
-- Quem decide o que some e o que volta é o frontend (`frontend/src/lib/fila-do-dia.ts`, com teste):
--   adiado / não atendeu  some até a data; volta como "Retorno marcado"; sai quando o vendedor escreve
--   encerrado             some; o card vai a Perdido com o motivo (pela rota de cards de sempre)
--   em todos              se o cliente escrever depois da ação, o item volta na hora
--
-- Desfazer: scripts/s11/rollback_20261208_s11_fila_acoes.sql (volta a função de 07/12 e apaga a tabela).

begin;
set local lock_timeout = '5s';

create table if not exists public.fila_do_dia_acoes (
  id            uuid primary key default gen_random_uuid(),
  lead_id       uuid not null references public.leads(id) on delete cascade,
  vendedor_id   uuid not null references public.vendedores(id),
  feito_por     uuid not null,                    -- login que clicou (auth.users.id): o vendedor ou um admin
  tipo          text not null check (tipo in ('adiado', 'nao_atendeu', 'encerrado')),
  por_ligacao   boolean not null default false,   -- veio do botão "Liguei"
  grupo         text,                             -- grupo do item na hora da ação (para medir)
  retornar_em   timestamptz,                      -- quando o item volta (adiado, não atendeu)
  motivo_codigo text check (motivo_codigo is null or motivo_codigo = any (array[
                  'preco_margem', 'frete', 'pedido_minimo', 'condicao_bonificacao', 'comprou_outro',
                  'ainda_pesquisando', 'consumidor_final', 'sem_resposta', 'outro'])),
  nota          text check (nota is null or char_length(nota) <= 500),
  created_at    timestamptz not null default now(),
  constraint fila_do_dia_acoes_retorno_ck check ((tipo in ('adiado', 'nao_atendeu')) = (retornar_em is not null)),
  constraint fila_do_dia_acoes_motivo_ck check ((tipo = 'encerrado') = (motivo_codigo is not null))
);

create index if not exists fila_do_dia_acoes_vendedor_lead_idx
  on public.fila_do_dia_acoes (vendedor_id, lead_id, created_at desc);

comment on table public.fila_do_dia_acoes is
  'Fila do dia: o que o vendedor fez com um item (adiar, liguei e não atendeu, encerrar). Só o servidor do CRM (service role) lê e grava.';

-- Só o servidor do CRM (service role) lê e grava; o navegador passa pela rota /api/me/fila-do-dia/acoes.
alter table public.fila_do_dia_acoes enable row level security;
revoke all on table public.fila_do_dia_acoes from anon, authenticated;
grant select, insert on table public.fila_do_dia_acoes to service_role;

drop function if exists public.fila_do_dia(uuid);

create function public.fila_do_dia(p_vendedor uuid default null)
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
  orcamento_numero     integer,
  acao_tipo            text,
  acao_em              timestamptz,
  acao_retornar_em     timestamptz,
  ultima_do_vendedor_em timestamptz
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
            where m.lead_id = r.lead_id and m.sent_by = 'seller' and coalesce(m.delivery_status, '') not in ('failed', 'undelivered')
              and m.created_at > r.occurred_at)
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
  -- 4. Última ação do vendedor no item (fatia 2: Adiar, Liguei, Encerrar), últimos 90 dias.
  acao as (
    select distinct on (a.vendedor_id, a.lead_id)
           a.vendedor_id, a.lead_id, a.tipo, a.created_at, a.retornar_em
    from fila_do_dia_acoes a
    join vend v on v.id = a.vendedor_id
    where a.created_at >= now() - interval '90 days'
    order by a.vendedor_id, a.lead_id, a.created_at desc
  ),
  -- 5. Retorno marcado que venceu (até 30 dias) e que o vendedor ainda não cumpriu.
  retorno as (
    select ac.vendedor_id, ac.lead_id
    from acao ac
    where ac.tipo in ('adiado', 'nao_atendeu')
      and ac.retornar_em <= now()
      and ac.retornar_em >= now() - interval '30 days'
      and not exists (
            select 1 from messages m
            where m.lead_id = ac.lead_id and m.sent_by = 'seller' and coalesce(m.delivery_status, '') not in ('failed', 'undelivered')
              and m.created_at > ac.retornar_em)
  ),
  cand as (
    select vendedor_id, lead_id from esperando
    union
    select vendedor_id, lead_id from retorno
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
    pr.bling_proposal_number as orcamento_numero,
    ac.tipo as acao_tipo,
    ac.created_at as acao_em,
    ac.retornar_em as acao_retornar_em,
    uv.ultima as ultima_do_vendedor_em
  from cand k
  join leads l on l.id = k.lead_id
  join vend v on v.id = k.vendedor_id
  left join conversations cv on cv.lead_id = k.lead_id and cv.channel_id = v.channel_id
  left join esperando es on es.vendedor_id = k.vendedor_id and es.lead_id = k.lead_id
  left join rep r on r.vendedor_id = k.vendedor_id and r.lead_id = k.lead_id
  left join proposta pr on pr.vendedor_id = k.vendedor_id and pr.lead_id = k.lead_id
  left join acao ac on ac.vendedor_id = k.vendedor_id and ac.lead_id = k.lead_id
  left join lateral (
    select max(m.created_at) as ultima
    from messages m
    where m.lead_id = k.lead_id and m.sent_by = 'seller' and coalesce(m.delivery_status, '') not in ('failed', 'undelivered')
  ) uv on true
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

comment on function public.fila_do_dia(uuid) is
  'Fila do dia do vendedor: fatos de cada lead candidato (cliente esperando, retorno marcado, repasse sem resposta, proposta aberta) e a última ação do vendedor. Só leitura. Grupo, ordem e prazo: frontend/src/lib/fila-do-dia.ts.';

revoke all on function public.fila_do_dia(uuid) from public;
revoke all on function public.fila_do_dia(uuid) from anon, authenticated;
grant execute on function public.fila_do_dia(uuid) to service_role;

commit;

notify pgrst, 'reload schema';
