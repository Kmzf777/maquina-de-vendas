-- scripts/representantes/rollback_20261208_representantes.sql
-- Desfaz supabase/migrations/20261208_representantes.sql.
-- ATENÇÃO: apaga a tabela representantes COM os cadastros gravados. Antes, guardar uma cópia:
-- \copy public.representantes to 'representantes.csv' csv header

begin;
drop table if exists public.representantes;
commit;

notify pgrst, 'reload schema';
