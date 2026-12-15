-- supabase/migrations/20261216_feed_agente_fatia2.sql
--
-- Agente de feed, fatias 2 e 3 (backend/app/feed): o trabalho do tipo `criar` (pedido de post novo) nasce sem post,
-- então `feed_trabalhos.post` deixa de ser obrigatório. A chave estrangeira continua valendo para os de ajuste.
-- Contrato: central-claude/docs/agente-feed-contrato-api.md. Vem depois de 20261215_feed_agente.sql.
-- Os estados novos (trabalho: em_andamento, erro; post: publicando, publicado) cabem nas colunas `estado` (text)
-- e os campos novos (laminas_jpg, permalink, publicado_em, erro) ficam dentro de `dados` (jsonb): nada mais muda.
--
-- NAO E APLICADA PELO DEPLOY. Aplicar à mão, pelo psql do supabase_db, ANTES de subir o código das fatias 2 e 3.
-- Reexecutar é seguro. Depois: recarregar o PostgREST com SIGUSR1 (NOTIFY é ignorado na VPS).

alter table public.feed_trabalhos alter column post drop not null;

comment on column public.feed_trabalhos.post is 'id do post no trabalho de ajuste; nulo no pedido de post novo (tipo criar)';
comment on column public.feed_trabalhos.estado is 'pendente | em_andamento | feito | erro';
comment on column public.feed_posts.estado is 'recebido | revisao | ajuste | aprovado | agendado | publicando | publicado | descartado | erro';
