-- supabase/migrations/20261215_feed_agente.sql
--
-- Agente de feed do Instagram (backend/app/feed, roda no serviço `blog`): posts em prévia e pedidos de ajuste
-- para o estúdio no PC do Rafael. Desenho: central-claude/docs/agente-feed-especificacao.md, seção 16.1.
-- Quem lê e grava: só o service_role (worker e /api/agente-feed); o CRM não usa.
--
-- NAO E APLICADA PELO DEPLOY. Aplicar à mão, pelo psql do supabase_db, ANTES de ligar FEED_ATIVO=true.
-- Reexecutar é seguro. Depois: recarregar o PostgREST com SIGUSR1 (NOTIFY é ignorado na VPS).

create table if not exists public.feed_posts (
  id            text primary key,
  estado        text not null,
  dados         jsonb not null,               -- o Post inteiro (app/feed/tipos.py)
  criado_em     timestamptz not null default now(),
  atualizado_em timestamptz not null default now()
);
create index if not exists feed_posts_estado on public.feed_posts (estado);

create table if not exists public.feed_trabalhos (
  id        text primary key,
  post      text not null references public.feed_posts (id) on delete cascade,
  estado    text not null,                    -- pendente | feito
  dados     jsonb not null,                   -- o Trabalho inteiro
  criado_em timestamptz not null default now()
);
create index if not exists feed_trabalhos_estado on public.feed_trabalhos (estado);

alter table public.feed_posts enable row level security;
alter table public.feed_trabalhos enable row level security;

-- Lâminas e pranchas: bucket privado, lido só pelo service_role.
insert into storage.buckets (id, name, public) values ('feed', 'feed', false) on conflict (id) do nothing;
