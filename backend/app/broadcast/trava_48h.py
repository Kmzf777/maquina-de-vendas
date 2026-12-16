"""Trava 1 da H117 (16/12/2026): o disparo em massa não alcança quem recebeu toque
automático do João nas últimas 48 h, salvo "enviar mesmo assim".

H117, palavras do Rafael: "9 A 10 A 11 A e opção de enviar mesmo assim". Regra: no máximo 1
mensagem de marketing por lead a cada 48 h, venha do disparo em massa ou do follow-up. O
outro lado (disparo recente adia o toque do João) está em `follow_up.service.esperar_pelo_vendedor`.

Toque automático do João = job `joao_*` com status `sent`, menos o job de mover o card
(`metadata.acao == "mover_etapa"`), que não manda mensagem.

A trava é aplicada pelo worker, lead a lead (CAMADA 2.3): vale venha o disparo de onde vier
(tela, rota do FastAPI, API). A tela só MOSTRA quem sai e grava a liberação
(`broadcast_leads.liberado_trava_48h`). Fail-open como as outras camadas: erro de leitura
não segura o envio.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

logger = logging.getLogger(__name__)

JANELA_TRAVA_48H = timedelta(hours=48)
MOTIVO_TRAVA_48H = "trava_48h"
_ACAO_MOVER_ETAPA = "mover_etapa"


def _parse(valor) -> datetime | None:
    if not valor:
        return None
    try:
        return datetime.fromisoformat(str(valor).replace("Z", "+00:00"))
    except ValueError:
        return None


def ultimo_toque_do_joao(sb, lead_id: str, now: datetime | None = None) -> datetime | None:
    """Quando saiu o último toque automático do João a este lead nas últimas 48 h. LEVANTA em erro."""
    now = now or datetime.now(timezone.utc)
    linhas = (
        sb.table("follow_up_jobs").select("sent_at, metadata")
        .eq("lead_id", lead_id).eq("status", "sent").like("job_type", "joao_%")
        .gte("sent_at", (now - JANELA_TRAVA_48H).isoformat())
        .order("sent_at", desc=True).limit(10).execute().data or []
    )
    for linha in linhas:
        if (linha.get("metadata") or {}).get("acao") == _ACAO_MOVER_ETAPA:
            continue
        momento = _parse(linha.get("sent_at"))
        if momento is not None:
            return momento
    return None


def motivo_trava_48h(sb, lead_id: str | None, *, liberado: bool, now: datetime | None = None) -> str | None:
    """O motivo para pular este lead, ou None. Liberado ("enviar mesmo assim") passa."""
    if liberado or not lead_id:
        return None
    try:
        toque = ultimo_toque_do_joao(sb, lead_id, now=now)
    except Exception as exc:
        logger.warning("[BROADCAST][TRAVA_48H] não li os toques do João de %s: %s (fail-open)", lead_id, exc)
        return None
    if toque is None:
        return None
    return f"{MOTIVO_TRAVA_48H}: toque automático do João em {toque.isoformat()} (H117)"
