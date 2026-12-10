-- scripts/s14/rollback_20261207_s14_ultima_mensagem_por_lead.sql
--
-- Desfaz supabase/migrations/20261207_s14_ultima_mensagem_por_lead.sql: apaga a função de leitura.
-- Não há dado a restaurar (a migração só cria a função). Com a função apagada, os cards da
-- qualificação ficam sem a prévia da última mensagem (o erro vai para o console do navegador);
-- o resto da tela segue normal.

begin;
drop function if exists public.ultima_mensagem_por_lead(uuid[]);
commit;

notify pgrst, 'reload schema';
