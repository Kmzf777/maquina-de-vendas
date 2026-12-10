-- supabase/migrations/20261205_s5_lead_bom_segmento.sql
--
-- S5 (05/12/2026): "lead bom" marcado pelo vendedor (M1, E25) e segmento manual soberano (M4).
--
-- O que cria (só acrescenta; nenhum dado existente é alterado ou apagado):
--   1. leads.lead_bom / lead_bom_em / lead_bom_por: a marcação, quando e quem.
--   2. leads.segmento_fonte ('manual' | 'automatico' | NULL = nunca carimbado) / segmento_por /
--      segmento_em: a origem do segmento.
--   3. Gatilho trg_leads_segmento_manual: depois de uma troca MANUAL, nenhuma escrita automática
--      (Valéria, botões, repasse, reset do lead) muda o segmento. Escrita manual = a que grava
--      segmento_fonte = 'manual' com um segmento_em NOVO (é o que faz
--      backend/app/leads/segmento_manual.py). Escrita automática que muda o segmento de um lead
--      sem troca manual é carimbada como 'automatico'. As outras colunas do mesmo UPDATE gravam
--      normalmente.
--      Como a troca manual grava em leads.segmento, tudo que já lê esse campo (analytics.dim_lead,
--      vw_leads, fct_vendas, vw_funil_mes, fn_lead_b2b, /trafego, varredura de conversões) passa
--      a respeitar o manual sem ser reescrito.
--   4. ad_conversions.stage aceita 'lead_bom' (etapa própria do sinal; nada é enviado enquanto
--      CONVERSIONS_LEAD_BOM_ENABLED estiver desligada).
--   5. analytics.vw_lead_classificacao: uma linha por lead com segmento, origem e lead bom, para
--      cruzar por lead_id com qualquer outra view. View nova, em vez de mexer na dim_lead, para
--      não depender da ordem das migrações da F8 (que ainda não foram aplicadas).
--
-- Brinde não é segmento (A2/R4): fica dentro de private label. Não há coluna nem valor novo para ele.
--
-- NAO E APLICADA PELO DEPLOY. Aplicar à mão, pelo psql do supabase_db, como supabase_admin (a view
-- do item 5 fica no schema analytics, que é dele), ANTES de ligar qualquer coisa. O código novo
-- aceita o banco sem esta migração: as rotas respondem 503 e a tela esconde os controles.
-- Reexecutar é seguro. Depois: recarregar o cache do PostgREST com SIGUSR1.
-- Desfazer: bloco DESFAZER no fim do arquivo.

BEGIN;
SET LOCAL lock_timeout = '5s';

-- ── 1 e 2. Colunas ──────────────────────────────────────────────────────────
ALTER TABLE public.leads ADD COLUMN IF NOT EXISTS lead_bom boolean NOT NULL DEFAULT false;
ALTER TABLE public.leads ADD COLUMN IF NOT EXISTS lead_bom_em timestamptz;
ALTER TABLE public.leads ADD COLUMN IF NOT EXISTS lead_bom_por text;
ALTER TABLE public.leads ADD COLUMN IF NOT EXISTS segmento_fonte text;
ALTER TABLE public.leads ADD COLUMN IF NOT EXISTS segmento_por text;
ALTER TABLE public.leads ADD COLUMN IF NOT EXISTS segmento_em timestamptz;

ALTER TABLE public.leads DROP CONSTRAINT IF EXISTS leads_segmento_fonte_check;
ALTER TABLE public.leads ADD CONSTRAINT leads_segmento_fonte_check
  CHECK (segmento_fonte IS NULL OR segmento_fonte IN ('manual', 'automatico'));

COMMENT ON COLUMN public.leads.lead_bom IS
  'S5 (05/12/2026): "lead bom" marcado pelo vendedor ou por administrador no atendimento (M1). Histórico em lead_events (event_type = lead_bom).';
COMMENT ON COLUMN public.leads.segmento_fonte IS
  'S5 (05/12/2026): manual = reclassificado por vendedor/administrador (soberano, M4); automatico = Valéria, botões ou repasse; NULL = gravado antes desta coluna.';

