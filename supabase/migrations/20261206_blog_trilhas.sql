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
