-- Volta da migração 20261216_h117_trava_48h (H117, trava 1). Rodar DEPOIS do git revert
-- do código (o worker novo lê a coluna).
alter table public.broadcast_leads drop column if exists liberado_trava_48h;
