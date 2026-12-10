"""Trava do pagamento da Meta (131042) nas cadências do João (H112, "4 A", 10/12/2026).

"Ligar já; a S3b escreve em paralelo a trava que pausa as cadências quando a Meta recusar
por pagamento (131042)."

O sinal é o MESMO dos broadcasts: alerta `billing_payment_issue` aberto em `system_alerts`.
Quem abre é o webhook da Meta (e o health check de hora em hora) quando chega um 131042;
quem fecha é o health check depois de 1 h sem 131042, ou o pré-voo do broadcast quando a
Meta responde bem. Com o alerta aberto:

  · a varredura não matricula ninguém (nenhum card começa uma régua que não vai sair);
  · o toque que vence é ADIADO 1 h (dentro da janela do João), nunca cancelado, e não
    gasta o teto do dia; o job de mover o card não manda mensagem e segue normal.

Sem conseguir ler o alerta, a passagem SEGUE (o mesmo lado do guard dos broadcasts): template
recusado por 131042 não é cobrado, então mandar sem saber custa uma falha grátis, e travar
por erro de leitura pararia a venda sem motivo.
"""
import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

from app.follow_up import service as svc

AGORA = datetime(2026, 12, 10, 14, 0, tzinfo=timezone.utc)   # quinta, 11h em São Paulo
JOB = {"id": "job-1", "lead_id": "lead-1", "job_type": "joao_novo",
       "metadata": {"template_name": "joao_novo_atacado_1"}}


def _sb_alertas(linhas=None, erro=None):
    sb = MagicMock()
    q = sb.table.return_value.select.return_value.eq.return_value.eq.return_value.limit.return_value
    if erro is not None:
        q.execute.side_effect = erro
    else:
        q.execute.return_value = MagicMock(data=linhas or [])
    return sb


# ── o sinal ──────────────────────────────────────────────────────────────────────

def test_alerta_de_pagamento_aberto_bloqueia():
    sb = _sb_alertas([{"id": "a1"}])
    assert svc.pagamento_meta_bloqueado(sb) is True
    sb.table.assert_called_with("system_alerts")
    sel = sb.table.return_value.select.return_value
    assert sel.eq.call_args.args == ("type", "billing_payment_issue")
    assert sel.eq.return_value.eq.call_args.args == ("resolved", False)


def test_sem_alerta_aberto_nao_bloqueia():
    assert svc.pagamento_meta_bloqueado(_sb_alertas([])) is False


def test_erro_de_leitura_nao_bloqueia():
    assert svc.pagamento_meta_bloqueado(_sb_alertas(erro=RuntimeError("db fora"))) is False


# ── o adiamento ──────────────────────────────────────────────────────────────────

def test_adia_uma_hora_dentro_da_janela_sem_cancelar():
    sb = MagicMock()
    alvo = datetime(2026, 12, 10, 15, 0, tzinfo=timezone.utc)
    with patch("app.follow_up.service._clamp_janela_joao", return_value=alvo) as clamp:
        svc.adiar_por_pagamento(JOB, AGORA, sb)
    assert clamp.call_args.args[0] == AGORA + timedelta(hours=1)
    upd = sb.table.return_value.update
    assert upd.call_args.args[0] == {"fire_at": alvo.isoformat()}
    assert "status" not in upd.call_args.args[0]
    assert upd.return_value.eq.call_args.args == ("id", "job-1")


def test_falha_ao_adiar_nao_propaga():
    sb = MagicMock()
    sb.table.return_value.update.return_value.eq.return_value.execute.side_effect = RuntimeError("x")
    with patch("app.follow_up.service._clamp_janela_joao", return_value=AGORA):
        svc.adiar_por_pagamento(JOB, AGORA, sb)   # não levanta


# ── no laço de envio ─────────────────────────────────────────────────────────────

