-- supabase/migrations/20261210_blog_post_por_video.sql
--
-- Robô do blog, decisões do Rafael de 10/12/2026 (docs/blog-automacao.md):
--   1. o Gemini ASSISTE cada vídeo: colunas assunto (o que o vídeo ensina) e leitura (o que aparece na imagem) em
--      blog_videos; a fala que ele ouve vai para a transcricao que já existe;
--   2. vídeo de curiosidade vira post só dele: tipo "video" em blog_guias.
--
-- NAO E APLICADA PELO DEPLOY. Aplicar à mão, pelo psql do supabase_db, ANTES de subir o serviço do blog com esta
-- versão (o robô grava as colunas novas e o PostgREST recusa coluna que não existe). Reexecutar é seguro.
-- Depois: recarregar o PostgREST com SIGUSR1.

alter table public.blog_videos add column if not exists assunto text;
alter table public.blog_videos add column if not exists leitura text;

alter table public.blog_guias drop constraint if exists blog_guias_tipo_check;
alter table public.blog_guias add constraint blog_guias_tipo_check
  check (tipo in ('novo', 'atualizacao', 'em_alta', 'receita', 'video'));
