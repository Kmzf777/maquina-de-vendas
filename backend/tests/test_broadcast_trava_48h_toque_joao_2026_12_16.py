"""Trava 1 da H117 (16/12/2026): o disparo em massa não alcança quem recebeu toque do João
nas últimas 48 h — salvo "enviar mesmo assim".

H117, palavras do Rafael: "9 A 10 A 11 A e opção de enviar mesmo assim". Regra: no máximo
1 mensagem de marketing por lead a cada 48 h, venha do disparo em massa ou do follow-up.

A trava mora no WORKER (CAMADA 2.3), ao lado de blacklist, lead quente e template repetido:
assim ela vale venha o disparo de onde vier (tela do CRM, rota do FastAPI, API). Toque
automático do João = job `joao_*` com status `sent`, sem o job de mover (que não manda
mensagem). O lead pulado fica `failed` com o motivo, como nas outras camadas.

"Enviar mesmo assim" grava `broadcast_leads.liberado_trava_48h = true` (migração
20261216_h117_trava_48h): a linha liberada passa pela trava.
"""
import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import app.broadcast.worker as worker_mod
from app.broadcast import trava_48h as trava

AGORA = datetime(2026, 12, 16, 14, 0, tzinfo=timezone.utc)


def _sb_jobs(linhas):
    sb = MagicMock()
    cadeia = sb.table.return_value.select.return_value
    for metodo in ("eq", "like", "gte", "order", "limit"):
        getattr(cadeia, metodo).return_value = cadeia
    cadeia.execute.return_value = MagicMock(data=linhas)
    return sb, cadeia


# ── a leitura ────────────────────────────────────────────────────────────────────

def test_le_o_ultimo_toque_do_joao_nas_ultimas_48h():
    toque = AGORA - timedelta(hours=20)
    sb, cadeia = _sb_jobs([{"sent_at": toque.isoformat(), "metadata": {"template_name": "joao_novo_pl_1"}}])
    assert trava.ultimo_toque_do_joao(sb, "lead-1", now=AGORA) == toque
    assert sb.table.call_args.args[0] == "follow_up_jobs"
    eqs = [c.args for c in cadeia.eq.call_args_list]
    assert ("lead_id", "lead-1") in eqs and ("status", "sent") in eqs
    assert cadeia.like.call_args.args == ("job_type", "joao_%")
    assert cadeia.gte.call_args.args == ("sent_at", (AGORA - timedelta(hours=48)).isoformat())


def test_job_de_mover_nao_e_toque():
    toque = AGORA - timedelta(hours=30)
    sb, _ = _sb_jobs([
        {"sent_at": (AGORA - timedelta(hours=1)).isoformat(), "metadata": {"acao": "mover_etapa"}},
        {"sent_at": toque.isoformat(), "metadata": {}},
    ])
    assert trava.ultimo_toque_do_joao(sb, "lead-1", now=AGORA) == toque


def test_sem_toque_recente_devolve_none():
    sb, _ = _sb_jobs([])
    assert trava.ultimo_toque_do_joao(sb, "lead-1", now=AGORA) is None


# ── a camada ─────────────────────────────────────────────────────────────────────

def test_motivo_quando_ha_toque_recente_e_nada_quando_liberado():
    toque = AGORA - timedelta(hours=5)
    with patch.object(trava, "ultimo_toque_do_joao", return_value=toque):
        motivo = trava.motivo_trava_48h(MagicMock(), "lead-1", liberado=False, now=AGORA)
        assert motivo is not None and motivo.startswith(trava.MOTIVO_TRAVA_48H)
        assert trava.motivo_trava_48h(MagicMock(), "lead-1", liberado=True, now=AGORA) is None


def test_sem_toque_nao_trava():
    with patch.object(trava, "ultimo_toque_do_joao", return_value=None):
        assert trava.motivo_trava_48h(MagicMock(), "lead-1", liberado=False, now=AGORA) is None


def test_erro_de_leitura_nao_trava_fail_open_como_as_outras_camadas():
    with patch.object(trava, "ultimo_toque_do_joao", side_effect=RuntimeError("db")):
        assert trava.motivo_trava_48h(MagicMock(), "lead-1", liberado=False, now=AGORA) is None


# ── no laço do worker (harness de test_broadcast_template_error_pause) ───────────

def _make_send_sb():
    mock_bl = MagicMock()
    mock_bc = MagicMock()
    recovery_chain = MagicMock()
    recovery_chain.eq.return_value = recovery_chain
    recovery_chain.lt.return_value = recovery_chain
    recovery_chain.filter.return_value = recovery_chain
    recovery_chain.execute.return_value = MagicMock(data=[])
    mock_bl.update.return_value = recovery_chain
    mock_bl.update.return_value.eq.return_value.eq.return_value.execute.return_value.data = [{"id": "bl-x"}]
    mock_bc.select.return_value.eq.return_value.single.return_value.execute.return_value.data = {"status": "running"}
    mock_sb = MagicMock()
    mock_sb.table.side_effect = lambda name: mock_bl if name == "broadcast_leads" else mock_bc
    return mock_sb


