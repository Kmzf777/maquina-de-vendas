-- supabase/migrations/20261205_s3b_cadencia.sql
--
-- Cadência nova do João (sessão S3b, 05/12/2026). Decisões: A3, A4, P4, D5, N43, K1, E15,
-- E18 a E22 (DECISOES.md). Desenho: relatorios/crm-investigacao-2026-11-30/S3B-desenho-cadencia.md.
--
-- NÃO É APLICADA PELO DEPLOY. Aplicar À MÃO, com o ok do Rafael, ANTES de subir o código
-- desta branch, pelo psql do supabase_db. Depois: `NOTIFY pgrst, 'reload schema'` (já vai no fim).
--
-- O QUE FAZ
--   1. Alarga os CHECKs de `followup_joao_cadencia` e `followup_joao_toque` para a régua nova:
--      o kit sai dos funis de Reposição e entra no funil `degustacao`; Em conversa e Proposta
--      passam a ter até 3 toques; o kit, 3.
--   2. Alarga `followup_joao_ajustes`: chaves novas, e zero aceito só nas chaves liga/desliga.
--   3. Cria `followup_joao_template_midia` (URL pública da foto de cada template com imagem).
--   4. Guarda uma cópia de `followup_joao_toque` e APAGA as sobreposições da prospecção.
--      Em 05/12/2026 eram 22 linhas mandando os toques de Novo, Em conversa e Proposta para os
--      templates antigos `followjoao_*`. O banco sobrepõe o código: sem apagar, a régua nova
--      enviaria os textos antigos.
--
-- O QUE NÃO FAZ: não liga cadência nenhuma, não grava ajuste, não toca em `follow_up_jobs`
-- (os 638 jobs cancelados em 30/11 continuam cancelados), não cria template na Meta.
--
-- TRAVAS: a transação aborta se houver cadência ligada ou job `joao_*` pendente. A régua só
-- muda com tudo parado.
--
-- DESFAZER (rodar inteiro, numa transação; só é seguro com as cadências desligadas):
--   BEGIN;
--   SET LOCAL ROLE postgres;
--   DELETE FROM followup_joao_toque WHERE cadencia IN ('novo', 'em_conversa', 'proposta');
--   DELETE FROM followup_joao_cadencia WHERE funil = 'degustacao';
--   DELETE FROM followup_joao_toque WHERE funil = 'degustacao' OR (cadencia = 'kit' AND toque > 2);
--   DELETE FROM followup_joao_ajustes
--    WHERE chave NOT IN ('teto_diario_disparos', 'adiamento_estoque_dias', 'dias_sem_prospeccao_apos_venda');
--   ALTER TABLE followup_joao_cadencia DROP CONSTRAINT IF EXISTS followup_joao_cadencia_par_valido;
--   ALTER TABLE followup_joao_cadencia ADD CONSTRAINT followup_joao_cadencia_par_valido CHECK (
--        (funil = 'atacado'                 AND cadencia IN ('novo', 'em_conversa', 'proposta'))
--     OR (funil = 'private_label'           AND cadencia IN ('novo', 'em_conversa', 'proposta'))
--     OR (funil = 'reposicao_atacado'       AND cadencia IN ('reposicao', 'em_atencao', 'kit'))
--     OR (funil = 'reposicao_private_label' AND cadencia IN ('reposicao', 'em_atencao', 'kit')));
--   ALTER TABLE followup_joao_toque DROP CONSTRAINT IF EXISTS followup_joao_toque_dentro_da_cadencia;
--   ALTER TABLE followup_joao_toque ADD CONSTRAINT followup_joao_toque_dentro_da_cadencia CHECK (
--        (cadencia = 'novo'        AND toque BETWEEN 1 AND 3)
--     OR (cadencia = 'em_conversa' AND toque BETWEEN 1 AND 4)
--     OR (cadencia = 'proposta'    AND toque BETWEEN 1 AND 4)
--     OR (cadencia = 'reposicao'   AND toque BETWEEN 1 AND 4)
--     OR (cadencia = 'em_atencao'  AND toque = 1)
--     OR (cadencia = 'kit'         AND toque BETWEEN 1 AND 2));
--   INSERT INTO followup_joao_toque SELECT * FROM followup_joao_toque_copia_20261205
--     ON CONFLICT DO NOTHING;
--   ALTER TABLE followup_joao_ajustes DROP CONSTRAINT IF EXISTS followup_joao_ajustes_valor_minimo;
--   ALTER TABLE followup_joao_ajustes DROP CONSTRAINT IF EXISTS followup_joao_ajustes_chave_valida;
--   ALTER TABLE followup_joao_ajustes ADD CONSTRAINT followup_joao_ajustes_chave_valida CHECK (
--     chave IN ('teto_diario_disparos', 'adiamento_estoque_dias', 'dias_sem_prospeccao_apos_venda'));
--   ALTER TABLE followup_joao_ajustes ADD CONSTRAINT followup_joao_ajustes_valor_positivo CHECK (valor >= 1);
--   DROP TABLE IF EXISTS followup_joao_template_midia;
--   DROP TABLE IF EXISTS followup_joao_toque_copia_20261205;
--   COMMIT;
--   NOTIFY pgrst, 'reload schema';
--   (e voltar o código para a versão anterior: o código novo não funciona com os CHECKs antigos)

