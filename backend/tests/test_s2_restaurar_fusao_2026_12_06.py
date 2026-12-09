"""Restauração de UMA fusão de duplicados (S2, 06/12/2026).

A fusão (`scripts/leads/mesclar_duplicados_telefone.py`) não tinha desfazer. Ela grava no banco
um evento `mesclagem` com o lead duplicado inteiro e a lista do que moveu, e no backup JSON o
estado anterior do lead que fica. `scripts/leads/restaurar_fusao_telefone.py` monta, a partir
disso, o SQL que devolve tudo. Aqui só a montagem (pura); a prova com banco de verdade foi o
ensaio de 06/12 no banco de rascunho (ver o cabeçalho do script).
"""
import importlib.util
from pathlib import Path

import pytest

_ARQ = Path(__file__).resolve().parents[2] / "scripts" / "leads" / "restaurar_fusao_telefone.py"
_spec = importlib.util.spec_from_file_location("_restaurar_fusao", _ARQ)
r = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(r)

S = "11111111-1111-4111-8111-111111111111"
D = "22222222-2222-4222-8222-222222222222"
C_DE = "33333333-3333-4333-8333-333333333333"
C_PARA = "44444444-4444-4444-8444-444444444444"
M1 = "55555555-5555-4555-8555-555555555555"
DEAL = "66666666-6666-4666-8666-666666666666"
JOB = "77777777-7777-4777-8777-777777777777"

EVENTO = {
    "duplicado": {"id": D, "phone": "34999990000", "name": "Fulano", "calculada": "x"},
    "motivo": "telefone canonico 5534999990000",
    "movidos": {
        "deals": [DEAL],
        "messages": [M1],
        "lead_tags": [{"tag_id": "t-1"}],
        "conversas_fundidas": [{"de": C_DE, "para": C_PARA, "para_antes": {"id": C_PARA, "status": "active", "lead_id": S}}],
        "conversas_apagadas": [{"id": C_DE, "lead_id": D, "status": "active"}],
        "messages_fundidas": [{"id": M1, "de": C_DE, "lead_id": D}],
        "sales_reapontadas": [{"id": "s-1", "de": C_DE}],
        "broadcast_leads_apagados": [{"id": "b-1", "lead_id": D, "broadcast_id": "bb"}],
        "follow_up_jobs_cancelados": [JOB],
    },
}
ANTES = {"id": S, "phone": "5534999990000", "name": "Fulano", "calculada": "y"}
BACKUP = {"follow_up_jobs": [{"id": JOB, "status": "pending", "cancel_reason": None, "lead_id": D}]}
COLUNAS = {"leads": ["id", "phone", "name"], "conversations": ["id", "lead_id", "status"],
           "broadcast_leads": ["id", "lead_id", "broadcast_id"],
           "follow_up_jobs": ["id", "status", "cancel_reason", "lead_id"]}


@pytest.fixture
def sql():
    return r.sql_restaurar(sobrevivente=S, duplicado=D, evento=EVENTO, antes=ANTES, backup=BACKUP, colunas=COLUNAS)


def test_e_uma_transacao_so_e_confere_o_estado_antes_de_mexer(sql):
    assert sql.lstrip().startswith("begin;") and sql.rstrip().endswith("commit;")
    assert f"mesclagem:{D}" in sql
    assert "raise exception" in sql        # evento ausente, duplicado já existente ou lead que fica ausente


def test_o_lead_que_fica_volta_ao_estado_de_antes_e_so_depois_o_duplicado_renasce(sql):
    volta, renasce = sql.index("update public.leads"), sql.index("insert into public.leads")
    assert volta < renasce, "o telefone do lead que fica tem de sair antes: phone é único"
    # só colunas que existem e não são calculadas
    assert "calculada" not in sql[volta:sql.index(";", renasce)]


def test_a_conversa_apagada_renasce_e_as_mensagens_voltam_para_ela(sql):
    assert "insert into public.conversations" in sql
    assert f"update public.messages set conversation_id = '{C_DE}', lead_id = '{D}'" in sql
    assert f"update public.sales set conversation_id = '{C_DE}'" in sql
    assert sql.index("insert into public.conversations") < sql.index("update public.messages set conversation_id")
    # a conversa que ficou volta ao estado que tinha
    assert f"where c.id = '{C_PARA}'" in sql


def test_o_que_foi_movido_volta_para_o_duplicado(sql):
    assert f"update public.deals set lead_id = '{D}' where lead_id = '{S}' and id in ('{DEAL}')" in sql
    assert f"update public.lead_tags set lead_id = '{D}' where lead_id = '{S}' and (tag_id = 't-1')" in sql


def test_linha_apagada_por_colisao_renasce_e_cancelado_volta_ao_status_do_backup(sql):
    assert "insert into public.broadcast_leads" in sql
    assert f"update public.follow_up_jobs set status = 'pending', cancel_reason = null where id = '{JOB}'" in sql


def test_o_evento_da_fusao_sai_por_ultimo(sql):
    apaga = sql.index("delete from public.lead_events")
    assert apaga > sql.index("insert into public.leads") and apaga > sql.index("update public.deals")


def test_tabela_ou_coluna_estranha_no_evento_para_tudo():
    ruim = {**EVENTO, "movidos": {"deals; drop table leads": ["x"]}}
    with pytest.raises(ValueError):
        r.sql_restaurar(sobrevivente=S, duplicado=D, evento=ruim, antes=ANTES, backup={}, colunas=COLUNAS)


def test_cancelado_sem_linha_no_backup_para_tudo():
    with pytest.raises(ValueError):
        r.sql_restaurar(sobrevivente=S, duplicado=D, evento=EVENTO, antes=ANTES, backup={}, colunas=COLUNAS)


def test_h86_resposta_do_joao_volta_para_o_duplicado():
    """H86: a fusão move `pendencias_vendedor` para o lead que fica; a volta devolve, depois que o
    duplicado renasce (a FK exige o lead)."""
    PEND = "88888888-8888-4888-8888-888888888888"
    ev = {**EVENTO, "movidos": {**EVENTO["movidos"], "pendencias_vendedor": [PEND]}}
    sql = r.sql_restaurar(sobrevivente=S, duplicado=D, evento=ev, antes=ANTES, backup=BACKUP, colunas=COLUNAS)
    linha = f"update public.pendencias_vendedor set lead_id = '{D}' where lead_id = '{S}' and id in ('{PEND}');"
    assert linha in sql
    assert sql.index("insert into public.leads") < sql.index(linha)

