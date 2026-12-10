""""O João escreveu nas últimas 48 h: o toque automático espera" (E38/E39, resposta "17 A").

Entra antes de ligar a cadência. O toque NÃO é cancelado: é adiado para 48 h depois da última
mensagem do vendedor (dentro da janela do perfil dele). Vale também para o job de mover — se
o João está falando com o lead, o card não vai a "Em atenção" por cima da conversa. Não
gasta o teto do dia. Sem conseguir ler as mensagens, o job fica para o próximo tick.
"""
import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

from app.follow_up import service as svc

AGORA = datetime(2026, 12, 8, 14, 0, tzinfo=timezone.utc)   # terça, 11h em São Paulo
JOB = {"id": "job-1", "lead_id": "lead-1", "job_type": "joao_novo",
       "metadata": {"template_name": "joao_novo_atacado_1"}}


def test_sao_48_horas():
    assert svc.ESPERA_DO_VENDEDOR == timedelta(hours=48)


def test_vendedor_escreveu_ha_10_horas_espera_ate_completar_48():
    ultima = AGORA - timedelta(hours=10)
    assert svc.fim_da_espera_do_vendedor(ultima, now=AGORA) == ultima + timedelta(hours=48)


def test_vendedor_escreveu_ha_49_horas_nao_espera():
    assert svc.fim_da_espera_do_vendedor(AGORA - timedelta(hours=49), now=AGORA) is None


def test_vendedor_nunca_escreveu_nao_espera():
    assert svc.fim_da_espera_do_vendedor(None, now=AGORA) is None


def test_aceita_texto_iso_do_banco():
    ultima = AGORA - timedelta(hours=1)
    assert svc.fim_da_espera_do_vendedor(ultima.isoformat(), now=AGORA) == ultima + timedelta(hours=48)


def _sb_com_mensagem(created_at):
    sb = MagicMock()
    consulta = sb.table.return_value.select.return_value.eq.return_value.eq.return_value
    consulta.order.return_value.limit.return_value.execute.return_value.data = (
        [{"created_at": created_at}] if created_at else [])
    return sb


def test_so_conta_mensagem_que_o_vendedor_mandou_pela_tela():
    """`sent_by = 'seller'`. Toque automático (`followup`) e abertura não seguram nada —
    senão o 1º toque adiaria o 2º para sempre."""
    sb = _sb_com_mensagem((AGORA - timedelta(hours=3)).isoformat())
    assert svc.ultima_mensagem_do_vendedor(sb, "lead-1") == AGORA - timedelta(hours=3)
    assert sb.table.call_args.args[0] == "messages"
    filtros = [c.args for c in sb.table.return_value.select.return_value.eq.call_args_list] + [
        c.args for c in sb.table.return_value.select.return_value.eq.return_value.eq.call_args_list]
    assert ("lead_id", "lead-1") in filtros and ("sent_by", "seller") in filtros


def _esperar(ultima, *, erro=None, job=JOB):
    sb = MagicMock()
    with (
        patch("app.follow_up.service.get_supabase", return_value=sb),
        patch("app.follow_up.service.ultima_mensagem_do_vendedor",
              side_effect=erro, return_value=ultima),
        patch("app.follow_up.service._clamp_janela_joao", side_effect=lambda d: d),
    ):
        esperou = svc.esperar_pelo_vendedor(job, AGORA)
    return esperou, sb


def test_adia_o_toque_sem_cancelar():
    ultima = AGORA - timedelta(hours=10)
    esperou, sb = _esperar(ultima)
    assert esperou is True
    update = sb.table.return_value.update.call_args.args[0]
    assert update == {"fire_at": (ultima + timedelta(hours=48)).isoformat()}
    assert "status" not in update
    assert sb.table.return_value.update.return_value.eq.call_args.args == ("id", "job-1")


def test_sem_mensagem_recente_o_toque_segue():
    esperou, sb = _esperar(AGORA - timedelta(days=5))
    assert esperou is False
    sb.table.return_value.update.assert_not_called()


def test_o_job_de_mover_tambem_espera():
    mover = {**JOB, "metadata": {"acao": "mover_etapa"}}
    esperou, _sb = _esperar(AGORA - timedelta(hours=2), job=mover)
    assert esperou is True


def test_erro_de_leitura_segura_o_toque_neste_tick_sem_mexer_no_job():
    esperou, sb = _esperar(None, erro=RuntimeError("boom"))
    assert esperou is True
    sb.table.return_value.update.assert_not_called()


def test_o_adiamento_cai_na_janela_do_perfil():
    ultima = AGORA - timedelta(hours=10)
    sb = MagicMock()
    alvo = datetime(2026, 12, 10, 13, 0, tzinfo=timezone.utc)
    with (
        patch("app.follow_up.service.get_supabase", return_value=sb),
        patch("app.follow_up.service.ultima_mensagem_do_vendedor", return_value=ultima),
        patch("app.follow_up.service._clamp_janela_joao", return_value=alvo) as clamp,
    ):
        svc.esperar_pelo_vendedor(JOB, AGORA)
    assert clamp.call_args.args[0] == ultima + timedelta(hours=48)
    assert sb.table.return_value.update.call_args.args[0] == {"fire_at": alvo.isoformat()}


# ── no laço de envio ─────────────────────────────────────────────────────────────

def _tick(esperou):
    from app.follow_up import scheduler as sch
    job = {**JOB, "status": "pending", "conversation_id": "c1", "leads": {}, "channels": {},
           "conversations": {}, "sequence": 1}

    async def rodar():
        with (
            patch("app.follow_up.scheduler._recover_stale_followup_jobs"),
            patch("app.follow_up.scheduler.tick_cobrancas_se_pendente"),
            patch("app.follow_up.scheduler.get_due_followups", return_value=[job]),
            patch("app.follow_up.scheduler.esperar_pelo_vendedor", return_value=esperou) as esperar,
            patch("app.follow_up.scheduler._orcamento_joao_do_tick", return_value=10) as orcamento,
            patch("app.follow_up.scheduler._process_joao_touch") as enviar,
        ):
            await sch.process_due_followups(AGORA)
        return esperar, orcamento, enviar

    return asyncio.run(rodar())


def test_no_envio_quem_espera_nao_sai_e_nao_gasta_o_teto():
    esperar, orcamento, enviar = _tick(True)
    esperar.assert_called_once()
    enviar.assert_not_called()
    orcamento.assert_not_called()


def test_no_envio_quem_nao_espera_segue_normal():
    _esperar_mock, _orcamento, enviar = _tick(False)
    enviar.assert_called_once()
