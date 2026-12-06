-- scripts/f8/desfazer_arquivar_em_atencao.sql
--
-- Desfaz o lote de `arquivar_em_atencao.sql`: cada card volta para a etapa, o `stage` e a data
-- de entrada que tinha, lidos de `public.f8_lote_em_atencao` (gravada pelo próprio lote, antes
-- do arquivamento). SÓ COM O OK DO RAFAEL.
--
-- Só mexe em card que CONTINUA como o lote deixou (fechado, motivo `sem_resposta`, com o texto
-- do lote). Card que o João reabriu ou mudou depois não é tocado.
--
-- O que não volta: os eventos de etapa já gravados na linha do tempo do lead (ida para Perdido e
-- a volta) ficam em `lead_events`. Nenhuma mensagem sai.
--
-- Rode primeiro como está: termina em ROLLBACK e mostra as contagens. Para gravar, troque o
-- ROLLBACK final por COMMIT.

BEGIN;
SET LOCAL lock_timeout = '5s';

-- Passo 0: quantos cards do lote ainda estão como o lote deixou.
SELECT count(*)                                                        AS no_registro_do_lote,
       count(*) FILTER (WHERE d.closed_at IS NOT NULL
                          AND d.lost_reason_code = 'sem_resposta'
                          AND d.lost_reason = 'Arquivado em lote (F8): mais de 30 dias em Em atenção sem resposta')
                                                                       AS ainda_como_o_lote_deixou
  FROM public.f8_lote_em_atencao b
  JOIN deals d ON d.id = b.deal_id;

-- Passo 1: a volta. O gatilho `trg_update_deal_entered_stage_at` reinicia a data de entrada
-- quando a etapa muda; por isso a data original é reposta num segundo UPDATE, sem mexer na etapa.
UPDATE deals d
   SET stage_id = b.stage_id,
       stage = b.stage,
       closed_at = NULL,
       lost_reason_code = NULL,
       lost_competitor = NULL,
       lost_reason = NULL,
       updated_at = now()
  FROM public.f8_lote_em_atencao b
 WHERE d.id = b.deal_id
   AND d.closed_at IS NOT NULL
   AND d.lost_reason_code = 'sem_resposta'
   AND d.lost_reason = 'Arquivado em lote (F8): mais de 30 dias em Em atenção sem resposta';

UPDATE deals d
   SET entered_stage_at = b.entered_stage_at
  FROM public.f8_lote_em_atencao b
 WHERE d.id = b.deal_id
   AND d.stage_id = b.stage_id
   AND d.closed_at IS NULL
   AND d.entered_stage_at IS DISTINCT FROM b.entered_stage_at;

-- Passo 2: conferência.
SELECT p.name AS funil, s.label AS etapa, d.stage, count(*) AS cards
  FROM public.f8_lote_em_atencao b
  JOIN deals d ON d.id = b.deal_id
  JOIN pipelines p ON p.id = d.pipeline_id
  JOIN pipeline_stages s ON s.id = d.stage_id
 GROUP BY 1, 2, 3 ORDER BY 1, 2, 3;

ROLLBACK;
