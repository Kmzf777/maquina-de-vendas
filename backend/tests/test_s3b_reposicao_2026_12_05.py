"""Reposição da cadência nova (S3b, 05/12/2026): decisão A4.

- Atacado com 1 ou 2 pedidos (kit não conta): lembrete aos 45, 75 e 105 dias do ÚLTIMO PEDIDO.
- Recorrentes (3+ pedidos), private label e Praça da Moça: NENHUMA mensagem automática. Só
  geram alerta de ciclo ao João, que é de outra sessão: aqui fica o gancho.
- A cadência "Em atenção" antiga (uma mensagem a cada 3 dias) não pode mais ser ligada.
"""
from datetime import datetime, timedelta, timezone

import pytest

from app.follow_up import cadence_joao as cj
from app.follow_up import service as svc

AGORA = datetime(2026, 12, 7, 14, 0, tzinfo=timezone.utc)


def _venda(dias_atras, *, kit=False, status=None):
    return {"id": f"s{dias_atras}", "sold_at": (AGORA - timedelta(days=dias_atras)).isoformat(),
            "status": status, "kit": kit}


def _motivo(vendas):
    cadencia = svc.resolver_para_agendar("reposicao_atacado", "reposicao", {})
    return svc.motivo_venda_para_matricula(
        cadencia, vendas, now=AGORA, deal_criado_em=None, dias_sem_prospeccao=30)


# ── a régua ──────────────────────────────────────────────────────────────────────

def test_toques_pelo_ciclo_do_cliente():
    """H56/H64 (08/12/2026): sai o 45/75/105 fixo. O declarado é o do cliente de 1 pedido (ciclo
    do atacado 42): 52, 82 e 112. O de cada cliente vem do ciclo dele — ver
    `test_s3b_reposicao_ciclo_2026_12_08.py`."""
    cadencia = cj.cadencia_do_funil("reposicao_atacado", "reposicao")
    assert cadencia.regua_por_ciclo is True
    assert [cadencia.gatilho_dias + t.offset.days for t in cadencia.touches] == [52, 82, 112]
    assert [t.template_name for t in cadencia.touches] == [
        "joao_reposicao_45", "joao_reposicao_75", "joao_reposicao_105"]


def test_o_relogio_e_o_do_pedido_nao_o_da_etapa():
    cadencia = cj.cadencia_do_funil("reposicao_atacado", "reposicao")
    assert cadencia.gatilho_por_venda is True
    assert svc.dias_de_etapa_para_a_rpc(svc.resolver_para_agendar(
        "reposicao_atacado", "reposicao", {})) == 0
    # a prospecção continua pelo relógio da etapa
    assert svc.dias_de_etapa_para_a_rpc(svc.resolver_para_agendar("atacado", "novo", {})) == 2


def test_so_o_segundo_toque_tem_o_botao_de_estoque():
    cadencia = cj.cadencia_do_funil("reposicao_atacado", "reposicao")
    assert [t.aceita_adiamento for t in cadencia.touches] == [False, True, False]


def test_primeiro_toque_ainda_move_para_ja_chamado_e_o_fim_e_em_atencao():
    cadencia = cj.cadencia_do_funil("reposicao_atacado", "reposicao")
    assert cadencia.touches[0].move_para == cj.ETAPA_CHAMADO_REPOSICAO_KEY
    assert cadencia.etapa_final_key == "em_atencao"


# ── quem entra ───────────────────────────────────────────────────────────────────

def test_um_pedido_ha_52_dias_entra():
    """1 pedido: ciclo do atacado (42) + 10 = dia 52 (H56/H64)."""
    assert _motivo([_venda(52)]) is None


def test_dois_pedidos_e_o_ultimo_ha_60_dias_entra():
    """2 pedidos com 40 dias entre eles: ciclo 40, 1º toque no dia 50."""
    assert _motivo([_venda(100), _venda(60)]) is None


def test_pedido_ha_51_dias_ainda_nao():
    assert _motivo([_venda(51)]) == "pedido_recente"


def test_tres_pedidos_e_recorrente_e_vai_para_o_alerta_de_ciclo():
    assert _motivo([_venda(300), _venda(150), _venda(50)]) == svc.MOTIVO_ALERTA_DE_CICLO


def test_kit_nao_conta_como_pedido():
    assert _motivo([_venda(110), _venda(80, kit=True), _venda(60)]) is None
    assert _motivo([_venda(50, kit=True)]) == "sem_pedido"


def test_venda_cancelada_nao_conta():
    assert _motivo([_venda(110), _venda(90, status="cancelada"), _venda(80, status="Cancelado"),
                    _venda(60)]) is None


def test_parado_passou_de_3_ciclos_e_fica_para_a_retomada():
    """1 pedido: ciclo 42, corte em 3 ciclos = 126 dias (o mesmo "parado" do alerta)."""
    assert _motivo([_venda(127)]) == svc.MOTIVO_INATIVO
    assert _motivo([_venda(126)]) is None


def test_sem_ler_as_vendas_ninguem_entra():
    assert _motivo(None) == "vendas_desconhecidas"


def test_venda_sem_data_nao_entra():
    assert _motivo([{"id": "s1", "sold_at": None, "status": None}]) == "venda_sem_data"


def test_reposicao_le_as_vendas_com_o_kit_marcado():
    assert "reposicao" in svc.CADENCIAS_COM_REGRA_DE_VENDA
    assert "reposicao" in svc.CADENCIAS_QUE_LEEM_KIT


# ── o que NÃO é automático (A4) ──────────────────────────────────────────────────