_BROADCAST = {
    "id": "bc-uuid", "name": "DSP teste", "status": "running", "channel_id": "ch-uuid",
    "template_name": "promo_natal", "template_language_code": "pt_BR",
    "template_variables": {}, "send_interval_min": 0, "send_interval_max": 0,
}


def _bl(i, *, liberado=False):
    return {"id": f"bl-{i}", "liberado_trava_48h": liberado,
            "leads": {"id": f"lead-{i}", "phone": f"551199999000{i}", "wa_id": None, "name": "T"}}


def _run_batch(leads, toque_por_lead):
    provider = AsyncMock()
    provider.send_template = AsyncMock(return_value={"messages": [{"id": "wamid.x"}]})
    patches = dict(
        get_supabase=patch("app.broadcast.worker.get_supabase", return_value=_make_send_sb()),
        pending=patch("app.broadcast.worker.get_pending_broadcast_leads", return_value=leads),
        channel=patch("app.broadcast.worker.get_channel_by_id", return_value={"id": "ch-uuid", "mode": "ai"}),
        provider=patch("app.broadcast.worker.get_provider", return_value=provider),
        blacklist=patch("app.broadcast.worker.is_lead_blacklisted", return_value=False),
        cliente=patch("app.broadcast.worker.lead_is_customer", return_value=False),
        contato_vivo=patch("app.broadcast.worker.lead_recently_engaged", return_value=False),
        dedup=patch("app.broadcast.worker._template_dedup_guardrail", return_value=None),
        toque=patch("app.broadcast.trava_48h.ultimo_toque_do_joao",
                    side_effect=lambda sb, lead_id, now=None: toque_por_lead.get(lead_id)),
        resolve=patch("app.broadcast.worker.resolve_send_target", side_effect=lambda lead, fallback, **k: fallback),
        render=patch("app.broadcast.worker._render_template_body", new=AsyncMock(return_value="txt")),
        mark_sent=patch("app.broadcast.worker.mark_broadcast_lead_sent"),
        mark_failed=patch("app.broadcast.worker.mark_broadcast_lead_failed"),
        inc_sent=patch("app.broadcast.worker.increment_broadcast_sent"),
        inc_failed=patch("app.broadcast.worker.increment_broadcast_failed"),
        requeue=patch("app.broadcast.worker.requeue_broadcast_lead"),
        wamid=patch("app.broadcast.worker.save_broadcast_lead_wamid"),
        note=patch("app.broadcast.worker.record_dispatch_note"),
        conv=patch("app.broadcast.worker.get_or_create_conversation", return_value={"id": "conv-1"}),
        upd_conv=patch("app.broadcast.worker.update_conversation"),
        upd_lead=patch("app.broadcast.worker.update_lead"),
        save_msg=patch("app.broadcast.worker.save_message"),
        trigger=patch("app.automation.triggers.fire_trigger", new_callable=AsyncMock),
        alert=patch("app.alerts.service.create_system_alert"),
        sleep=patch("asyncio.sleep", new_callable=AsyncMock),
    )
    mocks, started = {}, []
    try:
        for name, p in patches.items():
            mocks[name] = p.start()
            started.append(p)
        asyncio.run(worker_mod.process_single_broadcast(dict(_BROADCAST)))
    finally:
        for p in started:
            p.stop()
    mocks["provider_obj"] = provider
    return mocks


def test_no_laco_quem_recebeu_toque_ha_menos_de_48h_e_pulado_com_motivo():
    recente = datetime.now(timezone.utc) - timedelta(hours=6)
    mocks = _run_batch([_bl(1), _bl(2)], {"lead-1": recente})
    falhou = [c.args for c in mocks["mark_failed"].call_args_list]
    assert len(falhou) == 1 and falhou[0][0] == "bl-1"
    assert falhou[0][1].startswith(trava.MOTIVO_TRAVA_48H)
    assert mocks["provider_obj"].send_template.await_count == 1   # só o lead-2 saiu


def test_no_laco_enviar_mesmo_assim_passa_pela_trava():
    recente = datetime.now(timezone.utc) - timedelta(hours=6)
    mocks = _run_batch([_bl(1, liberado=True)], {"lead-1": recente})
    mocks["mark_failed"].assert_not_called()
    assert mocks["provider_obj"].send_template.await_count == 1


# ── a migração ───────────────────────────────────────────────────────────────────

def test_migracao_cria_a_coluna_de_liberacao_com_padrao_falso_e_tem_volta():
    raiz = Path(__file__).resolve().parents[2]
    sql = (raiz / "supabase" / "migrations" / "20261216_h117_trava_48h.sql").read_text(encoding="utf-8").lower()
    assert "alter table" in sql and "broadcast_leads" in sql
    assert "liberado_trava_48h boolean not null default false" in sql
    volta = (raiz / "scripts" / "s3b" / "rollback_20261216_h117_trava_48h.sql").read_text(encoding="utf-8").lower()
    assert "drop column" in volta and "liberado_trava_48h" in volta
