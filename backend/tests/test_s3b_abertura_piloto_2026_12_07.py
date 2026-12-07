"""Dois defeitos achados na conferência ANTES de ligar a abertura em piloto (07/12/2026).

1. SEGMENTO. O repasse dos botões agenda o contato do vendedor ANTES de gravar `leads.segmento`
   (`button_flow/effects.py`: `_agendar_contato_do_vendedor` vem antes de
   `_levar_ao_quadro_do_vendedor`). Lendo só `leads.segmento`, quase todo lead novo cairia em
   `joao_abertura_geral` (marketing, R$ 0,32) em vez do template do ramo dele. O carimbo
   `metadata.handoff.segmento` já está gravado nesse instante: é ele que vale primeiro.
2. "SE O JOÃO ESCREVEU, NÃO SAI". O envio só conferia se o LEAD tinha escrito ao João. Com o
   pop-up de repasse, o João pode chamar o lead (por template, pela tela) dentro dos 1 a 5
   minutos; a abertura sairia por cima, em dobro.
"""
import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

from app.follow_up import scheduler as sch
from app.follow_up import service as svc

AGORA = datetime(2026, 12, 7, 15, 0, tzinfo=timezone.utc)


# ── 1. segmento ──────────────────────────────────────────────────────────────────

def _segmento(lead):
    with patch("app.leads.service.get_lead", return_value=lead):
        return svc._segmento_do_lead("lead-1")


def test_o_carimbo_do_repasse_vale_antes_da_coluna():
    assert _segmento({"segmento": None, "metadata": {"handoff": {"segmento": "atacado"}}}) == "atacado"


def test_carimbo_mais_novo_que_a_coluna():
    """Lead de consumo que tocou em "com a minha marca": o clique é mais novo que a coluna."""
    assert _segmento({"segmento": "consumo",
                      "metadata": {"handoff": {"segmento": "private_label"}}}) == "private_label"


def test_sem_carimbo_vale_a_coluna():
    assert _segmento({"segmento": "private_label", "metadata": {}}) == "private_label"
    assert _segmento({"segmento": "atacado", "metadata": None}) == "atacado"
    assert _segmento({"segmento": "atacado", "metadata": {"handoff": {"segmento": None}}}) == "atacado"


def test_sem_nada_e_none_e_cai_no_template_geral():
    assert _segmento({"segmento": None, "metadata": {}}) is None
    assert _segmento(None) is None


# ── 2. o vendedor já escreveu ────────────────────────────────────────────────────

def test_vendedor_escreveu_depois_do_repasse():
    repasse = AGORA - timedelta(minutes=4)
    assert svc.vendedor_escreveu_desde(AGORA - timedelta(minutes=1), repasse) is True
    assert svc.vendedor_escreveu_desde((AGORA - timedelta(minutes=1)).isoformat(), repasse.isoformat()) is True


def test_mensagem_antiga_do_vendedor_nao_conta():
    repasse = AGORA - timedelta(minutes=4)
    assert svc.vendedor_escreveu_desde(AGORA - timedelta(days=3), repasse) is False
    assert svc.vendedor_escreveu_desde(None, repasse) is False


def _job(abertura=True):
    meta = {"lead_phone": "5511999990000", "lead_name": "Marina",
            "template_name": "joao_abertura_atacado" if abertura else "automacao_valeria_to_joao",
            "language_code": "pt_BR" if abertura else "en"}
    if abertura:
        meta["abertura"] = svc.ABERTURA_NOVA
        meta["template_variables"] = {"__params_type__": "positional", "1": "{{primeiro_nome}}"}
    return {"id": "job-1", "lead_id": "lead-1", "job_type": "handoff_rescue",
            "created_at": (AGORA - timedelta(minutes=4)).isoformat(), "metadata": meta,
            "leads": {"name": "Marina"}}


def _processar(job, *, vendedor_em, erro=None):
    sb = MagicMock()
    sb.table.return_value.select.return_value.eq.return_value.eq.return_value.execute.return_value.data = []
    cliente = MagicMock()
    cliente.send_template = AsyncMock(return_value={"messages": [{"id": "wamid.1"}]})
    with (
        patch("app.follow_up.scheduler.get_channel_by_provider_config",
              return_value={"id": "canal-joao", "provider_config": {}}),
        patch("app.follow_up.scheduler.get_supabase", return_value=sb),
        patch("app.follow_up.scheduler.ultima_mensagem_do_vendedor",
              side_effect=erro, return_value=vendedor_em),
        patch("app.follow_up.scheduler.MetaCloudClient", return_value=cliente),
        patch("app.follow_up.scheduler._cancel_job") as cancelar,
        patch("app.follow_up.scheduler._save_followup_wamid"),
        patch("app.follow_up.scheduler._persist_joao_touch_message", new=AsyncMock()),
        patch("app.follow_up.scheduler._persist_joao_handoff_message"),
        patch("app.follow_up.scheduler._mark_sent"),
        patch("app.follow_up.scheduler.resolve_send_target", return_value="5511999990000"),
    ):
        asyncio.run(sch._process_handoff_rescue(job, AGORA))
    return cliente.send_template, cancelar


def test_abertura_nao_sai_se_o_vendedor_ja_escreveu_desde_o_repasse():
    enviar, cancelar = _processar(_job(), vendedor_em=AGORA - timedelta(minutes=1))
    enviar.assert_not_called()
    assert cancelar.call_args.args == ("job-1", sch.RESCUE_CANCEL_VENDEDOR_JA_ESCREVEU)


def test_abertura_sai_se_o_vendedor_nao_escreveu():
    enviar, cancelar = _processar(_job(), vendedor_em=None)
    enviar.assert_called_once()
    cancelar.assert_not_called()


def test_sem_conseguir_ler_a_abertura_fica_para_o_proximo_tick():
    """Não saber se o João já chamou é razão para NÃO mandar agora — e para não cancelar."""
    enviar, cancelar = _processar(_job(), vendedor_em=None, erro=RuntimeError("boom"))
    enviar.assert_not_called()
    cancelar.assert_not_called()


def test_o_contato_antigo_do_repasse_nao_muda():
    """O `automacao_valeria_to_joao` continua como sempre: esta regra é só da abertura nova."""
    enviar, cancelar = _processar(_job(abertura=False), vendedor_em=AGORA - timedelta(minutes=1))
    enviar.assert_called_once()
    cancelar.assert_not_called()
