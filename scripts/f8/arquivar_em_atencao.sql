-- scripts/f8/arquivar_em_atencao.sql
--
-- F8, decisões 47 e 48: card parado em "Em atenção" há mais de 30 dias, nos funis de
-- prospecção do João, vira Perdido com motivo `sem_resposta`. SÓ COM O OK DO RAFAEL.
--
-- NÃO RODAR AGORA. Decisão N9 do Rafael (reafirmada na validação de 04/12/2026): este lote só
-- entra junto com a cadência nova, com o alerta que obriga o João a marcar o motivo. Ele NÃO faz
-- parte do deploy conjunto F2+F6+F8 nem dos acertos que vêm logo depois.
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
-- mensagem recente do lead. A contagem anda com o tempo (em 04/12/2026 já eram 473 vencidos e
-- 239 no lote): refazer a simulação no dia.
--
-- O que NÃO acontece: nenhuma mensagem sai. O UPDATE é direto na tabela, então o evento
-- `deal_closed_lost` (que alimenta automações e a pesquisa de perda) NÃO é emitido. Os gatilhos
-- de `deals` só gravam a linha do tempo (`lead_events.etapa`) e `entered_stage_at`. A cadência do
-- João está pausada (decisão 1) e o passo 0 confere que não há job pendente para estes leads.
--
-- Rode primeiro como está: termina em ROLLBACK e mostra as contagens. Para gravar, troque o
-- ROLLBACK final por COMMIT.
--
-- Desfazer: `scripts/f8/desfazer_arquivar_em_atencao.sql`. Antes de arquivar, o passo 2 guarda
-- em `public.f8_lote_em_atencao` a etapa, o `stage` e a data de entrada de CADA card do lote, e
-- o desfazer devolve exatamente esses valores. (Até 05/12/2026 o desfazer escrito aqui gravava
-- um `stage` fixo, e o valor original é `em_atencao` em 631 de 634 cards: a validação de 04/12
-- pegou.) A tabela não tem dado de cliente: só ids de card e de lead. Fica fechada para a API
-- (RLS ligado, sem permissão para `anon` e `authenticated`).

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

-- Passo 2: guarda o estado de cada card do lote, para o desfazer devolver o que era.
CREATE TABLE IF NOT EXISTS public.f8_lote_em_atencao (
    deal_id          uuid PRIMARY KEY,
    lead_id          uuid,
    pipeline_id      uuid,
    stage_id         uuid,
    stage            text,
    entered_stage_at timestamptz,
    arquivado_em     timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE public.f8_lote_em_atencao ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.f8_lote_em_atencao FROM anon, authenticated;

INSERT INTO public.f8_lote_em_atencao (deal_id, lead_id, pipeline_id, stage_id, stage, entered_stage_at)
SELECT d.id, d.lead_id, d.pipeline_id, d.stage_id, d.stage, d.entered_stage_at
  FROM f8_em_atencao e JOIN deals d ON d.id = e.deal_id
 WHERE NOT e.comprou AND e.teve_humano AND NOT e.lead_falou_30d
ON CONFLICT (deal_id) DO NOTHING;

SELECT b.deal_id, b.lead_id, b.stage, b.entered_stage_at
  FROM public.f8_lote_em_atencao b
 WHERE b.deal_id IN (SELECT deal_id FROM f8_em_atencao)
 ORDER BY b.entered_stage_at;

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
