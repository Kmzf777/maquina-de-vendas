"""Entrypoint do worker: uma asyncio.Task isolada por domínio.

Substitui o loop sequencial único de 30s (antigo broadcast/worker.run_worker):
falha ou lentidão em um domínio não atrasa os demais. Domínios quentes são
acordados por eventos (app/events/bus.py) com varredura de fallback; os de
manutenção rodam em tick próprio, mais espaçado (egress).
"""
import asyncio
import logging

from app.worker.runtime import run_event_driven, run_periodic

logger = logging.getLogger(__name__)


async def _broadcasts_tick() -> None:
    from app.broadcast.worker import process_broadcasts, process_scheduled_broadcasts
    await process_scheduled_broadcasts()
    await process_broadcasts()


async def _followups_tick() -> None:
    from app.follow_up.scheduler import process_due_followups
    await process_due_followups()


async def _automation_tick() -> None:
    from app.automation.engine import process_due_enrollments
    from app.automation.triggers import check_polling_triggers
    await check_polling_triggers()
    await process_due_enrollments()


async def _llm_parking_tick() -> None:
    from app.buffer.parking import drain_parked_llm_turns
    await drain_parked_llm_turns()


async def _memory_tick() -> None:
    from app.agent.memory_manager import process_stale_lead_memories
    await process_stale_lead_memories()


async def _channel_health_tick() -> None:
    from app.broadcast.worker import check_meta_channel_health
    await check_meta_channel_health()


async def _reconcile_tick() -> None:
    from app.broadcast.worker import (
        process_wrong_number_deadends,
        reconcile_broadcast_replies,
        reconcile_delivery_timeouts,
        retry_undelivered_cold_sends,
    )
    await asyncio.to_thread(reconcile_broadcast_replies)
    await asyncio.to_thread(reconcile_delivery_timeouts)
    await retry_undelivered_cold_sends()
    await asyncio.to_thread(process_wrong_number_deadends)


async def _ad_spend_sync_tick() -> None:
    # Falha (ou 0 linhas suspeitas) vira system_alert, com dedup de 12 h por plataforma: a v21
    # do Google morreu em 11/08/2026 e ninguém viu porque o erro só ia para o log.
    from app.campaigns.ad_spend_sync import alertar_falhas, sync_all_ad_spend
    res = await sync_all_ad_spend(days=30, origem="automatica")
    await asyncio.to_thread(alertar_falhas, res)


async def _bling_sync_tick() -> None:
    from app.bling.sync import bling_sync_tick
    await bling_sync_tick()


async def _bling_jobs_tick() -> None:
    from app.bling.jobs import bling_jobs_tick
    await bling_jobs_tick()


async def _bling_webhook_tick() -> None:
    from app.bling.webhook_processor import bling_webhook_tick
    await bling_webhook_tick()


async def _bling_pedidos_tick() -> None:
    from app.bling.varredura import bling_pedidos_tick
    await bling_pedidos_tick()


async def _conversions_sweep_tick() -> None:
    from app.conversions.eligibility import dry_run_enabled
    from app.conversions.sweep import run_sweep
    await asyncio.to_thread(run_sweep, dry_run=dry_run_enabled())


async def _conversions_send_tick() -> None:
    from app.conversions.eligibility import dry_run_enabled
    from app.conversions.sender import run_sender
    await asyncio.to_thread(run_sender, dry_run=dry_run_enabled())


async def _valeria_repasse_tick() -> None:
    from app.button_flow.valeria_repasse import varrer
    await varrer()


async def _media_retention_tick() -> None:
    from app.media_retention import service
    await asyncio.to_thread(service.run_retention)


async def _audience_sync_tick() -> None:
    from app.audiences.service import tick
    await tick()


async def _em_atencao_tick() -> None:
    # S16b (H79): alerta de ciclo aberto há 30 dias → "Em atenção" + aviso do pop-up.
    # Desligada sem EM_ATENCAO_ALERTA=on (só conta no log).
    from app.db.supabase import get_supabase
    from app.em_atencao.varredura import varrer_alerta
    await asyncio.to_thread(varrer_alerta, get_supabase())


def _bling_varredura_intervalo() -> int:
    from app.bling.config import varredura_intervalo_segundos
    return varredura_intervalo_segundos()


# (nome, tipo, fn, intervalo/fallback em segundos)
TASK_SPECS = [
    ("broadcasts", "event", _broadcasts_tick, 60),
    ("followups", "event", _followups_tick, 30),
    ("automation", "event", _automation_tick, 30),
    ("llm-parking", "periodic", _llm_parking_tick, 30),
    ("memory", "periodic", _memory_tick, 60),
    ("channel-health", "periodic", _channel_health_tick, 300),
    ("reconcile", "periodic", _reconcile_tick, 300),
    # 3h, não 24h: o tick é ancorado no start do worker, então com 24h o dia corrente
    # aparecia zerado na tela e o último dia sincronizado ficava pela metade (16/09/2026
    # travou às 21h29 UTC, no meio do dia da conta) — o que inflava o ROAS do /trafego.
    # O upsert é idempotente por (plataforma, campanha, dia), então reconferir sai barato.
    ("ad-spend-sync", "periodic", _ad_spend_sync_tick, 10800),
    # Repasse automático de quem mostrou intenção e parou (desligado por padrão).
    ("valeria_repasse_parados", "periodic", _valeria_repasse_tick, 600),
    ("bling-sync", "periodic", _bling_sync_tick, 86400),
    # Rotação de mídia do Storage (cartão da1f51a7): 1x/dia, estreia em dry-run.
    ("media-retention", "periodic", _media_retention_tick, 86400),
    ("bling-jobs", "periodic", _bling_jobs_tick, 30),
    # Varredura de pedidos alterados, por conta (BLING_VARREDURA_HORAS, 1-3 h).
    # Pega webhook perdido e situacao congelada; ver app/bling/varredura.py.
    ("bling-pedidos", "periodic", _bling_pedidos_tick, _bling_varredura_intervalo()),
    # "event": o receiver publica no event bus ao gravar o webhook — o
    # processamento acorda na hora, com varredura de fallback a cada 60s.
    ("bling-webhook", "event", _bling_webhook_tick, 60),
    # Devolução de conversões (spec 2026-10-08-conversoes-ads): a varredura relê ~3 mil leads de
    # 90 dias, então roda a cada 30 min; o envio é barato e roda a cada 5. A janela mais curta
    # (Meta, 7 dias) torna essa latência irrelevante.
    ("conversions-sweep", "periodic", _conversions_sweep_tick, 1800),
    ("conversions-send", "periodic", _conversions_send_tick, 300),
    # Públicos PL/Atacado no Meta e no Google (cartão 4e0494e0): confere a cada 10 min e roda
    # 1x/dia depois da 01:00 (SP); desligado sem AUDIENCE_SYNC_ENABLED.
    ("audience-sync", "periodic", _audience_sync_tick, 600),
    # S16b (H79): de hora em hora; a regra é por dia, então repetir não muda nada.
    ("em-atencao-alerta", "periodic", _em_atencao_tick, 3600),
]


async def run_worker() -> None:
    logger.info("Worker started — %d domínios isolados (event-driven + periódicos)", len(TASK_SPECS))
    tasks = []
    for name, kind, fn, seconds in TASK_SPECS:
        if kind == "event":
            tasks.append(run_event_driven(name, fn, name, seconds))
        else:
            tasks.append(run_periodic(name, fn, seconds))
    await asyncio.gather(*tasks)
