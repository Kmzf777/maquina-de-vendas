-- scripts/f8/arquivar_em_atencao.sql
--
-- F8, decisões 47 e 48: card parado em "Em atenção" há mais de 30 dias, nos funis de
-- prospecção do João, vira Perdido com motivo `sem_resposta`. SÓ COM O OK DO RAFAEL.
--
-- Quem ENTRA no lote (todas as condições):
--   - funil "João - Atacado" ou "João - Private Label", etapa `em_atencao`, card aberto;
--   - na etapa há mais de 30 dias;
--   - o lead JÁ recebeu mensagem digitada pelo vendedor (houve tentativa humana);
--   - o lead não escreveu nos últimos 30 dias;
--   - o lead não tem venda válida (quem comprou vai para Ganho, não para Perdido:
--     backend/scripts/f8_fechar_cards_de_quem_comprou.py).
-- Quem FICA de fora e sai numa lista para a fila da F5 (decisão 48): o card vencido cujo lead
--   nunca recebeu mensagem digitada pelo vendedor. Ele merece uma tentativa antes de ser perdido.
--
-- Contagem em 30/11/2026: 634 cards em "Em atenção"; 394 há mais de 30 dias; desses,
-- 171 entram no lote, 210 vão para a lista de tentativa, 9 são de quem comprou e 4 têm
-- mensagem recente do lead.
--
-- O que NÃO acontece: nenhuma mensagem sai. O UPDATE é direto na tabela, então o evento
-- `deal_closed_lost` (que alimenta automações e a pesquisa de perda) NÃO é emitido. Os gatilhos
-- de `deals` só gravam a linha do tempo (`lead_events.etapa`) e `entered_stage_at`. A cadência do
-- João está pausada (decisão 1) e o passo 0 confere que não há job pendente para estes leads.
--
-- Rode primeiro como está: termina em ROLLBACK e mostra as contagens. Para gravar, troque o
-- ROLLBACK final por COMMIT. Guarde a saída do passo 2 (ids do lote) antes de gravar.
--
-- Desfazer (os cards do lote levam o mesmo `closed_at` e o texto abaixo em `lost_reason`):
--   update deals d set stage_id = s.id, stage = 'novo', closed_at = null, lost_reason = null,
--          lost_reason_code = null, updated_at = now()
--     from pipeline_stages s
--    where s.pipeline_id = d.pipeline_id and s.key = 'em_atencao'
--      and d.lost_reason = 'Arquivado em lote (F8): mais de 30 dias em Em atenção sem resposta';
--   (o gatilho de etapa reinicia `entered_stage_at`: a data original de entrada em "Em atenção"
--    fica só em lead_events.)

BEGIN;
SET LOCAL lock_timeout = '5s';

CREATE TEMP TABLE f8_em_atencao ON COMMIT DROP AS
SELECT d.id AS deal_id, d.lead_id, d.pipeline_id, d.entered_stage_at,
       EXISTS (SELECT 1 FROM messages m
                WHERE m.lead_id = d.lead_id AND m.sent_by = 'seller'
                  AND COALESCE(m.message_type, '') <> 'reaction') AS teve_humano,
       EXISTS (SELECT 1 FROM sales v
                WHERE v.lead_id = d.lead_id AND v.status IS DISTINCT FROM 'cancelada') AS comprou,
       COALESCE((SELECT max(m.created_at) FROM messages m
                  WHERE m.lead_id = d.lead_id AND m.role = 'user') > now() - interval '30 days',
                false) AS lead_falou_30d
  FROM deals d
  JOIN pipeline_stages s ON s.id = d.stage_id
 WHERE d.pipeline_id IN ('9706a14a-3d9a-413b-bceb-26838fc2cc45',   -- João - Atacado
                         '24fb6ce8-6b7b-4612-970d-8debb8c041b7')   -- João - Private Label
   AND s.key = 'em_atencao'
   AND d.closed_at IS NULL
   AND d.entered_stage_at < now() - interval '30 days';

-- Passo 0: contagem e trava de segurança.
SELECT count(*)                                                          AS vencidos_30d,
       count(*) FILTER (WHERE comprou)                                   AS de_quem_comprou,
       count(*) FILTER (WHERE NOT comprou AND NOT teve_humano)           AS lista_de_tentativa,
       count(*) FILTER (WHERE NOT comprou AND teve_humano AND lead_falou_30d) AS lead_falou_recente,
       count(*) FILTER (WHERE NOT comprou AND teve_humano AND NOT lead_falou_30d) AS entram_no_lote
  FROM f8_em_atencao;

SELECT count(*) AS jobs_pendentes_destes_leads   -- esperado: 0 (cadência pausada)
  FROM follow_up_jobs j
 WHERE j.status IN ('pending', 'processing')
   AND j.lead_id IN (SELECT lead_id FROM f8_em_atencao);

-- Passo 1: lista de tentativa para a fila da F5 (nunca receberam mensagem do vendedor).
SELECT e.lead_id, p.name AS funil, e.entered_stage_at::date AS em_atencao_desde
  FROM f8_em_atencao e JOIN pipelines p ON p.id = e.pipeline_id
 WHERE NOT e.comprou AND NOT e.teve_humano
 ORDER BY e.entered_stage_at;

-- Passo 2: ids do lote (guardar antes de gravar).
SELECT e.deal_id, e.lead_id
  FROM f8_em_atencao e
 WHERE NOT e.comprou AND e.teve_humano AND NOT e.lead_falou_30d
 ORDER BY e.entered_stage_at;

-- Passo 3: o arquivamento.
UPDATE deals d
   SET stage_id = s.id,
       stage = 'perdido',
       closed_at = now(),
       lost_reason_code = 'sem_resposta',
       lost_competitor = NULL,
       lost_reason = 'Arquivado em lote (F8): mais de 30 dias em Em atenção sem resposta',
       updated_at = now()
  FROM f8_em_atencao e
  JOIN pipeline_stages s ON s.pipeline_id = e.pipeline_id AND s.key = 'fechado_perdido'
 WHERE d.id = e.deal_id
   AND NOT e.comprou AND e.teve_humano AND NOT e.lead_falou_30d;

-- Passo 4: conferência.
SELECT p.name AS funil, s.label AS etapa, count(*) AS cards
  FROM deals d JOIN pipelines p ON p.id = d.pipeline_id JOIN pipeline_stages s ON s.id = d.stage_id
 WHERE d.id IN (SELECT deal_id FROM f8_em_atencao)
 GROUP BY 1, 2 ORDER BY 1, 2;

ROLLBACK;
