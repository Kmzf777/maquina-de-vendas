-- supabase/migrations/20261206_blog_trilhas.sql
--
-- Robô do blog, decisões do Rafael de 06/12/2026 (docs/blog-automacao.md):
--   1. avaliação de cada vídeo antes de virar guia (afiliado/produto/promoção ficam de fora): colunas
--      tipo_conteudo, valor_blog e avaliacao em blog_videos;
--   2. dois tipos novos de post: "em_alta" (notícia do mundo do café) e "receita" (quando o blog passa 3 dias sem
--      post), com assunto e fontes em blog_guias.
--
-- NAO E APLICADA PELO DEPLOY. Aplicar à mão, pelo psql do supabase_db, ANTES de subir o backend com as trilhas.
-- Reexecutar é seguro. Depois: recarregar o PostgREST com SIGUSR1.

alter table public.blog_videos add column if not exists tipo_conteudo text;
alter table public.blog_videos add column if not exists valor_blog integer;
alter table public.blog_videos add column if not exists avaliacao text;

alter table public.blog_guias add column if not exists assunto text;
alter table public.blog_guias add column if not exists fontes text[] not null default '{}';

alter table public.blog_guias drop constraint if exists blog_guias_tipo_check;
alter table public.blog_guias add constraint blog_guias_tipo_check
  check (tipo in ('novo', 'atualizacao', 'em_alta', 'receita'));

-- 3. Custos do robô (pedido do Rafael, 06/12/2026): uma linha por chamada ao Gemini, busca no Google ou mensagem.
create table if not exists public.blog_custos (
  id             bigserial primary key,
  quando         timestamptz not null default now(),
  guia_id        text,                 -- null: trabalho fora de um post (avaliação dos vídeos, busca do em alta)
  item           text not null,        -- gemini | busca | whatsapp | whatsapp_template
  modelo         text,
  tokens_entrada integer not null default 0,
  tokens_saida   integer not null default 0,
  buscas         integer not null default 0,
  mensagens      integer not null default 0,
  usd            numeric(12, 6) not null default 0,
  brl            numeric(12, 4) not null default 0
);
create index if not exists blog_custos_quando on public.blog_custos (quando);
create index if not exists blog_custos_guia on public.blog_custos (guia_id);
alter table public.blog_custos enable row level security;
revoke all on public.blog_custos from anon, authenticated;
grant select, insert on public.blog_custos to service_role;
grant usage on sequence public.blog_custos_id_seq to service_role;
