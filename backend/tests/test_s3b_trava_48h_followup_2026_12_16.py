"""Trava 2 da H117 (16/12/2026): disparo em massa recente segura o toque automático.

H117, palavras do Rafael: "9 A 10 A 11 A e opção de enviar mesmo assim". Regra: no máximo
1 mensagem de marketing por lead a cada 48 h, venha do disparo em massa ou do follow-up.

Do lado do follow-up: se o lead recebeu um disparo em massa (`messages.sent_by =
'broadcast'`) nas últimas 48 h, o toque automático do João é ADIADO para 48 h depois do
disparo — a mesma espera que já vale quando o João escreve (E38) —, nunca cancelado e sem
gastar o teto. Disparo que FALHOU na entrega não conta (o lead não recebeu nada).

A abertura do repasse NÃO muda: ela lê `ultima_mensagem_do_vendedor`, que continua só com
o que o vendedor escreveu pela tela.

A resposta do lead ao disparo continua ENCERRANDO a matrícula do João (`lead_respondeu`):
o teste está em `test_agendador_joao_2026_09_18.py`, junto dos outros de resposta.
"""
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

from app.follow_up import service as svc

AGORA = datetime(2026, 12, 16, 14, 0, tzinfo=timezone.utc)   # quarta, 11h em São Paulo
JOB = {"id": "job-1", "lead_id": "lead-1", "job_type": "joao_novo",
       "metadata": {"template_name": "joao_novo_atacado_1"}}


def _sb_disparos(linhas):
    sb = MagicMock()
    consulta = sb.table.return_value.select.return_value.eq.return_value.eq.return_value
    consulta.order.return_value.limit.return_value.execute.return_value.data = linhas
    return sb


# ── a leitura ────────────────────────────────────────────────────────────────────

def test_le_o_ultimo_disparo_em_massa_do_lead():
    quando = AGORA - timedelta(hours=5)
    sb = _sb_disparos([{"created_at": quando.isoformat(), "delivery_status": "delivered"}])
    assert svc.ultimo_disparo_em_massa(sb, "lead-1") == quando
    assert sb.table.call_args.args[0] == "messages"
    sel = sb.table.return_value.select.return_value
    filtros = [sel.eq.call_args.args, sel.eq.return_value.eq.call_args.args]
    assert ("lead_id", "lead-1") in filtros and ("sent_by", "broadcast") in filtros


def test_disparo_que_falhou_nao_conta():
    falhou = AGORA - timedelta(hours=2)
    entregue = AGORA - timedelta(hours=30)
    sb = _sb_disparos([
        {"created_at": falhou.isoformat(), "delivery_status": "failed"},
        {"created_at": entregue.isoformat(), "delivery_status": "read"},
    ])
    assert svc.ultimo_disparo_em_massa(sb, "lead-1") == entregue


def test_sem_disparo_devolve_none():
    assert svc.ultimo_disparo_em_massa(_sb_disparos([]), "lead-1") is None


# ── a espera ─────────────────────────────────────────────────────────────────────

def _esperar(*, vendedor=None, disparo=None, erro_disparo=None, job=JOB):
    sb = MagicMock()
    with (
        patch("app.follow_up.service.get_supabase", return_value=sb),
        patch("app.follow_up.service.ultima_mensagem_do_vendedor", return_value=vendedor),
        patch("app.follow_up.service.ultimo_disparo_em_massa",
              side_effect=erro_disparo, return_value=disparo),
        patch("app.follow_up.service._clamp_janela_joao", side_effect=lambda d: d),
    ):
        esperou = svc.esperar_pelo_vendedor(job, AGORA)
    return esperou, sb


def test_disparo_ha_10_horas_adia_o_toque_para_48h_depois_do_disparo_sem_cancelar():
    disparo = AGORA - timedelta(hours=10)
    esperou, sb = _esperar(disparo=disparo)
    assert esperou is True
    update = sb.table.return_value.update.call_args.args[0]
    assert update == {"fire_at": (disparo + timedelta(hours=48)).isoformat()}
    assert "status" not in update


def test_disparo_ha_49_horas_nao_segura():
    esperou, sb = _esperar(disparo=AGORA - timedelta(hours=49))
    assert esperou is False
    sb.table.return_value.update.assert_not_called()


def test_vale_o_mais_recente_entre_o_vendedor_e_o_disparo():
    vendedor = AGORA - timedelta(hours=20)
    disparo = AGORA - timedelta(hours=3)
    _esperou, sb = _esperar(vendedor=vendedor, disparo=disparo)
    assert sb.table.return_value.update.call_args.args[0] == {
        "fire_at": (disparo + timedelta(hours=48)).isoformat()}

    _esperou, sb = _esperar(vendedor=disparo, disparo=vendedor)
    assert sb.table.return_value.update.call_args.args[0] == {
        "fire_at": (disparo + timedelta(hours=48)).isoformat()}


def test_erro_ao_ler_o_disparo_segura_o_toque_neste_tick_sem_mexer_no_job():
    esperou, sb = _esperar(erro_disparo=RuntimeError("boom"))
    assert esperou is True
    sb.table.return_value.update.assert_not_called()


def test_a_leitura_da_abertura_continua_so_com_o_vendedor():
    """`ultima_mensagem_do_vendedor` (usada pela abertura do repasse) não passa a ler o
    disparo: senão um disparo em massa cancelaria a abertura de quem pediu o vendedor."""
    sb = MagicMock()
    consulta = sb.table.return_value.select.return_value.eq.return_value.eq.return_value
    consulta.order.return_value.limit.return_value.execute.return_value.data = []
    svc.ultima_mensagem_do_vendedor(sb, "lead-1")
    sel = sb.table.return_value.select.return_value
    filtros = [sel.eq.call_args.args, sel.eq.return_value.eq.call_args.args]
    assert ("sent_by", "broadcast") not in filtros
