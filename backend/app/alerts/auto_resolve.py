"""Alertas que se resolvem sozinhos (frente F8, decisão 50 de 30/11/2026).

Medido em 30/11/2026: 4.9 mil alertas abertos em `system_alerts`; 3.434 de SLA de repasse
com 3 resolvidos na história, 543 escalonamentos com 0, 910 "IA sem resposta". Ninguém
clica em "resolver", então o banner deixou de significar alguma coisa.

Regra: o alerta fecha quando a CONDIÇÃO que o abriu deixou de existir, ou quando ficou
velho demais para ainda pedir ação. O que precisa de gente (queixa do lead depois do
repasse) só fecha quando o vendedor respondeu.

    handoff_sla_breach / handoff_sla_escalation
        fecha quando o vendedor mandou mensagem a TODOS os leads do alerta depois dele
        (em qualquer conversa do lead: o repasse nasce no número da IA e a resposta sai
        pelo número do vendedor); ou depois de `DIAS_EXPIRA_SLA` dias.
    ai_unresponsive
        fecha quando toda conversa do alerta recebeu alguma mensagem nossa depois da do
        lead, ou quando a mensagem do lead passou de 24 h (a janela da Meta fechou: a IA
        não pode mais responder de graça, e o caso deixou de ser "IA muda agora").
    lead_post_handoff_complaint / lead_complaint_escalation
        fecha SÓ quando o vendedor respondeu ao lead depois do alerta. Nunca expira.
    followup_jobs_stuck / cadence_dead / llm_down / channel_delivery_silent / memory_parse_fail
        são de momento: fecham com `HORAS_SILENCIO` horas sem um alerta novo do mesmo tipo.
    daily_qa_report
        é relatório, não alerta: fecha com `DIAS_RELATORIO` dias.
    qualquer outro tipo
        não é tocado.

Nada aqui envia mensagem, muda card ou mexe em lead: só `resolved`/`resolved_at` de
`system_alerts`. Todos os alertas fechados numa rodada levam o MESMO `resolved_at`, então
dá para desfazer um lote (`resolved=false where resolved_at = '<instante>'`).

Ligado por `ALERT_AUTO_RESOLVE=on` (padrão: desligado). O primeiro lote fecha o acumulado;
por isso ele é rodado antes em simulação (`scripts/f8/alertas_auto_resolver.py`), com a
contagem mostrada ao Rafael.
"""
from __future__ import annotations

import logging
import os
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable

from app.db.supabase import get_supabase

logger = logging.getLogger(__name__)

TIPOS_SLA = frozenset({"handoff_sla_breach", "handoff_sla_escalation"})
TIPOS_QUEIXA = frozenset({"lead_post_handoff_complaint", "lead_complaint_escalation"})
TIPOS_DE_MOMENTO = frozenset({"followup_jobs_stuck", "cadence_dead", "llm_down",
                              "channel_delivery_silent", "memory_parse_fail"})
TIPO_IA = "ai_unresponsive"
TIPO_RELATORIO = "daily_qa_report"
TIPOS_TRATADOS = TIPOS_SLA | TIPOS_QUEIXA | TIPOS_DE_MOMENTO | {TIPO_IA, TIPO_RELATORIO}

DIAS_EXPIRA_SLA = 14
HORAS_JANELA_META = 24
HORAS_SILENCIO = 24
DIAS_RELATORIO = 7
INTERVALO_MINIMO = timedelta(hours=1)
_LOTE = 100

_ultima_rodada: datetime | None = None


def ligado() -> bool:
    return os.environ.get("ALERT_AUTO_RESOLVE", "off").strip().lower() == "on"