BEGIN;
SET LOCAL lock_timeout = '5s';
-- As tabelas são do papel `postgres` (achado em produção, 06/12): pode aplicar como
-- `supabase_admin`, a migração troca de papel sozinha e só dentro desta transação.
SET LOCAL ROLE postgres;

-- ── Travas ────────────────────────────────────────────────────────────────────────
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM followup_joao_cadencia WHERE ativa IS TRUE) THEN
    RAISE EXCEPTION 'Há cadência do João ligada: desligue todas antes de aplicar a régua nova.';
  END IF;
  IF EXISTS (SELECT 1 FROM follow_up_jobs
              WHERE job_type LIKE 'joao\_%' AND status IN ('pending', 'processing')) THEN
    RAISE EXCEPTION 'Há job joao_* pendente: a régua só muda com a fila vazia.';
  END IF;
  IF EXISTS (SELECT 1 FROM followup_joao_cadencia
              WHERE cadencia = 'kit' AND funil <> 'degustacao') THEN
    RAISE EXCEPTION 'Há linha de kit nos funis de Reposição: revise antes (o kit mudou de funil).';
  END IF;
END $$;

-- ── 4 (primeiro, porque o CHECK novo de toques é mais estreito): cópia e limpeza ────────
CREATE TABLE IF NOT EXISTS followup_joao_toque_copia_20261205 AS
  SELECT * FROM followup_joao_toque;
-- Tabela criada em `public` nasce com permissão para `anon`/`authenticated`: sem RLS ficaria
-- legível e alterável pela API pública. RLS ligado e sem política = só dono e service_role.
ALTER TABLE followup_joao_toque_copia_20261205 ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON followup_joao_toque_copia_20261205 FROM anon, authenticated;

DELETE FROM followup_joao_toque
 WHERE cadencia IN ('novo', 'em_conversa', 'proposta');
DELETE FROM followup_joao_toque
 WHERE cadencia = 'kit';

-- ── 1. Pares (funil, cadência) e teto de toques ─────────────────────────────────────
ALTER TABLE followup_joao_cadencia
  DROP CONSTRAINT IF EXISTS followup_joao_cadencia_par_valido;
