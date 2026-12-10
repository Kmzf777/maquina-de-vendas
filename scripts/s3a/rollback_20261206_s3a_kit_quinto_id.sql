-- scripts/s3a/rollback_20261206_s3a_kit_quinto_id.sql
--
-- Desfaz supabase/migrations/20261206_s3a_kit_quinto_id.sql: o kit volta a ser só os quatro ids
-- da decisão KIT de 04/12/2026. Só com o ok do Rafael. Rodar DEPOIS de voltar o código (com o
-- código de cinco ids no ar e o banco com quatro, a venda de kit personalizado ficaria com o card
-- tratado como kit e o `sales.tipo` gravado como pedido).
-- Não mexe em venda já classificada.

begin;
set local lock_timeout = '5s';
set local role postgres;

create or replace function public.fn_bling_produto_e_kit(p_id bigint)
returns boolean language sql immutable as $$
  select coalesce(p_id in (16637692216, 16658150270, 16697411791, 16701798396), false)
$$;

commit;