def _ts(valor: Any) -> datetime | None:
    if not valor:
        return None
    if isinstance(valor, datetime):
        return valor if valor.tzinfo else valor.replace(tzinfo=timezone.utc)
    try:
        d = datetime.fromisoformat(str(valor).replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def conversas_do_alerta(alerta: dict[str, Any]) -> list[str]:
    md = alerta.get("metadata") or {}
    ids = md.get("conversation_ids")
    if isinstance(ids, list):
        return [str(i) for i in ids if i]
    return [str(md["conversation_id"])] if md.get("conversation_id") else []


# ── Decisão (pura) ───────────────────────────────────────────────────────────────────
def motivo_para_resolver(alerta: dict[str, Any], *, agora: datetime,
                         conversas: dict[str, dict[str, Any]],
                         resposta_vendedor_por_lead: dict[str, datetime],
                         ultimo_por_tipo: dict[str, datetime]) -> str | None:
    """Por que este alerta pode fechar, ou None para deixá-lo aberto.

    `conversas`: id → {lead_id, last_msg_at, last_customer_message_at}.
    `resposta_vendedor_por_lead`: lead_id → última mensagem do vendedor em qualquer conversa.
    `ultimo_por_tipo`: tipo → `created_at` do alerta mais novo daquele tipo.
    """
    tipo = alerta.get("type")
    criado = _ts(alerta.get("created_at"))
    if tipo not in TIPOS_TRATADOS or criado is None:
        return None
    idade = agora - criado

    if tipo == TIPO_RELATORIO:
        return "relatorio_antigo" if idade >= timedelta(days=DIAS_RELATORIO) else None

    if tipo in TIPOS_DE_MOMENTO:
        ultimo = ultimo_por_tipo.get(tipo) or criado
        parou = agora - ultimo >= timedelta(hours=HORAS_SILENCIO)
        return "parou_de_ocorrer" if parou else None

    convs = [conversas[c] for c in conversas_do_alerta(alerta) if c in conversas]

    if tipo in TIPOS_SLA or tipo in TIPOS_QUEIXA:
        leads = {c.get("lead_id") for c in convs if c.get("lead_id")}
        md = alerta.get("metadata") or {}
        if md.get("lead_id"):
            leads.add(str(md["lead_id"]))
        if leads and all((resposta_vendedor_por_lead.get(l) or criado) > criado for l in leads):
            return "vendedor_respondeu"
        if tipo in TIPOS_SLA and idade >= timedelta(days=DIAS_EXPIRA_SLA):
            return "expirado"
        return None

    # ai_unresponsive
    if not convs:
        # Conversa apagada ou alerta sem ids: sem o que conferir. Vale a janela da Meta.
        return "janela_fechada" if idade >= timedelta(hours=HORAS_JANELA_META) else None
    limite = agora - timedelta(hours=HORAS_JANELA_META)

    def _sem_pendencia(c: dict[str, Any]) -> bool:
        do_lead = _ts(c.get("last_customer_message_at"))
        ultima = _ts(c.get("last_msg_at"))
        if do_lead is None:
            return True
        return (ultima is not None and ultima > do_lead) or do_lead <= limite

    if all(_sem_pendencia(c) for c in convs):
        respondidas = all((_ts(c.get("last_msg_at")) or criado) > (_ts(c.get("last_customer_message_at")) or criado)
                          for c in convs if c.get("last_customer_message_at"))
        return "respondida" if respondidas else "janela_fechada"
    return None


# ── Banco ────────────────────────────────────────────────────────────────────────────
def _fatias(seq: list, n: int) -> Iterable[list]:
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


def _alertas_abertos() -> list[dict[str, Any]]:
    sb = get_supabase()
    todos: list[dict[str, Any]] = []
    inicio = 0
    while True:
        res = (sb.table("system_alerts").select("id, type, created_at, metadata")
               .eq("resolved", False).in_("type", sorted(TIPOS_TRATADOS))
               .order("created_at").range(inicio, inicio + 999).execute())
        linhas = getattr(res, "data", None) or []
        todos.extend(linhas)
        if len(linhas) < 1000:
            return todos
        inicio += 1000


def _conversas(ids: list[str]) -> dict[str, dict[str, Any]]:
    sb = get_supabase()
    out: dict[str, dict[str, Any]] = {}
    for lote in _fatias(sorted(set(ids)), _LOTE):
        res = (sb.table("conversations")
               .select("id, lead_id, last_msg_at, last_customer_message_at")
               .in_("id", lote).execute())
        for c in getattr(res, "data", None) or []:
            out[c["id"]] = c
    return out


def _resposta_vendedor_por_lead(lead_ids: list[str]) -> dict[str, datetime]:
    sb = get_supabase()
    out: dict[str, datetime] = {}
    for lote in _fatias(sorted(set(lead_ids)), _LOTE):
        res = (sb.table("conversations").select("lead_id, last_seller_response_at")
               .in_("lead_id", lote).not_.is_("last_seller_response_at", "null").execute())
        for c in getattr(res, "data", None) or []:
            quando = _ts(c.get("last_seller_response_at"))
            if quando and (c["lead_id"] not in out or quando > out[c["lead_id"]]):
                out[c["lead_id"]] = quando
    return out


def _ultimo_por_tipo() -> dict[str, datetime]:
    sb = get_supabase()
    out: dict[str, datetime] = {}
    for tipo in sorted(TIPOS_DE_MOMENTO):
        res = (sb.table("system_alerts").select("created_at").eq("type", tipo)
               .order("created_at", desc=True).limit(1).execute())
        linhas = getattr(res, "data", None) or []
        quando = _ts(linhas[0]["created_at"]) if linhas else None
        if quando:
            out[tipo] = quando
    return out


def _marcar_resolvidos(ids: list[str], quando: datetime) -> None:
    sb = get_supabase()
    for lote in _fatias(ids, _LOTE):
        (sb.table("system_alerts")
         .update({"resolved": True, "resolved_at": quando.isoformat()})
         .in_("id", lote).eq("resolved", False).execute())


# ── Rodada ───────────────────────────────────────────────────────────────────────────
def resolver_alertas(agora: datetime | None = None, *, aplicar: bool = False) -> dict[str, Any]:
    """Uma rodada. `aplicar=False` (padrão) só conta: é a simulação mostrada antes do lote.

    Devolve `{"abertos": n, "a_resolver": n, "por_tipo_e_motivo": {...}, "ficam_abertos": {...},
    "resolved_at": iso | None}`.
    """
    agora = agora or datetime.now(timezone.utc)
    alertas = _alertas_abertos()
    conv_ids = [c for a in alertas for c in conversas_do_alerta(a)]
    conversas = _conversas(conv_ids) if conv_ids else {}
    lead_ids = [c["lead_id"] for c in conversas.values() if c.get("lead_id")]
    lead_ids += [str((a.get("metadata") or {})["lead_id"]) for a in alertas
                 if (a.get("metadata") or {}).get("lead_id")]
    respostas = _resposta_vendedor_por_lead(lead_ids) if lead_ids else {}
    ultimos = _ultimo_por_tipo()

    resolver: list[str] = []
    contagem: Counter = Counter()
    ficam: Counter = Counter()
    for a in alertas:
        motivo = motivo_para_resolver(a, agora=agora, conversas=conversas,
                                      resposta_vendedor_por_lead=respostas,
                                      ultimo_por_tipo=ultimos)
        if motivo:
            resolver.append(a["id"])
            contagem[f"{a['type']}:{motivo}"] += 1
        else:
            ficam[a["type"]] += 1

    if aplicar and resolver:
        _marcar_resolvidos(resolver, agora)
        logger.info("[ALERTAS] %d alerta(s) resolvidos sozinhos em %s: %s",
                    len(resolver), agora.isoformat(), dict(contagem))
    return {"abertos": len(alertas), "a_resolver": len(resolver),
            "por_tipo_e_motivo": dict(sorted(contagem.items())),
            "ficam_abertos": dict(sorted(ficam.items())),
            "resolved_at": agora.isoformat() if aplicar and resolver else None}


def tick(agora: datetime) -> dict[str, Any] | None:
    """Chamado pelo watchdog a cada volta. Roda no máximo uma vez por hora e só se ligado."""
    global _ultima_rodada
    if not ligado():
        return None
    if _ultima_rodada and agora - _ultima_rodada < INTERVALO_MINIMO:
        return None
    _ultima_rodada = agora
    return resolver_alertas(agora, aplicar=True)
