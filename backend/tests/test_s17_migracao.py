"""S17 (07/12/2026): a migração das pesquisas, lida como texto.

O ensaio contra o banco (transação desfeita) fica em
Canastra-Content-Creator/relatorios/crm-investigacao-2026-11-30/S17-ENSAIO-MIGRACAO.sql.
Aqui só o contrato: o que a tabela aceita, quem lê, e que a migração só acrescenta.
"""
from __future__ import annotations

import pathlib
import re

from app.button_flow import pesquisa_perda as pp
from app.leads import motivo_perda as mp
from app.pesquisas import gravacao as g

RAIZ = pathlib.Path(__file__).resolve().parents[2]
SQL = (RAIZ / "supabase/migrations/20261207_s17_pesquisas.sql").read_text(encoding="utf-8")
VOLTA = (RAIZ / "scripts/s17/rollback_20261207_s17_pesquisas.sql").read_text(encoding="utf-8")
CORPO = "\n".join(l for l in SQL.splitlines() if not l.strip().startswith("--")).lower()


def test_so_acrescenta():
    for proibido in ("drop ", "delete from", "truncate ", "alter table public.deals",
                     "alter table public.leads"):
        assert proibido not in CORPO, proibido
    assert not re.search(r"update\s+(public\.)?\w+\s+set", CORPO)
    assert CORPO.strip().startswith("begin;") and CORPO.strip().endswith("commit;")


def test_tabela_e_colunas_que_o_codigo_grava():
    assert "create table if not exists public.pesquisa_respostas" in CORPO
    for coluna in ("lead_id", "deal_id", "vendedor_id", "tipo", "ocasiao", "template", "status",
                   "no_atual", "enviada_em", "respondida_em", "escolha", "motivo_code",
                   "concorrente", "nota", "faixa", "comentario", "observacao", "quer_voltar",
                   "chamar_em", "segmento", "canal"):
        assert re.search(rf"\n\s+{coluna}\s", CORPO), coluna


def test_vocabularios_batem_com_o_codigo():
    for tipo in g.TIPOS:
        assert f"'{tipo}'" in CORPO
    for status in g.STATUS:
        assert f"'{status}'" in CORPO
    for ocasiao in g.OCASIOES:
        assert f"'{ocasiao}'" in CORPO
    assert "avisar_se_mudar" not in CORPO  # H62: condição virou recontato em 15 dias
    for codigo in mp.CODIGOS:
        assert f"'{codigo}'" in CORPO
    for faixa in ("detrator", "neutro", "promotor", "serviu", "mais_ou_menos", "nao_serviu"):
        assert f"'{faixa}'" in CORPO
    assert "nota between 0 and 10" in CORPO


def test_uma_pesquisa_aberta_por_lead_e_tipo():
    assert re.search(r"create unique index if not exists \w+\s+on public\.pesquisa_respostas"
                     r" \(lead_id, tipo\)\s+where status = 'enviada'", CORPO)


def test_so_o_servidor_le_e_grava():
    assert "alter table public.pesquisa_respostas enable row level security" in CORPO
    # service_role herda DELETE das permissões padrão do schema (ensaio de 07/12): tirar tudo
    # e devolver só o que o código usa. Resposta de pesquisa não se apaga.
    assert "revoke all on public.pesquisa_respostas from anon, authenticated, service_role" in CORPO
    assert "grant select, insert, update on public.pesquisa_respostas to service_role" in CORPO


def test_funcoes_de_publico_so_leem():
    for nome in ("pesquisa_perda_publico", "nps_publico"):
        assert f"create or replace function public.{nome}(" in CORPO
        assert f"revoke all on function public.{nome}" in CORPO
        assert f"grant execute on function public.{nome}" in CORPO
    corpo_funcoes = CORPO[CORPO.index("create or replace function"):]
    for proibido in ("insert into", "delete from"):
        assert proibido not in corpo_funcoes
    assert not re.search(r"update\s+(public\.)?\w+\s+set", corpo_funcoes)


def test_publico_da_perda_tem_os_filtros_do_desenho():
    f = CORPO[CORPO.index("function public.pesquisa_perda_publico"):CORPO.index("function public.nps_publico")]
    for trecho in ("[encaminhar\\_humano] lead encaminhado", "encaminhado para arthur",
                   "sent_by = 'seller'", "opt_out", "blacklisted_at", "wrong_number_at",
                   "parar mensagens", "follow_up_jobs", "'followup', 'broadcast', 'campaign', 'automation'",
                   "pesquisa_respostas", "180 days", "status <> 'cancelada'"):
        assert trecho in f, trecho


def test_publico_do_nps_tem_os_filtros_do_desenho():
    f = CORPO[CORPO.index("function public.nps_publico"):]
    for trecho in ("fn_bling_produto_e_kit", "'atacado', 'private_label'", "l.segmento",
                   "14 days", "45 days", "30 days", "quotes", "opt_out", "pesquisa_respostas",
                   "'pos_venda'"):
        assert trecho in f, trecho


def test_no_inicial_da_perda_e_o_do_codigo():
    assert pp.NO_INICIO in g.NO_INICIAL.values()
    assert g.NO_INICIAL["perda"] == pp.NO_INICIO and g.NO_INICIAL["nps"] == g.NO_NOTA


def test_volta_desfaz_tudo():
    v = VOLTA.lower()
    for trecho in ("drop function if exists public.pesquisa_perda_publico",
                   "drop function if exists public.nps_publico",
                   "drop table if exists public.pesquisa_respostas"):
        assert trecho in v
