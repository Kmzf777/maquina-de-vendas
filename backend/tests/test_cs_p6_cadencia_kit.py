"""P6 / Task 6.4 — a cadência `kit`.

RÉGUA DE 05/12/2026 (N43, K1, E21): o kit SAIU dos dois funis de Reposição e virou a
cadência de tela do funil "João - Degustação" (etapa "Kit enviado"): gatilho 14 dias da
venda, toques em +0/+4/+12, templates no código, e no fim o card vai a "Em atenção". O
que este arquivo afirmava sobre "kit na Reposição, 20 dias, 2 toques sem template" foi
reescrito para o desenho novo; a régua em si está em `test_s3b_poskit_2026_12_05.py`.
"""
from unittest.mock import patch

import pytest

from app.follow_up import cadence_joao as C
from app.follow_up import scheduler as SCH
from app.follow_up import service as S
from tests.test_agendador_joao_2026_09_18 import _FakeSupabase

REPOSICAO = ("reposicao_atacado", "reposicao_private_label")
DEGUSTACAO = "degustacao"


def test_kit_existe_no_funil_de_degustacao():
    kit = C.cadencia_do_funil(DEGUSTACAO, "kit")
    assert kit is not None
    assert (kit.gatilho_stage_key, kit.gatilho_stage_rotulo) == ("kit_enviado", "Kit enviado")
    assert kit.gatilho_dias == 14
    assert kit.gatilho_por_venda is True
    assert [t.offset.days for t in kit.touches] == [0, 4, 12]
    assert kit.job_type == "joao_kit"


@pytest.mark.parametrize("funil", ["atacado", "private_label", "recuperacao", *REPOSICAO])
def test_kit_nao_existe_fora_da_degustacao(funil):
    """K1 (04/12/2026): o kit deixou de ser cadência dos funis de Reposição."""
    assert C.cadencia_do_funil(funil, "kit") is None


def test_kit_nasce_desligado_e_com_template_em_todo_toque():
    """Revoga "nasce sem template": os três toques nascem com o nome do template."""
    assert C.resolver(DEGUSTACAO, "kit", {}).ativa is False
    assert C.toques_sem_template(DEGUSTACAO, "kit") == ()
    assert [t.template_name for t in C.cadencia_do_funil(DEGUSTACAO, "kit").touches] == [
        "joao_kit_chegou", "joao_kit_serviu", "joao_kit_primeiro_pedido"]


def test_kit_nenhum_toque_move_o_card_e_o_fim_e_em_atencao():
    """E21 (05/12/2026) revoga "o kit não move card": sem resposta depois do último
    toque o card vai a "Em atenção". Nenhum TOQUE move, e a cadência não se repete."""
    kit = C.cadencia_do_funil(DEGUSTACAO, "kit")
    assert kit.etapa_final_key == "em_atencao"
    assert kit.dias_ate_mover == 1
    assert all(t.move_para is None for t in kit.touches)
    assert kit.etapas_vivas_efetivas == ("kit_enviado",)
    assert kit.repete_ultimo is False


def test_ligar_o_kit_pela_sobreposicao_do_banco():
    """A sobreposição do banco continua valendo: liga e troca o template de um toque."""
    r = C.resolver(DEGUSTACAO, "kit", {
        "ativa": True,
        "toques": {2: {"template_name": "joao_kit_serviu_v2"}},
    })
    assert r.ativa is True
    assert [t.template_name for t in r.touches] == [
        "joao_kit_chegou", "joao_kit_serviu_v2", "joao_kit_primeiro_pedido"]


def test_o_kit_e_cadencia_de_tela_da_degustacao_e_saiu_da_reposicao():
    """Não há mais cadência complementar: a lista da tela e a lista completa coincidem."""
    for funil in REPOSICAO:
        assert [c.codigo for c in C.funil(funil).cadencias] == ["reposicao", "em_atencao"]
        assert [c.codigo for c in C.cadencias_do_funil(funil)] == ["reposicao", "em_atencao"]
    assert [c.codigo for c in C.funil(DEGUSTACAO).cadencias] == ["kit"]
    assert [c.codigo for c in C.cadencias_do_funil(DEGUSTACAO)] == ["kit"]
    assert C.CADENCIAS_COMPLEMENTARES == {}
    assert C.cadencias_do_funil("inexistente") == ()


def test_job_types_sao_os_cinco_mais_o_kit():
    """`joao_kit` agora é job type de tela: `JOB_TYPES` e `JOB_TYPES_TODOS` coincidem."""
    assert C.JOB_TYPES_TODOS == C.JOB_TYPES == frozenset({
        "joao_novo", "joao_em_conversa", "joao_proposta", "joao_reposicao",
        "joao_em_atencao", "joao_kit"})


def test_service_e_scheduler_enxergam_joao_kit():
    # Sem isto o job de kit escapa do teto diário, da trava de "cadência em andamento" e
    # da trava de "1 template por lead por dia".
    assert "joao_kit" in S.JOAO_JOB_TYPES
    assert "joao_kit" in SCH.JOAO_JOB_TYPES
    assert SCH._stop_reason_applies("ai_disabled", "joao_kit") is False


def test_sobreposicao_do_banco_le_a_linha_do_kit():
    fake = _FakeSupabase(rows={
        "followup_joao_cadencia": [{"funil": DEGUSTACAO, "cadencia": "kit",
                                    "gatilho_dias": None, "ativa": True}],
        "followup_joao_toque": [{"funil": DEGUSTACAO, "cadencia": "kit",
                                 "toque": 1, "dias": None,
                                 "template_name": "joao_kit_chegou_v2"}],
    })
    with patch("app.follow_up.service.get_supabase", return_value=fake):
        ov = S.carregar_overrides_joao()
    assert ov[DEGUSTACAO]["kit"]["ativa"] is True
    assert ov[DEGUSTACAO]["kit"]["toques"][1]["template_name"] == "joao_kit_chegou_v2"


def test_sobreposicao_do_banco_ignora_linha_de_kit_na_reposicao():
    """Linha antiga de kit num funil de Reposição (par que não existe mais) não vira
    sobreposição — a migração 20261205 também se recusa a rodar com ela no banco."""
    fake = _FakeSupabase(rows={
        "followup_joao_cadencia": [{"funil": "reposicao_atacado", "cadencia": "kit",
                                    "gatilho_dias": None, "ativa": True}],
        "followup_joao_toque": [],
    })
    with patch("app.follow_up.service.get_supabase", return_value=fake):
        ov = S.carregar_overrides_joao()
    assert "kit" not in (ov.get("reposicao_atacado") or {})
