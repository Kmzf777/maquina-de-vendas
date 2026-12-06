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

def test_toques_aos_45_75_e_105_dias_do_ultimo_pedido():
    cadencia = cj.cadencia_do_funil("reposicao_atacado", "reposicao")
    assert cadencia.gatilho_dias == 45
    assert [cadencia.gatilho_dias + t.offset.days for t in cadencia.touches] == [45, 75, 105]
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

def test_um_pedido_ha_45_dias_entra():
    assert _motivo([_venda(45)]) is None


def test_dois_pedidos_e_o_ultimo_ha_60_dias_entra():
    assert _motivo([_venda(200), _venda(60)]) is None


def test_pedido_ha_44_dias_ainda_nao():
    assert _motivo([_venda(44)]) == "pedido_recente"


def test_tres_pedidos_e_recorrente_e_vai_para_o_alerta_de_ciclo():
    assert _motivo([_venda(300), _venda(150), _venda(50)]) == svc.MOTIVO_ALERTA_DE_CICLO


def test_kit_nao_conta_como_pedido():
    assert _motivo([_venda(300), _venda(150, kit=True), _venda(50)]) is None
    assert _motivo([_venda(50, kit=True)]) == "sem_pedido"


def test_venda_cancelada_nao_conta():
    assert _motivo([_venda(300), _venda(150, status="cancelada"), _venda(100, status="Cancelado"),
                    _venda(50)]) is None


def test_ultimo_pedido_ha_mais_de_105_dias_e_inativo_e_fica_para_a_retomada():
    assert _motivo([_venda(106)]) == svc.MOTIVO_INATIVO
    assert _motivo([_venda(105)]) is None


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
