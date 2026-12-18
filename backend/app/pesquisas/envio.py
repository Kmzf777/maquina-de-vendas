"""Gatilho de envio da pesquisa de perda e dos dois NPS pós-venda (S17, H116, 15/12/2026).

Duas metades, as duas chamadas pelo agendador do follow-up (`follow_up/scheduler.py`):

  agendar_pesquisas   no começo do tick, no máximo a cada 10 minutos: lê quem pode receber
                      (`pesquisa_perda_publico()` e `nps_publico()`, migração 20261207_s17) e
                      cria um job `pesquisa_perda` / `nps_pos_venda` por lead, dentro da janela
                      do João. Quem já tem job pendente não volta (a função do banco exclui).
  processar_pesquisa  na hora do job: um template por lead por dia, envia pelo número do
                      template (perda: João; NPS: Valéria), grava a mensagem na conversa e
                      abre a pesquisa em `pesquisa_respostas`.

Travas que já existem e valem aqui sem código novo: a rede de parada do agendador (opt-out,
blacklist, número errado) e a trava do pagamento da Meta (131042), lida uma vez por tick.

Fora do teto de 100 das cadências, como a abertura (H113): cada pesquisa tem limite próprio
por dia (`LIMITE_POR_DIA`). Liga por variável de ambiente, uma por pesquisa; sem ela, nem o
banco é lido.
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping

import httpx

from app.button_flow import pesquisa_perda as pp
from app.pesquisas import gravacao, nps
from app.whatsapp.meta import MetaCloudClient, extract_wamid

logger = logging.getLogger(__name__)

TIPO_PERDA = "pesquisa_perda"
TIPO_NPS = "nps_pos_venda"
JOB_TYPES: frozenset[str] = frozenset({TIPO_PERDA, TIPO_NPS})
ENV_LIGADA: dict[str, str] = {TIPO_PERDA: "PESQUISA_PERDA_ENVIO", TIPO_NPS: "NPS_POS_VENDA_ENVIO"}
# Fora do teto de 100 (H113). Perda: 25 por dia (o piloto de 50 sai em 2 dias úteis; o regime
# é ~9 por dia útil). NPS: ~1 por dia útil; 20 é só uma trava contra surpresa.
LIMITE_POR_DIA: dict[str, int] = {TIPO_PERDA: 25, TIPO_NPS: 20}
PILOTO_PERDA = 50  # H57 "1 A": os 50 primeiros só entre quem tem card, os mais recentes
TIPO_DA_PESQUISA: dict[str, str] = {TIPO_PERDA: "perda", TIPO_NPS: "nps"}
INTERVALO_AGENDA = timedelta(minutes=10)
ESPACO_ENTRE_ENVIOS = timedelta(minutes=2)
IDIOMA = "pt_BR"
VARIAVEIS = {"__params_type__": "positional", "1": "{{primeiro_nome}}"}
# O que conta como "template do dia" para um lead (um por dia, regra das cadências).
_TIPOS_COM_TEMPLATE = frozenset({"handoff_rescue"}) | JOB_TYPES

_ultima_agenda: datetime | None = None
_SP = timezone(timedelta(hours=-3))


# ── puro ────────────────────────────────────────────────────────────────────
def ligada(tipo: str, env: Mapping[str, str] | None = None) -> bool:
    env = os.environ if env is None else env
    return str(env.get(ENV_LIGADA[tipo]) or "").strip().lower() in ("on", "1", "true")


def escolher_perda(candidatos: list[dict], ja_enviadas: int, vaga: int) -> list[dict]:
    """Quem sai hoje. Piloto: só quem tem card e só até fechar os 50; depois, a vaga do dia."""
    if vaga <= 0:
        return []
    if ja_enviadas < PILOTO_PERDA:
        com_card = [c for c in candidatos if c.get("deal_id")]
        return com_card[:min(vaga, PILOTO_PERDA - ja_enviadas)]
    return candidatos[:vaga]


def ocasiao_da_perda(ja_enviadas: int) -> str:
    return "piloto" if ja_enviadas < PILOTO_PERDA else "lote"


def template_do(tipo: str, segmento: str | None) -> str:
    if tipo == TIPO_PERDA:
        return pp.TEMPLATE_NOME
    if segmento not in nps.TEMPLATE_POR_SEGMENTO:
        raise ValueError(f"NPS sem segmento válido: {segmento!r}")
    return nps.TEMPLATE_POR_SEGMENTO[segmento]


def horarios(now: datetime, n: int, janela) -> list[datetime]:
    """`n` horários dentro da janela, um a cada 2 minutos, a partir de agora (ou da abertura)."""
    from app.follow_up.service import clamp_na_janela

    base = clamp_na_janela(now, janela)
    return [clamp_na_janela(base + i * ESPACO_ENTRE_ENVIOS, janela) for i in range(n)]


def montar_job(tipo: str, *, lead_id: str, conversation_id: str, channel_id: str,
               phone_number_id: str, template: str, fire_at: datetime, deal_id: str | None,
               vendedor_id: str | None, segmento: str | None, ocasiao: str) -> dict[str, Any]:
    return {
        "job_type": tipo, "lead_id": lead_id, "conversation_id": conversation_id,
        "channel_id": channel_id, "sequence": 1, "status": "pending",
        "fire_at": fire_at.isoformat(),
        "metadata": {
            "template_name": template, "template_variables": dict(VARIAVEIS),
            "phone_number_id": phone_number_id, "pesquisa": tipo, "deal_id": deal_id,
            "vendedor_id": vendedor_id, "segmento": segmento, "ocasiao": ocasiao,
        },
    }


def _inicio_do_dia(now: datetime) -> datetime:
    local = now.astimezone(_SP)
    return local.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)


# ── I/O pequeno (trocado nos testes) ────────────────────────────────────────
def _sb(sb):
    if sb is not None:
        return sb
    from app.db.supabase import get_supabase
    return get_supabase()


def _canal_do_template(sb, template: str) -> tuple[str | None, str | None]:
    """O canal onde o template está aprovado e o phone_number_id dele: a pesquisa sai por ali."""
    linhas = (sb.table("message_templates").select("channel_id").eq("name", template)
              .eq("status", "approved").limit(1).execute().data) or []
    if not linhas:
        return None, None
    from app.channels.service import get_channel
    canal = get_channel(linhas[0]["channel_id"]) or {}
    return canal.get("id"), (canal.get("provider_config") or {}).get("phone_number_id")


def _conversa(lead_id: str, channel_id: str) -> dict:
    from app.conversations.service import get_or_create_conversation
    return get_or_create_conversation(lead_id, channel_id)


def _janela():
    from app.follow_up.service import carregar_janela_do_joao
    return carregar_janela_do_joao()


def _contar(sb, tipo: str, dia: datetime | None = None) -> int:
    """Jobs deste tipo que não foram cancelados: os que SAEM no dia de `dia` (São Paulo), ou todos.

    Conta pelo `fire_at`, não pelo `created_at`: ligada à tarde, a rodada agenda para amanhã, e a
    rodada da meia-noite contava zero e agendava de novo (17/12/2026: saíram 50 num dia de 25).
    """
    q = sb.table("follow_up_jobs").select("id", count="exact").eq("job_type", tipo).neq(
        "status", "cancelled")
    if dia is not None:
        inicio = _inicio_do_dia(dia)
        q = q.gte("fire_at", inicio.isoformat()).lt("fire_at", (inicio + timedelta(days=1)).isoformat())
    res = q.execute()
    return int(res.count if res.count is not None else len(res.data or []))


def _canal_por_numero(phone_number_id: str | None) -> dict | None:
    from app.channels.service import get_channel_by_provider_config
    if not phone_number_id:
        return None
    return get_channel_by_provider_config("phone_number_id", phone_number_id, "meta_cloud")


def _template_hoje(lead_id: str, now: datetime) -> bool:
    """O lead já recebeu algum template automático hoje (dia de São Paulo)? Erro propaga."""
    from app.follow_up.scheduler import JOAO_JOB_TYPES
    sb = _sb(None)
    linhas = (sb.table("follow_up_jobs").select("job_type, sent_at").eq("lead_id", lead_id)
              .eq("status", "sent").gte("sent_at", _inicio_do_dia(now).isoformat())
              .execute().data) or []
    return any(l.get("job_type") in (JOAO_JOB_TYPES | _TIPOS_COM_TEMPLATE) for l in linhas)


def _adiar_para_amanha(job: dict, now: datetime) -> None:
    from app.follow_up.scheduler import _devolver_job_a_pending
    from app.follow_up.service import adiar_job_para_amanha
    adiar_job_para_amanha(job["id"], _sb(None), now=now)
    _devolver_job_a_pending(job["id"])


def _cancelar(job_id: str, motivo: str) -> None:
    from app.follow_up.scheduler import _cancel_job
    _cancel_job(job_id, motivo)


def _finalizar(job_id: str, send_result: dict | None) -> None:
    from app.follow_up.scheduler import _mark_sent, _save_followup_wamid
    _save_followup_wamid(job_id, extract_wamid(send_result))
    _mark_sent(job_id)


async def _persistir(job: dict, canal: dict, template: str, variaveis: dict, send_result) -> None:
    from app.follow_up.scheduler import _persist_joao_touch_message
    await _persist_joao_touch_message(job, canal, template, variaveis, send_result)


# ── agendar ─────────────────────────────────────────────────────────────────
def agendar_pesquisas(now: datetime | None = None, *, sb=None, env: Mapping[str, str] | None = None,
                      forcar: bool = False) -> dict[str, int]:
    """Cria os jobs de hoje. Devolve {tipo: quantos agendou} só das pesquisas ligadas."""
    global _ultima_agenda
    tipos = [t for t in (TIPO_PERDA, TIPO_NPS) if ligada(t, env)]
    if not tipos:
        return {}
    now = now or datetime.now(timezone.utc)
    if not forcar and _ultima_agenda is not None and now - _ultima_agenda < INTERVALO_AGENDA:
        return {}
    _ultima_agenda = now
    sb = _sb(sb)
    resultado: dict[str, int] = {}
    for tipo in tipos:
        try:
            resultado[tipo] = _agendar_tipo(sb, tipo, now)
        except Exception as exc:
            logger.error("[PESQUISA] agendar %s falhou: %s", tipo, exc, exc_info=True)
            resultado[tipo] = 0
    return resultado


def _agendar_tipo(sb, tipo: str, now: datetime) -> int:
    # O dia da vaga é o dia em que o 1º job desta rodada SAIRIA (janela fechada → amanhã).
    vaga = LIMITE_POR_DIA[tipo] - _contar(sb, tipo, dia=horarios(now, 1, _janela())[0])
    if vaga <= 0:
        return 0
    if tipo == TIPO_PERDA:
        candidatos = sb.rpc("pesquisa_perda_publico", {}).execute().data or []
        ja = _contar(sb, tipo)
        escolhidos, ocasiao = escolher_perda(candidatos, ja, vaga), ocasiao_da_perda(ja)
    else:
        escolhidos, ocasiao = (sb.rpc("nps_publico", {}).execute().data or [])[:vaga], "pos_venda"
    feitos = 0
    for c, quando in zip(escolhidos, horarios(now, len(escolhidos), _janela())):
        segmento = c.get("segmento") if tipo == TIPO_NPS else None
        try:
            template = template_do(tipo, segmento)
            channel_id, numero = _canal_do_template(sb, template)
            if not channel_id or not numero:
                logger.error("[PESQUISA] template %s sem canal aprovado — lead %s fica de fora",
                             template, c.get("lead_id"))
                continue
            conversa = _conversa(c["lead_id"], channel_id)
            sb.table("follow_up_jobs").insert(montar_job(
                tipo, lead_id=c["lead_id"], conversation_id=conversa["id"], channel_id=channel_id,
                phone_number_id=numero, template=template, fire_at=quando,
                deal_id=c.get("deal_id"), vendedor_id=c.get("vendedor_id"),
                segmento=segmento, ocasiao=ocasiao)).execute()
            feitos += 1
        except Exception as exc:
            logger.error("[PESQUISA] job %s do lead %s não criado: %s", tipo, c.get("lead_id"), exc)
    logger.info("[PESQUISA] %s: %d agendados (vaga %d)", tipo, feitos, vaga)
    return feitos


# ── enviar ──────────────────────────────────────────────────────────────────
async def processar_pesquisa(job: dict, now: datetime) -> None:
    """Envia o template de UM job de pesquisa e abre a pesquisa. Mesmo tratamento de erro da
    Meta que a abertura do João: 4xx e rejeição embutida cancelam; 5xx e rede, próximo tick."""
    md = job.get("metadata") or {}
    lead = job.get("leads") or {}
    phone = md.get("lead_phone") or lead.get("phone") or ""
    if not phone:
        _cancelar(job["id"], "missing_lead_phone")
        return
    canal = _canal_por_numero(md.get("phone_number_id"))
    if not canal:
        _cancelar(job["id"], "canal_nao_encontrado")
        return
    try:
        if _template_hoje(job["lead_id"], now):
            _adiar_para_amanha(job, now)
            logger.info("[PESQUISA] lead %s já recebeu template hoje — job %s para amanhã",
                        job["lead_id"], job["id"])
            return
    except Exception as exc:
        logger.error("[PESQUISA] não li os templates de hoje do lead %s: %s — próximo tick",
                     job.get("lead_id"), exc)
        return

    template = md.get("template_name") or ""
    variaveis = md.get("template_variables") or dict(VARIAVEIS)
    from app.broadcast.worker import _build_template_components
    from app.leads.service import resolve_send_target

    try:
        send_result = await MetaCloudClient(canal["provider_config"]).send_template(
            resolve_send_target(lead, phone), template,
            components=_build_template_components(variaveis, lead), language_code=IDIOMA)
    except httpx.HTTPStatusError as exc:
        status = exc.response.status_code
        if 400 <= status < 500:
            _cancelar(job["id"], f"meta_permanent_error_{status}")
        logger.error("[PESQUISA] Meta HTTP %s no job %s", status, job["id"])
        return
    except RuntimeError as exc:
        _cancelar(job["id"], "meta_rejected")
        logger.error("[PESQUISA] rejeição da Meta no job %s: %s", job["id"], exc)
        return
    except Exception as exc:
        logger.error("[PESQUISA] falha ao enviar o job %s: %s — próximo tick", job["id"], exc)
        return

    _finalizar(job["id"], send_result)
    await _persistir(job, canal, template, variaveis, send_result)
    aberta = gravacao.abrir(
        job["lead_id"], TIPO_DA_PESQUISA[job.get("job_type") or TIPO_PERDA], template=template,
        ocasiao=md.get("ocasiao") or "lote", deal_id=md.get("deal_id"),
        vendedor_id=md.get("vendedor_id"), segmento=md.get("segmento"), agora=now)
    logger.info("[PESQUISA] %s enviado ao lead %s (job %s, pesquisa %s)", template,
                job["lead_id"], job["id"], aberta)
