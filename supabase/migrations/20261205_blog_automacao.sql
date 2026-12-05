-- supabase/migrations/20261205_blog_automacao.sql
--
-- Robô do blog do Café Canastra (backend/app/blog, serviço `blog`): vídeos das redes e guias do blog.
-- Desenho: docs/blog-automacao.md. Quem lê e grava: só o service_role (o worker do blog); o CRM não usa.
--
-- NAO E APLICADA PELO DEPLOY. Aplicar à mão, pelo psql do supabase_db, ANTES de ligar BLOG_ATIVO=true.
-- Reexecutar é seguro. Depois: recarregar o PostgREST com SIGUSR1 (NOTIFY é ignorado na VPS).

create table if not exists public.blog_videos (
  id            text primary key,            -- <rede>:<id na rede>
  rede          text not null check (rede in ('instagram', 'youtube', 'tiktok')),
  id_rede       text not null,
  url           text not null,
  titulo        text,
  legenda       text not null default '',
  publicado_em  timestamptz,
  duracao_s     numeric,
  thumbnail_url text,
  media_url     text,                         -- Instagram: expira em horas
  views         bigint,
  curtidas      bigint,
  comentarios   bigint,
  saves         bigint,
  shares        bigint,
  tema          text,
  transcricao   text,
  segmentos     jsonb,
  transcrito_em timestamptz,
  coletado_em   timestamptz default now()
);
create index if not exists blog_videos_tema on public.blog_videos (tema);

create table if not exists public.blog_guias (
  id            text primary key,
  tema          text not null,
  tipo          text not null check (tipo in ('novo', 'atualizacao')),
  estado        text not null,
  videos        text[] not null default '{}',
  criado_em     timestamptz not null default now(),
  atualizado_em timestamptz not null default now(),
  briefing      jsonb,
  rascunho      jsonb,
  pesquisa      text,
  ajustes       text[] not null default '{}',
  artigo_id     text,
  artigo_url    text,
  admin_url     text,
  publicar_em   timestamptz,
  publicado_em  timestamptz,
  youtube_ok    text[] not null default '{}',
  erro          text
);
create index if not exists blog_guias_estado on public.blog_guias (estado);

alter table public.blog_videos enable row level security;
alter table public.blog_guias enable row level security;
revoke all on public.blog_videos, public.blog_guias from anon, authenticated;
grant select, insert, update, delete on public.blog_videos, public.blog_guias to service_role;