-- ── 3. Segmento manual é soberano ───────────────────────────────────────────
CREATE OR REPLACE FUNCTION public.fn_leads_segmento_manual()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.segmento_fonte = 'manual' THEN
    -- Só outra escrita manual (fonte 'manual' + carimbo novo) pode mudar o segmento.
    IF NEW.segmento_fonte = 'manual' AND NEW.segmento_em IS DISTINCT FROM OLD.segmento_em THEN
      RETURN NEW;
    END IF;
    NEW.segmento := OLD.segmento;
    NEW.segmento_fonte := OLD.segmento_fonte;
    NEW.segmento_por := OLD.segmento_por;
    NEW.segmento_em := OLD.segmento_em;
    RETURN NEW;
  END IF;
  -- Sem troca manual: escrita que muda o segmento sem dizer a fonte é automática.
  IF NEW.segmento IS DISTINCT FROM OLD.segmento
     AND NEW.segmento_fonte IS NOT DISTINCT FROM OLD.segmento_fonte THEN
    NEW.segmento_fonte := CASE WHEN NEW.segmento IS NULL THEN NULL ELSE 'automatico' END;
    NEW.segmento_por := NULL;
    NEW.segmento_em := now();
  END IF;
  RETURN NEW;
END $$;

DROP TRIGGER IF EXISTS trg_leads_segmento_manual ON public.leads;
CREATE TRIGGER trg_leads_segmento_manual
  BEFORE UPDATE OF segmento, segmento_fonte, segmento_por, segmento_em
  ON public.leads
  FOR EACH ROW EXECUTE FUNCTION public.fn_leads_segmento_manual();

-- ── 4. Etapa lead_bom na fila de conversões ─────────────────────────────────
ALTER TABLE public.ad_conversions DROP CONSTRAINT IF EXISTS ad_conversions_stage_check;
ALTER TABLE public.ad_conversions ADD CONSTRAINT ad_conversions_stage_check
  CHECK (stage IN ('lead', 'qualified', 'opportunity', 'purchase', 'lead_bom'));

-- ── 5. View de classificação ────────────────────────────────────────────────
CREATE OR REPLACE VIEW analytics.vw_lead_classificacao WITH (security_invoker = true) AS
SELECT
  l.id AS lead_id,
  l.segmento,
  l.segmento_fonte,
  l.segmento_por,
  l.segmento_em,
  l.lead_bom,
  l.lead_bom_em,
  l.lead_bom_por,
  l.ja_era_cliente
FROM public.leads l;

COMMENT ON VIEW analytics.vw_lead_classificacao IS
  'S5 (05/12/2026). Uma linha por lead: segmento (o manual já vence, pois é gravado em leads.segmento e protegido por gatilho), a origem dele (manual | automatico | NULL = antigo) e a marcação de lead bom. Cruze por lead_id com dim_lead, vw_leads ou fct_vendas.';

DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'consulta_ro') THEN
    GRANT SELECT ON analytics.vw_lead_classificacao TO consulta_ro;
  END IF;
END $$;

COMMIT;

-- DESFAZER (rodar à mão, como supabase_admin; só depois de desligar CONVERSIONS_LEAD_BOM_ENABLED
-- e de voltar o código). Apaga as marcações e a origem do segmento; leads.segmento fica como está.
--
-- BEGIN;
-- SET LOCAL lock_timeout = '5s';
-- DROP VIEW IF EXISTS analytics.vw_lead_classificacao;
-- DROP TRIGGER IF EXISTS trg_leads_segmento_manual ON public.leads;
-- DROP FUNCTION IF EXISTS public.fn_leads_segmento_manual();
-- -- Só volta o CHECK antigo se nenhuma linha lead_bom tiver entrado na fila:
-- --   select count(*) from public.ad_conversions where stage = 'lead_bom';
-- ALTER TABLE public.ad_conversions DROP CONSTRAINT IF EXISTS ad_conversions_stage_check;
-- ALTER TABLE public.ad_conversions ADD CONSTRAINT ad_conversions_stage_check
--   CHECK (stage IN ('lead', 'qualified', 'opportunity', 'purchase'));
-- ALTER TABLE public.leads DROP CONSTRAINT IF EXISTS leads_segmento_fonte_check;
-- ALTER TABLE public.leads DROP COLUMN IF EXISTS lead_bom, DROP COLUMN IF EXISTS lead_bom_em,
--   DROP COLUMN IF EXISTS lead_bom_por, DROP COLUMN IF EXISTS segmento_fonte,
--   DROP COLUMN IF EXISTS segmento_por, DROP COLUMN IF EXISTS segmento_em;
-- COMMIT;
