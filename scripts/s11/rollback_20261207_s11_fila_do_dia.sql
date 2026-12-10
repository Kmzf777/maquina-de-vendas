-- scripts/s11/rollback_20261207_s11_fila_do_dia.sql
--
-- Desfaz supabase/migrations/20261207_s11_fila_do_dia.sql: apaga a função de leitura da fila do dia.
-- Não há dado a restaurar (a migração só cria a função). Com a função apagada, a rota
-- /api/me/fila-do-dia responde 500 e a aba "Fila do dia" mostra "não consegui ler a fila";
-- o quadro e as conversas seguem normais.

begin;
drop function if exists public.fila_do_dia(uuid);
commit;

notify pgrst, 'reload schema';
