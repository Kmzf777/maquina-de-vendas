"""A migração 20261205_s3b_cadencia.sql espelha o código e tem volta (S3b, 05/12/2026).

Aplicada À MÃO, com o ok do Rafael, antes do deploy desta branch. O que este teste trava:
pares (funil, cadência), teto de toques e chaves de ajuste iguais aos do código; a tabela de
fotos; a limpeza das 22 sobreposições antigas (`followjoao_*`) com cópia de segurança; a
recusa de rodar com cadência ligada; e o bloco de reversão.
"""
import re
from pathlib import Path

import pytest

from app.follow_up import cadence_joao as C
from app.follow_up import service as S

SQL = (Path(__file__).resolve().parents[2] / "supabase" / "migrations"
       / "20261205_s3b_cadencia.sql")


@pytest.fixture(scope="module")
def sql():
    return SQL.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def executavel(sql):
    """O SQL sem as linhas de comentário (a reversão mora em comentário)."""
    return "\n".join(l for l in sql.splitlines() if not l.lstrip().startswith("--"))


def test_cada_funil_aceita_exatamente_as_cadencias_do_codigo(executavel):
    for f in C.FUNIS:
        esperado = sorted(c.codigo for c in C.cadencias_do_funil(f.codigo))
        m = re.search(rf"funil\s*=\s*'{f.codigo}'\s+AND\s+cadencia\s+IN\s*\(([^)]*)\)",
                      executavel, re.I)
        if not esperado:
            assert m is None, f.codigo
            continue
        assert m, f.codigo
        assert sorted(t.strip().strip("'") for t in m.group(1).split(",")) == esperado


def test_o_teto_de_toques_bate_com_o_codigo(executavel):
    maior: dict[str, int] = {}
    for f in C.FUNIS:
        for c in C.cadencias_do_funil(f.codigo):
            maior[c.codigo] = max(maior.get(c.codigo, 0), len(c.touches))
    for codigo, n in maior.items():
        if n == 1:
            assert re.search(rf"cadencia = '{codigo}'\s+AND\s+toque = 1", executavel), codigo
        else:
            assert re.search(
                rf"cadencia = '{codigo}'\s+AND\s+toque BETWEEN 1 AND {n}\)", executavel), codigo


def test_as_chaves_de_ajuste_sao_as_do_codigo(executavel):
    m = re.search(r"followup_joao_ajustes_chave_valida CHECK \(\s*chave IN \(([^)]*)\)", executavel)
    assert m
    no_sql = {t.strip().strip("'") for t in m.group(1).split(",")}
    assert no_sql == set(S.AJUSTES_PADRAO) | {"dias_sem_prospeccao_apos_venda"}


def test_zero_so_e_aceito_nas_chaves_que_o_codigo_aceita(executavel):
    m = re.search(r"followup_joao_ajustes_valor_minimo CHECK \((.*?)\);", executavel, re.S)
    assert m
    com_zero = set(re.findall(r"'([a-z_]+)'", m.group(1)))
    assert com_zero == {k for k, v in S.AJUSTES_MINIMO.items() if v == 0}
    assert "valor >= 1" in m.group(1) and "valor >= 0" in m.group(1)


def test_cria_a_tabela_das_fotos_so_com_https(executavel):
    assert "CREATE TABLE IF NOT EXISTS followup_joao_template_midia" in executavel
    assert "header_url LIKE 'https://%'" in executavel
    assert "ENABLE ROW LEVEL SECURITY" in executavel


def test_limpa_as_sobreposicoes_antigas_guardando_copia(executavel):
    """Em 05/12 havia 22 linhas mandando os toques da prospecção para `followjoao_*`. O banco
    sobrepõe o código: sem limpar, a régua nova enviaria os textos antigos."""
    copia = executavel.index("followup_joao_toque_copia_20261205")
    apaga = executavel.index("DELETE FROM followup_joao_toque")
    assert copia < apaga
    assert re.search(r"DELETE FROM followup_joao_toque\s+WHERE cadencia IN \('novo', 'em_conversa', 'proposta'\)",
                     executavel)


def test_recusa_rodar_com_cadencia_ligada_ou_job_pendente(executavel):
    assert "ativa IS TRUE" in executavel and "RAISE EXCEPTION" in executavel
    assert "status IN ('pending', 'processing')" in executavel


def test_nao_liga_nada_e_nao_mexe_em_jobs(executavel):
    assert not re.search(r"ativa\s*=\s*true", executavel, re.I)
    assert not re.search(r"(UPDATE|DELETE FROM|INSERT INTO)\s+follow_up_jobs", executavel, re.I)
    assert not re.search(r"INSERT INTO\s+followup_joao_(cadencia|ajustes)", executavel, re.I)


def test_e_uma_transacao_so(executavel):
    assert executavel.count("BEGIN;") == 1 and executavel.count("COMMIT;") == 1
    assert "lock_timeout" in executavel


def test_tem_o_bloco_de_reversao(sql):
    bloco = sql[sql.index("-- DESFAZER"):]
    for trecho in ("followup_joao_toque_copia_20261205", "DROP TABLE IF EXISTS followup_joao_template_midia",
                   "valor >= 1", "'kit'", "BETWEEN 1 AND 4"):
        assert trecho in bloco, trecho


def test_troca_para_o_papel_dono_das_tabelas(sql, executavel):
    """Achado da sessão da degustação em produção (06/12): as tabelas são do papel `postgres`,
    e `ALTER TABLE` como `supabase_admin` falha. A migração e a reversão trocam de papel
    sozinhas, dentro da transação."""
    corpo = executavel.lower()
    assert corpo.index("begin;") < corpo.index("set local role postgres;") < corpo.index("alter table")
    desfazer = sql[sql.index("-- DESFAZER"):sql.index("-- ── Travas")]
    assert "set local role postgres;" in desfazer.lower()


def test_a_copia_nasce_fechada_para_a_api_publica(executavel):
    """Achado ao aplicar em produção (06/12): tabela criada em `public` nasce com permissão
    para `anon` e `authenticated`, e sem RLS fica legível e alterável pela API. A cópia de
    segurança liga o RLS (sem política: só o dono e o `service_role` leem) e tira as permissões."""
    assert "ALTER TABLE followup_joao_toque_copia_20261205 ENABLE ROW LEVEL SECURITY" in executavel
    assert "REVOKE ALL ON followup_joao_toque_copia_20261205 FROM anon, authenticated" in executavel
