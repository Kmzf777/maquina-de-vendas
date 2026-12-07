-- scripts/s17/rollback_20261207_s17_pesquisas.sql
-- Desfaz supabase/migrations/20261207_s17_pesquisas.sql.
-- ATENÇÃO: apaga a tabela pesquisa_respostas COM as respostas gravadas. Antes de rodar depois
-- de qualquer envio, guardar uma cópia: \copy public.pesquisa_respostas to 'pesquisa_respostas.csv' csv header

begin;
drop function if exists public.pesquisa_perda_publico(timestamptz);
drop function if exists public.nps_publico(timestamptz);
drop table if exists public.pesquisa_respostas;
commit;

notify pgrst, 'reload schema';
