-- scripts/f8/arquivar_funis_importacao.sql
--
-- F8, decisão 48: tira do quadro do dia a dia os dois funis de importação.
-- SÓ COM O OK DO RAFAEL. Depende de supabase/migrations/20261201_f8_pipelines_arquivado.sql.
--
-- O que muda: `pipelines.archived_at` de 2 linhas. Nenhum card é tocado.
-- Contagem em 30/11/2026: "Reativação Bling" 1.007 cards (1.007 abertos) e
-- "Valeria - Importação Leads Frios" 998 cards (977 abertos).
--
-- Rode primeiro como está (termina em ROLLBACK e só mostra a contagem). Para gravar,
-- troque o ROLLBACK final por COMMIT.
-- Desfazer: update public.pipelines set archived_at = null where id in (os dois ids abaixo);

BEGIN;
SET LOCAL lock_timeout = '5s';

UPDATE public.pipelines
   SET archived_at = now(), updated_at = now()
 WHERE id IN ('a9487d77-ae93-42fe-89b8-9747d5e9cdf4',   -- Valeria - Importação Leads Frios
              'b2f9c31d-8a47-4e26-95c0-3d7a1f6e8b09')   -- Reativação Bling
   AND archived_at IS NULL;

SELECT p.name, p.archived_at IS NOT NULL AS arquivado,
       count(d.id) AS cards, count(d.id) FILTER (WHERE d.closed_at IS NULL) AS abertos
  FROM public.pipelines p LEFT JOIN public.deals d ON d.pipeline_id = p.id
 WHERE p.id IN ('a9487d77-ae93-42fe-89b8-9747d5e9cdf4', 'b2f9c31d-8a47-4e26-95c0-3d7a1f6e8b09')
 GROUP BY 1, 2;

ROLLBACK;