def _tick(bloqueado, job=JOB):
    from app.follow_up import scheduler as sch
    job = {**job, "status": "pending", "conversation_id": "c1", "leads": {}, "channels": {},
           "conversations": {}, "sequence": 1}

    async def rodar():
        with (
            patch("app.follow_up.scheduler._recover_stale_followup_jobs"),
            patch("app.follow_up.scheduler.tick_cobrancas_se_pendente"),
            patch("app.follow_up.scheduler.get_due_followups", return_value=[job, {**job, "id": "job-2"}]),
            patch("app.follow_up.scheduler._claim_followup_job", return_value=True),
            patch("app.follow_up.scheduler.esperar_pelo_vendedor", return_value=False),
            patch("app.follow_up.scheduler.get_supabase"),
            patch("app.follow_up.scheduler.pagamento_meta_bloqueado", return_value=bloqueado) as sinal,
            patch("app.follow_up.scheduler.adiar_por_pagamento") as adiar,
            patch("app.follow_up.scheduler._devolver_job_a_pending") as devolver,
            patch("app.follow_up.scheduler._orcamento_joao_do_tick", return_value=10) as orcamento,
            patch("app.follow_up.scheduler._process_joao_touch") as enviar,
        ):
            await sch.process_due_followups(AGORA)
        return sinal, adiar, devolver, orcamento, enviar

    return asyncio.run(rodar())


def test_com_pagamento_bloqueado_o_toque_nao_sai_nao_gasta_teto_e_volta_a_fila():
    sinal, adiar, devolver, orcamento, enviar = _tick(True)
    enviar.assert_not_called()
    orcamento.assert_not_called()
    assert adiar.call_count == 2
    assert [c.args[0] for c in devolver.call_args_list] == ["job-1", "job-2"]
    sinal.assert_called_once()      # UMA leitura por tick, não uma por job


def test_sem_bloqueio_o_toque_segue_normal():
    _sinal, adiar, _devolver, _orcamento, enviar = _tick(False)
    adiar.assert_not_called()
    assert enviar.call_count == 2


def test_job_de_mover_nao_manda_mensagem_e_segue_mesmo_bloqueado():
    mover = {**JOB, "metadata": {"acao": "mover_etapa"}}
    sinal, adiar, _devolver, _orcamento, enviar = _tick(True, job=mover)
    adiar.assert_not_called()
    sinal.assert_not_called()
    assert enviar.call_count == 2


# ── na varredura ─────────────────────────────────────────────────────────────────

def test_com_pagamento_bloqueado_a_varredura_nao_matricula():
    with (
        patch("app.follow_up.service.carregar_overrides_joao",
              return_value={"atacado": {"novo": {"ativa": True}}}),
        patch("app.follow_up.service.get_channel_by_provider_config", return_value={"id": "canal"}),
        patch("app.follow_up.service.get_supabase", return_value=MagicMock()),
        patch("app.follow_up.service.pagamento_meta_bloqueado", return_value=True),
        patch("app.follow_up.service.disparos_comprometidos", return_value=0),
        patch("app.follow_up.service.carregar_midias_joao", return_value={}),
        patch("app.follow_up.service._varrer_cadencia_joao", return_value=(3, 1)) as varrer,
    ):
        criados = svc.agendar_cadencias_joao(AGORA)
    assert criados == 0
    varrer.assert_not_called()


def test_sem_bloqueio_a_varredura_matricula():
    with (
        patch("app.follow_up.service.carregar_overrides_joao",
              return_value={"atacado": {"novo": {"ativa": True}}}),
        patch("app.follow_up.service.get_channel_by_provider_config", return_value={"id": "canal"}),
        patch("app.follow_up.service.get_supabase", return_value=MagicMock()),
        patch("app.follow_up.service.pagamento_meta_bloqueado", return_value=False),
        patch("app.follow_up.service.disparos_comprometidos", return_value=0),
        patch("app.follow_up.service.carregar_midias_joao", return_value={}),
        patch("app.follow_up.service._varrer_cadencia_joao", return_value=(3, 1)) as varrer,
    ):
        criados = svc.agendar_cadencias_joao(AGORA)
    varrer.assert_called()
    assert criados >= 3
