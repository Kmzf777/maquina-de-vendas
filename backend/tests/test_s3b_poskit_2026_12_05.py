"""Pós-kit da cadência nova (S3b, 05/12/2026): N43, K1 e E21.

- Roda no funil "João - Degustação" (28512569-...), etapa "Kit enviado" (`kit_enviado`).
- Relógio: a data da venda do kit (`sales.sold_at`), não a entrada na etapa.
- Dias 14, 18 e 26. O do dia 14 só sai se ninguém escreveu desde a venda.
- Sem resposta depois do dia 26: o card vai a "Em atenção" (E21).
- O kit deixa de ser cadência dos funis de Reposição.
"""
from datetime import datetime, timedelta, timezone

from app.follow_up import cadence_joao as cj
from app.follow_up import service as svc

AGORA = datetime(2026, 12, 7, 14, 0, tzinfo=timezone.utc)


def _kit(dias_atras, **extra):
    return {"id": f"k{dias_atras}", "sold_at": (AGORA - timedelta(days=dias_atras)).isoformat(),
            "status": None, "kit": True, **extra}


def _cadencia():
    return svc.resolver_para_agendar("degustacao", "kit", {})


def test_funil_e_etapa_sao_os_da_degustacao():
    funil = cj.funil("degustacao")
    assert funil.pipeline_id == "28512569-84d4-4319-ac3d-d4eef6843027"
    assert funil.rotulo == "João - Degustação"
    cadencia = cj.cadencia_do_funil("degustacao", "kit")
    assert cadencia.gatilho_stage_key == "kit_enviado"
    assert cadencia.gatilho_stage_rotulo == "Kit enviado"


def test_dias_14_18_e_26_da_venda_do_kit():
    cadencia = cj.cadencia_do_funil("degustacao", "kit")
    assert cadencia.gatilho_por_venda is True
    assert [cadencia.gatilho_dias + t.offset.days for t in cadencia.touches] == [14, 18, 26]
    assert [t.template_name for t in cadencia.touches] == [
        "joao_kit_chegou", "joao_kit_serviu", "joao_kit_primeiro_pedido"]


def test_sem_resposta_o_card_vai_a_em_atencao():
    cadencia = cj.cadencia_do_funil("degustacao", "kit")
    assert (cadencia.etapa_final_key, cadencia.etapa_final_rotulo) == ("em_atencao", "Em atenção")
    assert cadencia.dias_ate_mover == 1


def test_o_kit_saiu_dos_funis_de_reposicao():
    assert cj.cadencia_do_funil("reposicao_atacado", "kit") is None
    assert cj.cadencia_do_funil("reposicao_private_label", "kit") is None
    assert "joao_kit" in cj.JOB_TYPES_TODOS


def test_so_o_primeiro_toque_exige_que_ninguem_tenha_escrito():
    cadencia = cj.cadencia_do_funil("degustacao", "kit")
    assert [t.so_sem_conversa for t in cadencia.touches] == [True, False, False]


def test_kit_vendido_ha_14_dias_entra():
    assert svc.motivo_venda_para_matricula(
        _cadencia(), [_kit(14)], now=AGORA, deal_criado_em=None, dias_sem_prospeccao=30) is None


def test_kit_vendido_ha_13_dias_ainda_nao():
    assert svc.motivo_venda_para_matricula(
        _cadencia(), [_kit(13)], now=AGORA, deal_criado_em=None,
        dias_sem_prospeccao=30) == "venda_kit_recente"


def test_kit_antigo_nao_recebe_seu_kit_chegou():
    """Kit de 60 dias atrás no dia de religar: perguntar se "já chegou" seria ridículo."""
    assert svc.motivo_venda_para_matricula(
        _cadencia(), [_kit(27)], now=AGORA, deal_criado_em=None,
        dias_sem_prospeccao=30) == svc.MOTIVO_KIT_ANTIGO
    assert svc.motivo_venda_para_matricula(
        _cadencia(), [_kit(26)], now=AGORA, deal_criado_em=None, dias_sem_prospeccao=30) is None


def test_kit_cancelado_nao_entra():
    assert svc.motivo_venda_para_matricula(
        _cadencia(), [_kit(14, status="cancelada")], now=AGORA, deal_criado_em=None,
        dias_sem_prospeccao=30) == "sem_venda"


def _jobs(ultima_mensagem_em, vendas):
    linha = {"lead_id": "lead-1", "deal_id": "deal-1", "stage_id": "st-1",
             "last_message_at": ultima_mensagem_em}
    return svc._montar_jobs_da_matricula(
        _cadencia(), linha, canal={"id": "canal-joao"}, conversation_id="conv-1",
        now=AGORA, jobs_do_card=[], vendas=vendas)


def _templates(jobs):
    return [j["metadata"]["template_name"] for j in jobs if j["metadata"].get("acao") != "mover_etapa"]


def test_ninguem_escreveu_desde_a_venda_saem_os_tres():
    jobs = _jobs((AGORA - timedelta(days=20)).isoformat(), [_kit(14)])
    assert _templates(jobs) == ["joao_kit_chegou", "joao_kit_serviu", "joao_kit_primeiro_pedido"]


def test_alguem_escreveu_desde_a_venda_o_primeiro_nao_sai():
    jobs = _jobs((AGORA - timedelta(days=3)).isoformat(), [_kit(14)])
    assert _templates(jobs) == ["joao_kit_serviu", "joao_kit_primeiro_pedido"]


def test_os_toques_contam_da_data_da_venda_nao_da_varredura():
    """Kit vendido há 16 dias, varrido hoje: o 2º toque é no dia 18 da VENDA (daqui a 2 dias),
    não 4 dias depois da varredura."""
    jobs = _jobs((AGORA - timedelta(days=3)).isoformat(), [_kit(16)])
    segundo = next(j for j in jobs if j["metadata"].get("template_name") == "joao_kit_serviu")
    quando = datetime.fromisoformat(segundo["fire_at"])
    assert AGORA + timedelta(days=1) < quando < AGORA + timedelta(days=3)