ALTER TABLE followup_joao_cadencia
  ADD CONSTRAINT followup_joao_cadencia_par_valido CHECK (
       (funil = 'atacado'                 AND cadencia IN ('novo', 'em_conversa', 'proposta'))
    OR (funil = 'private_label'           AND cadencia IN ('novo', 'em_conversa', 'proposta'))
    OR (funil = 'reposicao_atacado'       AND cadencia IN ('reposicao', 'em_atencao'))
    OR (funil = 'reposicao_private_label' AND cadencia IN ('reposicao', 'em_atencao'))
    OR (funil = 'degustacao'              AND cadencia IN ('kit'))
  );

ALTER TABLE followup_joao_toque
  DROP CONSTRAINT IF EXISTS followup_joao_toque_dentro_da_cadencia;
ALTER TABLE followup_joao_toque
  ADD CONSTRAINT followup_joao_toque_dentro_da_cadencia CHECK (
       (cadencia = 'novo'        AND toque BETWEEN 1 AND 3)
    OR (cadencia = 'em_conversa' AND toque BETWEEN 1 AND 3)
    OR (cadencia = 'proposta'    AND toque BETWEEN 1 AND 3)
    OR (cadencia = 'reposicao'   AND toque BETWEEN 1 AND 4)
    OR (cadencia = 'em_atencao'  AND toque = 1)
    OR (cadencia = 'kit'         AND toque BETWEEN 1 AND 3)
  );

-- ── 2. Ajustes: chaves novas; zero só nas chaves liga/desliga ───────────────────────
ALTER TABLE followup_joao_ajustes
  DROP CONSTRAINT IF EXISTS followup_joao_ajustes_chave_valida;
ALTER TABLE followup_joao_ajustes
  ADD CONSTRAINT followup_joao_ajustes_chave_valida CHECK (
    chave IN ('teto_diario_disparos', 'adiamento_estoque_dias', 'dias_sem_prospeccao_apos_venda',
              'terceiro_toque', 'base_fria_dias', 'abertura_automatica',
              'abertura_piloto_por_dia', 'abertura_hora_inicio', 'abertura_hora_fim',
              'teto_diario_ligado', 'em_atencao_para_perdido', 'em_atencao_dias')
  );

ALTER TABLE followup_joao_ajustes
  DROP CONSTRAINT IF EXISTS followup_joao_ajustes_valor_positivo;
ALTER TABLE followup_joao_ajustes
  DROP CONSTRAINT IF EXISTS followup_joao_ajustes_valor_minimo;
ALTER TABLE followup_joao_ajustes
  ADD CONSTRAINT followup_joao_ajustes_valor_minimo CHECK (
    valor >= 1
    OR (valor >= 0 AND chave IN ('terceiro_toque', 'abertura_automatica', 'abertura_hora_inicio',
                                 'teto_diario_ligado', 'em_atencao_para_perdido'))
  );

-- ── 3. Foto dos templates com cabeçalho de imagem (R2) ──────────────────────────────
CREATE TABLE IF NOT EXISTS followup_joao_template_midia (
  template_name  text        NOT NULL,
  header_url     text        NOT NULL,
  atualizado_por text,
  updated_at     timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (template_name),
  CONSTRAINT followup_joao_template_midia_https CHECK (header_url LIKE 'https://%')
);
ALTER TABLE followup_joao_template_midia ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS followup_joao_template_midia_select ON followup_joao_template_midia;
CREATE POLICY followup_joao_template_midia_select ON followup_joao_template_midia
  FOR SELECT TO authenticated, service_role USING (true);
DROP TRIGGER IF EXISTS followup_joao_template_midia_set_updated_at ON followup_joao_template_midia;
CREATE TRIGGER followup_joao_template_midia_set_updated_at
  BEFORE UPDATE ON followup_joao_template_midia
  FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

COMMENT ON TABLE followup_joao_template_midia IS
  'S3b (05/12/2026): URL pública da foto de cada template da cadência do João com cabeçalho '
  'de imagem. Sem linha aqui, o toque com foto não sai e a API não deixa ligar a cadência.';

COMMIT;
NOTIFY pgrst, 'reload schema';
