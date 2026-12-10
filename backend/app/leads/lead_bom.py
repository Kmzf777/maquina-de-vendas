"""Marcação de "lead bom" (S5, 05/12/2026; decisões M1 e E25 do Rafael).

O vendedor (ou um administrador) marca, com um toque dentro do atendimento, o lead que vale a
pena, compre ou não. O CRM guarda quem e quando em `leads.lead_bom*` e uma linha em `lead_events`
(`event_type = 'lead_bom'`, `new_value` = marcado | desmarcado) a cada mudança: o histórico nunca
se apaga.

A marcação vira sinal para Google (`Oportunidade_Criada`) e Meta pela varredura de conversões
(`app/conversions/sweep.py`), como etapa própria `lead_bom`. As regras puras desse sinal moram
aqui, para a varredura só chamar:

- `envio_ligado()`: `CONVERSIONS_LEAD_BOM_ENABLED`, DESLIGADA por padrão e separada de
  `CONVERSIONS_OPPORTUNITY_ENABLED` (que segue bloqueando a oportunidade de orçamento, P1/E3);
- `nome_evento_meta()`: `CONVERSIONS_LEAD_BOM_META_EVENT`, SEM padrão. O nome do evento na Meta
  fica para 07/12 (E25): sem a variável nada vai à Meta;
- `espera()`: `CONVERSIONS_LEAD_BOM_WAIT_MINUTES` (padrão 30; 0 = sem espera). Se há espera antes
  do envio, para dar tempo de desmarcar um toque errado, também fica para 07/12 (E25);
- `janela_meta()`: `CONVERSIONS_META_LEAD_BOM_WINDOW_DAYS` (padrão 90): clique de até 90 dias,
  como a compra (E25, pergunta 4);
- `evento_em(lead, agora)`: a hora do evento, ou None. Lead desmarcado não gera evento. Quem já
  era cliente GERA (E25, pergunta 3): é diferente do evento de lead, que não muda.
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Any

from app.db.supabase import get_supabase

logger = logging.getLogger(__name__)

EVENTO = "lead_bom"
_CAMPOS = "id, lead_bom, lead_bom_em, lead_bom_por, segmento, segmento_fonte, segmento_por, segmento_em"

ESPERA_PADRAO_MIN = 30
ESPERA_MAX_MIN = 24 * 60
JANELA_META_PADRAO_DIAS = 90
JANELA_META_MIN_DIAS = 7


class LeadNaoEncontrado(Exception):
    pass


class Indisponivel(Exception):
    """O banco recusou (o mais provável: a migração da S5 ainda não foi aplicada)."""


# ── Leitura e gravação ──────────────────────────────────────────────────────
def _ler(sb, lead_id: str) -> dict[str, Any]:
    try:
        r = sb.table("leads").select(_CAMPOS).eq("id", lead_id).limit(1).execute()
    except Exception as exc:
        logger.warning("[LEAD_BOM] leitura do lead %s falhou (migração pendente?): %s", lead_id, exc)
        raise Indisponivel(str(exc)) from exc
    if not r.data:
        raise LeadNaoEncontrado(lead_id)
    return r.data[0]


def _estado(lead: dict[str, Any]) -> dict[str, Any]:
    return {
        "lead_id": lead.get("id"),
        "lead_bom": lead.get("lead_bom") is True,
        "lead_bom_em": lead.get("lead_bom_em"),
        "lead_bom_por": lead.get("lead_bom_por"),
        "segmento": lead.get("segmento"),
        "segmento_fonte": lead.get("segmento_fonte"),
        "segmento_por": lead.get("segmento_por"),
        "segmento_em": lead.get("segmento_em"),
    }


def estado(lead_id: str, sb=None) -> dict[str, Any]:
    """O que a tela de conversas mostra: marcação de lead bom e segmento, com origem."""
    return _estado(_ler(sb or get_supabase(), lead_id))


def registrar_evento(sb, lead_id: str, tipo: str, *, de: str | None, para: str | None,
                     metadata: dict[str, Any], quando: datetime) -> None:
    """Linha do histórico (`lead_events`). Fail-soft: o histórico não pode desfazer a mudança."""
    try:
        sb.table("lead_events").insert({
            "lead_id": lead_id, "event_type": tipo, "old_value": de, "new_value": para,
            "metadata": metadata, "occurred_at": quando.isoformat(), "source": "crm",
        }).execute()
    except Exception as exc:
        logger.error("[LEAD_BOM] histórico '%s' do lead %s não gravado: %s", tipo, lead_id, exc)


def definir(lead_id: str, marcado: bool, por: str | None, agora: datetime | None = None,
            sb=None) -> dict[str, Any]:
    """Marca ou desmarca. Idempotente: repetir o estado atual não grava nem cria histórico."""
    sb = sb or get_supabase()
    agora = agora or datetime.now(timezone.utc)
    lead = _ler(sb, lead_id)
    atual = lead.get("lead_bom") is True
    if atual == bool(marcado):
        return {**_estado(lead), "mudou": False}
    campos = {"lead_bom": bool(marcado), "lead_bom_em": agora.isoformat(), "lead_bom_por": por}
    try:
        sb.table("leads").update(campos).eq("id", lead_id).execute()
    except Exception as exc:
        logger.warning("[LEAD_BOM] gravação no lead %s falhou: %s", lead_id, exc)
        raise Indisponivel(str(exc)) from exc
    registrar_evento(sb, lead_id, EVENTO, de="marcado" if atual else "desmarcado",
                     para="marcado" if marcado else "desmarcado", metadata={"por": por}, quando=agora)
    logger.info("[LEAD_BOM] lead %s %s por %s", lead_id, "marcado" if marcado else "desmarcado", por)
    return {**_estado({**lead, **campos}), "mudou": True}


# ── Regras puras do sinal (chamadas pela varredura de conversões) ───────────
def _ligado(nome: str) -> bool:
    return (os.getenv(nome) or "").strip().lower() in ("1", "true", "yes", "on")


def _inteiro(nome: str, padrao: int, minimo: int, maximo: int) -> int:
    try:
        v = int((os.getenv(nome) or "").strip())
    except ValueError:
        v = padrao
    return max(minimo, min(v, maximo))


def envio_ligado() -> bool:
    return _ligado("CONVERSIONS_LEAD_BOM_ENABLED")


def nome_evento_meta() -> str | None:
    return (os.getenv("CONVERSIONS_LEAD_BOM_META_EVENT") or "").strip() or None


def espera() -> timedelta:
    return timedelta(minutes=_inteiro("CONVERSIONS_LEAD_BOM_WAIT_MINUTES", ESPERA_PADRAO_MIN, 0, ESPERA_MAX_MIN))


def janela_meta() -> timedelta:
    return timedelta(days=_inteiro("CONVERSIONS_META_LEAD_BOM_WINDOW_DAYS", JANELA_META_PADRAO_DIAS,
                                   JANELA_META_MIN_DIAS, JANELA_META_PADRAO_DIAS))


def evento_em(lead: dict[str, Any], agora: datetime) -> datetime | None:
    """Hora do evento `lead_bom`: a da marcação em vigor, depois de passada a espera. None se o
    lead não está marcado, não tem data válida ou ainda está na espera. `ja_era_cliente` não
    impede (E25)."""
    if lead.get("lead_bom") is not True:
        return None
    bruto = lead.get("lead_bom_em")
    if isinstance(bruto, datetime):
        em = bruto
    else:
        try:
            em = datetime.fromisoformat(str(bruto).replace("Z", "+00:00")) if bruto else None
        except ValueError:
            em = None
    if em is None:
        return None
    if em.tzinfo is None:
        em = em.replace(tzinfo=timezone.utc)
    return em if agora - em >= espera() else None
