"""Recesso de fim de ano do João (H120–H122, 18/12/2026).

H120: o João atende até 23/12, entra em recesso em 24/12 e volta a trabalhar em 04/01.
H121: no recesso, pausar todas as mensagens automáticas do número dele e voltar em 04/01.
H122: o aviso de recesso vai só na abertura automática do repasse, num template NOVO.

A janela fica no CÓDIGO, e não numa chave do banco: o worker entra e sai do recesso sozinho,
sem ninguém mexer na noite de 23/12. Mudar a data é mudar as duas constantes abaixo.

Quem consulta a janela: `service.agendar_cadencias_joao` (não matricula) e o tick de envio
em `scheduler.process_due_followups` (adia toques e pesquisas para a volta; troca o
template da abertura).
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Mapping
from zoneinfo import ZoneInfo

from app.follow_up.service import _clamp_janela_joao

logger = logging.getLogger(__name__)

_SP = ZoneInfo("America/Sao_Paulo")
# [início, fim): 24/12/2026 00:00 até 04/01/2027 00:00, hora de Brasília.
RECESSO_INICIO = datetime(2026, 12, 24, 0, 0, tzinfo=_SP)
RECESSO_FIM = datetime(2027, 1, 4, 0, 0, tzinfo=_SP)

# O template do aviso (H122): 1 parâmetro posicional, o primeiro nome, como a abertura.
TEMPLATE_RECESSO = "joao_abertura_recesso"
# A marca em `metadata.abertura` do job que sai com o aviso de recesso.
ABERTURA_RECESSO = "recesso"


def em_recesso(now: datetime) -> bool:
    """`now` está dentro do recesso? PURA. `now` com fuso (qualquer um)."""
    return RECESSO_INICIO <= now < RECESSO_FIM


def volta_do_recesso() -> datetime:
    """O primeiro horário da janela do João na volta (04/01, início da janela)."""
    return _clamp_janela_joao(RECESSO_FIM)


def adiar_para_a_volta(job: Mapping[str, Any], sb) -> None:
    """Empurra o job para a volta do recesso. NUNCA cancela; falha é engolida (o job segue
    pendente e volta no próximo tick, onde é adiado de novo)."""
    alvo = volta_do_recesso()
    try:
        sb.table("follow_up_jobs").update({"fire_at": alvo.isoformat()}).eq(
            "id", job["id"]).execute()
    except Exception as exc:
        logger.error("[RECESSO] falha ao adiar o job %s: %s", job.get("id"), exc)
        return
    logger.info("[RECESSO] job %s (%s) adiado para %s", job.get("id"), job.get("job_type"),
                alvo.isoformat())


def template_de_recesso_pronto(sb) -> bool:
    """O template do aviso de recesso está aprovado na Meta (espelho `message_templates`)?
    Erro de leitura = não está: a abertura espera a volta em vez de prometer contato."""
    try:
        linhas = sb.table("message_templates").select("status").eq(
            "name", TEMPLATE_RECESSO).limit(1).execute().data or []
    except Exception as exc:
        logger.warning("[RECESSO] não li o template %s: %s", TEMPLATE_RECESSO, exc)
        return False
    return bool(linhas) and str(linhas[0].get("status") or "").strip().lower() == "approved"


def job_com_aviso_de_recesso(job: Mapping[str, Any]) -> dict:
    """O job do repasse (abertura nova ou resgate antigo) trocado para o aviso de recesso."""
    metadata = dict(job.get("metadata") or {})
    metadata["template_name"] = TEMPLATE_RECESSO
    metadata["abertura"] = ABERTURA_RECESSO
    metadata["language_code"] = "pt_BR"   # o resgate antigo sai em `en`
    return {**job, "metadata": metadata}
