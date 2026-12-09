-- supabase/migrations/20261209_s16b_avisos_em_atencao.sql
--
-- S16b — pop-up "estes clientes pararam de comprar e foram para Em atenção" (decisão H79 do
-- Rafael; respostas 10 A, 11 A, 12 e 13 A de 09/12/2026).
--
-- SÓ ACRESCENTA: duas tabelas novas. Nada existente é alterado. Idempotente.
-- Desfazer: scripts/s16/rollback_20261209_s16b_avisos_em_atencao.sql.
--
-- avisos_em_atencao: um aviso por cliente, origem (régua automática ou alerta ao João) e episódio
--   (o dia do último pedido): o mesmo cliente só gera outro aviso depois de comprar e parar de novo.
--   `precisa_card`: cliente do alerta sem card de Reposição; o João escolhe onde o card fica
--   (resposta 12) e a tela grava `deal_id`, `card_criado_em` e `card_criado_por`.
-- avisos_em_atencao_vistos: quem clicou "Vi" e quando (cada pessoa vê os seus).

begin;
set local lock_timeout = '5s';

create table if not exists public.avisos_em_atencao (
  id               uuid primary key default gen_random_uuid(),
  lead_id          uuid not null references public.leads(id) on delete cascade,
  deal_id          uuid references public.deals(id) on delete set null,
  origem           text not null,
  episodio         date not null,
  precisa_card     boolean not null default false,
  -- Para a tela: valor em 12 meses, dias sem pedido, ciclo (na hora do aviso).
  contexto         jsonb not null default '{}'::jsonb,
  criado_em        timestamptz not null default now(),
  card_criado_em   timestamptz,
  card_criado_por  uuid,
  constraint avisos_em_atencao_origem_chk check (origem in ('regua', 'alerta')),
  constraint avisos_em_atencao_episodio_uq unique (lead_id, origem, episodio)
);

comment on table public.avisos_em_atencao is
  'S16b: clientes que pararam de comprar e foram para "Em atenção" (pop-up do João e dos admins).';

create index if not exists avisos_em_atencao_criado_idx on public.avisos_em_atencao (criado_em desc);

create table if not exists public.avisos_em_atencao_vistos (
  aviso_id   uuid not null references public.avisos_em_atencao(id) on delete cascade,
  user_id    uuid not null,
  visto_em   timestamptz not null default now(),
  primary key (aviso_id, user_id)
);

comment on table public.avisos_em_atencao_vistos is 'S16b: quem marcou "Vi" em cada aviso do pop-up "Em atenção".';

-- Só o servidor (service_role) lê e grava; a tela nunca fala direto com as tabelas.
alter table public.avisos_em_atencao enable row level security;
alter table public.avisos_em_atencao_vistos enable row level security;
revoke all on public.avisos_em_atencao from anon, authenticated;
revoke all on public.avisos_em_atencao_vistos from anon, authenticated;
grant select, insert, update, delete on public.avisos_em_atencao to service_role;
grant select, insert, update, delete on public.avisos_em_atencao_vistos to service_role;

-- Leitura para conferência (role de consulta, se existir neste banco).
do $$
begin
  if exists (select 1 from pg_roles where rolname = 'consulta_ro') then
    grant select on public.avisos_em_atencao to consulta_ro;
    grant select on public.avisos_em_atencao_vistos to consulta_ro;
  end if;
end $$;

commit;

notify pgrst, 'reload schema';
