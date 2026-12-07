-- scripts/s16/rollback_20261208_s16_alerta_de_ciclo.sql
--
-- Desfaz supabase/migrations/20261208_s16_alerta_de_ciclo.sql: apaga a função de leitura do
-- alerta de ciclo. Não há dado a restaurar (a migração só cria a função). Sem a função, a rota
-- /api/me/alerta-ciclo responde 500; nada mais do CRM depende dela.

begin;
drop function if exists public.alerta_de_ciclo_fatos();
commit;

notify pgrst, 'reload schema';
