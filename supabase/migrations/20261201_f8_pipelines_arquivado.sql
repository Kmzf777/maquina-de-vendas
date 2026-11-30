-- supabase/migrations/20261201_f8_pipelines_arquivado.sql
--
-- Frente F8 (30/11/2026), decisão 48: "funis de importação saem do quadro".
--
-- Só cria a coluna. `archived_at` preenchido = funil de arquivo: some do seletor do Kanban
-- (frontend/src/lib/pipelines-quadro.ts), mas continua existindo para disparos, automações,
-- o bot de reativação e as consultas. Nenhum card é movido, fechado ou apagado.
--
-- Esta migration NÃO arquiva funil nenhum. Marcar "Valeria - Importação Leads Frios" e
-- "Reativação Bling" é o passo seguinte, em scripts/f8/arquivar_funis_importacao.sql, só com
-- o ok do Rafael.
--
-- NAO E APLICADA PELO DEPLOY. Aplicar à mão, pelo psql do supabase_db, ANTES do push do
-- frontend (o frontend novo aceita o banco sem a coluna: nada é escondido).
-- Reexecutar é seguro. Depois: recarregar o cache do PostgREST com SIGUSR1.
-- Desfazer: ALTER TABLE public.pipelines DROP COLUMN archived_at;

BEGIN;
SET LOCAL lock_timeout = '5s';

ALTER TABLE public.pipelines ADD COLUMN IF NOT EXISTS archived_at timestamptz;

COMMENT ON COLUMN public.pipelines.archived_at IS
  'F8 (30/11/2026): preenchido = funil de arquivo, fora do seletor do Kanban. Não afeta disparos, automações nem consultas.';

COMMIT;
