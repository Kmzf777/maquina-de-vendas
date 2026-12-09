-- scripts/s16/rollback_20261209_s16b_avisos_em_atencao.sql
--
-- Desfaz supabase/migrations/20261209_s16b_avisos_em_atencao.sql: apaga as duas tabelas do pop-up
-- "Em atenção" (e os avisos e "vistos" gravados nelas). Os cards movidos para "Em atenção" e os
-- cards criados pelo João continuam onde estão. Desligar antes EM_ATENCAO_ALERTA e tirar o pop-up
-- do ar (git revert), senão a rota responde 500.

begin;
drop table if exists public.avisos_em_atencao_vistos;
drop table if exists public.avisos_em_atencao;
commit;

notify pgrst, 'reload schema';