@pytest.mark.parametrize("funil,codigo", [
    ("reposicao_private_label", "reposicao"),
    ("reposicao_private_label", "em_atencao"),
    ("reposicao_atacado", "em_atencao"),
])
def test_cadencias_bloqueadas_pela_a4(funil, codigo):
    cadencia = cj.cadencia_do_funil(funil, codigo)
    assert cadencia.bloqueio
    assert svc.resolver_para_agendar(funil, codigo, {"ativa": True}).bloqueio


def test_reposicao_do_atacado_nao_e_bloqueada():
    assert cj.cadencia_do_funil("reposicao_atacado", "reposicao").bloqueio is None


def test_agendador_ignora_cadencia_bloqueada_mesmo_ligada_no_banco():
    from unittest.mock import patch
    overrides = {"reposicao_private_label": {"reposicao": {"ativa": True}}}
    with (
        patch("app.follow_up.service.carregar_overrides_joao", return_value=overrides),
        patch("app.follow_up.service._varrer_cadencia_joao") as mock_varrer,
        patch("app.follow_up.service.get_channel_by_provider_config") as mock_canal,
        patch.dict("os.environ", {"REHEARSAL_MODE": "false"}),
    ):
        assert svc.agendar_cadencias_joao(now=AGORA) == 0
    mock_varrer.assert_not_called()
    mock_canal.assert_not_called()


def test_api_recusa_ligar_cadencia_bloqueada():
    from app.follow_up import api
    problemas = api._problemas_de_ativacao("reposicao_private_label", "reposicao", {}, {})
    assert any(p.codigo == "cadencia_bloqueada" for p in problemas)


def test_gancho_do_alerta_de_ciclo_esta_documentado():
    """O alerta é de outra sessão; aqui fica o ponto de encaixe, com nome e contrato."""
    assert svc.classificar_cliente_de_reposicao([_venda(50)]) == svc.CLIENTE_NA_REGUA
    assert svc.classificar_cliente_de_reposicao(
        [_venda(300), _venda(150), _venda(50)]) == svc.CLIENTE_DE_ALERTA_DE_CICLO
    assert "alerta" in (svc.classificar_cliente_de_reposicao.__doc__ or "").lower()


# ── uma régua por PESSOA, não por card (06/12/2026) ──────────────────────────────
#
# Achado da análise dos 689 de "Já chamado": há pessoas com dois e três cards no funil de
# Reposição. A régua por venda fala do PEDIDO da pessoa; com um job por card, a mesma pessoa
# receberia "como está o estoque?" duas vezes.

def _job(deal, status="pending", job_type="joao_reposicao", lead="lead-1"):
    return {"id": f"j-{deal}", "lead_id": lead, "job_type": job_type, "status": status,
            "metadata": {"deal_id": deal, "matricula_id": f"m-{deal}"}}


def test_regua_por_venda_enxerga_os_jobs_dos_outros_cards_da_pessoa():
    cadencia = svc.resolver_para_agendar("reposicao_atacado", "reposicao", {})
    jobs = [_job("deal-A")]
    vistos = svc.jobs_para_decidir(cadencia, jobs, "lead-1", "deal-B")
    assert [j["id"] for j in vistos] == ["j-deal-A"]
    assert svc.motivo_para_pular_joao(
        cadencia, vistos, AGORA, vendas=[_venda(50)]) == "cadencia_em_andamento"


def test_regua_por_etapa_continua_por_card():
    """Prospecção: o mesmo lead pode ter card em Atacado e em Private Label, em paralelo."""
    cadencia = svc.resolver_para_agendar("atacado", "novo", {})
    jobs = [_job("deal-A", job_type="joao_novo")]
    assert svc.jobs_para_decidir(cadencia, jobs, "lead-1", "deal-B") == []


def test_job_de_outra_cadencia_da_pessoa_nao_entra_na_conta():
    cadencia = svc.resolver_para_agendar("reposicao_atacado", "reposicao", {})
    jobs = [_job("deal-A", job_type="joao_novo")]
    assert svc.jobs_para_decidir(cadencia, jobs, "lead-1", "deal-B") == []


def test_dois_cards_da_mesma_pessoa_na_mesma_passagem_geram_uma_regua_so():
    from unittest.mock import MagicMock, patch
    cadencia = svc.resolver_para_agendar("reposicao_atacado", "reposicao", {})
    sb = MagicMock()
    sb.rpc.return_value.execute.return_value.data = [
        {"lead_id": "lead-1", "deal_id": "deal-A", "stage_id": "st"},
        {"lead_id": "lead-1", "deal_id": "deal-B", "stage_id": "st"},
    ]
    with (
        patch("app.follow_up.service._jobs_joao_dos_leads", return_value=[]),
        # 1 pedido há 52 dias: ciclo do atacado (42) + 10 = 1º toque hoje (H56/H64, 08/12/2026).
        patch("app.follow_up.service._vendas_dos_leads", return_value={"lead-1": [_venda(52)]}),
        patch("app.follow_up.service._grupo_do_alerta", return_value={}),
        patch("app.leads.service.is_lead_blacklisted", return_value=False),
        patch("app.follow_up.service.get_or_create_conversation", return_value={"id": "conv-1"}),
        patch("app.follow_up.service.carregar_janela_do_joao", return_value=svc.JANELA_PADRAO),
    ):
        _criados, matriculados = svc._varrer_cadencia_joao(
            sb, cadencia, {"id": "canal"}, AGORA, 20, orcamento=100,
            ajustes=dict(svc.AJUSTES_PADRAO),
            midias={"joao_reposicao_75": "https://exemplo.invalid/a.jpg"})
    assert matriculados == 1
    linhas = sb.table.return_value.insert.call_args.args[0]
    assert {l["metadata"]["deal_id"] for l in linhas} == {"deal-A"}
