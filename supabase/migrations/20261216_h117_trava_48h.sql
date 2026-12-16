-- H117 (16/12/2026), trava 1: "enviar mesmo assim" no disparo em massa.
-- O worker pula quem recebeu toque automático do João nas últimas 48 h; a linha com
-- liberado_trava_48h = true passa. Coluna nova, com padrão falso: nada muda para as
-- linhas que já existem.
-- Volta: scripts/s3b/rollback_20261216_h117_trava_48h.sql
alter table public.broadcast_leads
  add column if not exists liberado_trava_48h boolean not null default false;
