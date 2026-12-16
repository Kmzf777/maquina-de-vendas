import asyncio
import base64
import json
import os
import logging
import random
import re
import time
import unicodedata
from datetime import datetime, timedelta, timezone

import httpx

from app.config import settings
from app.leads.service import (
    get_or_create_lead, resolve_send_target, get_lead, advance_deal_on_reply,
)
from app.conversations.service import (
    get_or_create_conversation, activate_conversation,
    update_conversation, save_message,
)
from app.agent.gemini_client import transcribe_audio
from app.agent.orchestrator import (
    run_agent, resolve_prompt_key,
    LLMUnavailableError, LLMBudgetExceededError, LLMQuotaExhaustedError,
)
from app.alerts.service import create_system_alert
from app.agent.persona import resolve_persona_prompt_key
from app.agent_profiles.service import get_profile_id_by_prompt_key
from app.humanizer.splitter import split_into_bubbles
from app.whatsapp.registry import get_provider
from app.whatsapp.meta import extract_wamid
from app.channels.service import get_channel_by_id
from app.follow_up.service import schedule_followup as _schedule_followup
from app.campaigns.service import get_active_enrollment_for_lead as get_active_enrollment
from app.agent.tools import (
    pop_deferred_media, pop_interest_marked, pop_quote_executed, SUPERVISOR_NAME, SUPERVISOR_PHONE,
    EXPORTACAO_NAME, EXPORTACAO_PHONE,
    record_deferred_media_delivery, apply_stage_transition,
)
from app.buffer.prefill import match_prefill_stage
# Os fluxos de botões (Recuperação, ValerIA v1 e v2), cada um com o seu id e o seu
# runner. `fluxo_da_conversa` devolve o id (não um booleano) justamente porque há
# mais de um: um predicado sim/não não diria QUAL motor atende a conversa. Ver
# `_runner_do_fluxo` e `runner.fluxo_efetivo`.
from app.button_flow.flows import FLOW_ID as FLUXO_RECUPERACAO
from app.button_flow.runner import (
    MOTIVO_HANDOFF_FORMAL,
    e_clique_de_botao,
    fluxo_da_conversa,
    fluxo_efetivo,
    run_button_flow,
)
from app.button_flow.valeria_registry import FLOW_ID as FLUXO_VALERIA_BOTOES
from app.button_flow.valeria_registry_v2 import FLOW_ID as FLUXO_VALERIA_BOTOES_V2
from app.button_flow.valeria_runner import processar_inbound as run_valeria_botoes
from app.button_flow.valeria_runner_v2 import processar_inbound as run_valeria_botoes_v2
from app.utils.geo import ddd_to_region
from app.buffer.lead_lock import lead_run_lock

# Kill switch global — mude para True para reativar a Valéria
VALERIA_ENABLED = True
from app.db.supabase import get_supabase, run_with_retry, db_call

logger = logging.getLogger(__name__)


# Conexões HTTP/2 com Supabase/Meta às vezes recebem GOAWAY sob concorrência
# (rajada de disparo), derrubando o save e PERDENDO a mensagem do agente (regressão
# observada: Micheli, João). A política de retry vive em db_call/run_with_retry
# (app/db/supabase.py) — única no repositório; este wrapper existe só para manter
# a assinatura histórica (label primeiro) usada pelos call-sites e testes.
async def _save_with_retry(label: str, fn, *args, **kwargs):
    """Persistência síncrona fora do event loop, com retry de transporte unificado."""
    return await db_call(fn, *args, label=label, **kwargs)


# Delays ASSIMÉTRICOS — limite real da Meta API: o "digitando…" NÃO re-renderiza no
# celular após o 1º balão ser entregue (o app ignora os 200 OK seguintes). Então:
#
# 1º balão (PENSATIVO): o indicador funciona, então vale demorar. A 4 chars/sec
#    (≈10 WPM) clampado em [5s, 15s], menos a latência já gasta pela LLM.
_TYPING_CHARS_PER_SEC: float = 4.0
_MIN_BUBBLE_DELAY: float = 5.0    # seconds — piso do 1º balão
_MAX_BUBBLE_DELAY: float = 15.0   # seconds — teto do 1º balão
# Balões SEGUINTES (SUCESSÃO RÁPIDA): sem indicador visual entre eles, um delay longo
# vira silêncio (parece que travou). Caem rápido em sequência, clampados num range curto
# e engessado — imita alguém que quebrou um texto grande no Enter. Sem pausa de transição.
_SUBSEQUENT_MIN_DELAY: float = 1.5   # seconds
_SUBSEQUENT_MAX_DELAY: float = 2.5   # seconds
# O indicador "digitando…" da Meta expira sozinho (~25s) e pode esfriar antes em rajada.
# Re-pulsamos o payload a cada N segundos durante o sleep para manter o status na tela
# (efetivo sobretudo no 1º balão, onde o indicador realmente aparece).
_TYPING_RENEWAL_INTERVAL: float = 10.0  # seconds


def _typing_secs(text: str) -> float:
    """Tempo 'pensativo' de digitação do 1º balão: clamp(len/CPS, MIN, MAX)."""
    return max(_MIN_BUBBLE_DELAY, min(_MAX_BUBBLE_DELAY, len(text) / _TYPING_CHARS_PER_SEC))


def _subsequent_secs(text: str) -> float:
    """Delay de sucessão rápida p/ balões pós-primeiro: clamp curto e engessado."""
    return max(_SUBSEQUENT_MIN_DELAY, min(_SUBSEQUENT_MAX_DELAY, len(text) / _TYPING_CHARS_PER_SEC))


# Jitter de "reação humana" por faixa horária (auditoria 08/07): as 12 respostas
# do dia saíram TODAS em 16–31s, às 13h, às 18h e às 21h37 — constância inumana.
# O jitter alonga o tempo de digitação do 1º balão (o typing segue pulsando, então
# nunca vira silêncio visual). Bandas em segundos (BRT): comercial, noite, madrugada.
_JITTER_DAY: tuple[float, float] = (0.0, 8.0)        # 08h–18h59
_JITTER_EVENING: tuple[float, float] = (5.0, 20.0)   # 19h–22h59
_JITTER_NIGHT: tuple[float, float] = (10.0, 35.0)    # 23h–07h59
_BRT = timezone(timedelta(hours=-3))


def _human_jitter_enabled() -> bool:
    """Kill-switch por env (HUMAN_REACTION_JITTER=off desliga sem deploy)."""
    return os.environ.get("HUMAN_REACTION_JITTER", "on").strip().lower() not in (
        "off", "0", "false",
    )


def _human_extra_first_delay(
    hour: int, *, enabled: bool = True, rng: "random.Random | None" = None,
) -> float:
    """Segundos extras de 'reação humana' no 1º balão, sorteados por faixa horária."""
    if not enabled:
        return 0.0
    r = rng or random
    if 8 <= hour < 19:
        lo, hi = _JITTER_DAY
    elif 19 <= hour < 23:
        lo, hi = _JITTER_EVENING
    else:
        lo, hi = _JITTER_NIGHT
    return r.uniform(lo, hi)


def _bubble_delays(
    bubbles: list[str], is_rehearsal: bool, llm_latency: float = 0.0,
    extra_first_delay: float = 0.0,
) -> list[float]:
    """Pré-delay ASSIMÉTRICO por balão (ver constantes acima p/ o porquê).

    - Primeiro balão (pensativo): clamp(len/CPS, 5, 15) menos a latência da LLM (piso 0),
      mais o jitter de reação humana (`extra_first_delay`), quando houver.
      É onde o "digitando…" aparece de fato, então a demora é natural.
    - Balões seguintes (sucessão rápida): clamp(len(prev)/CPS, 1.5, 2.5), SEM pausa de
      transição. Como a Meta não re-renderiza o typing aqui, delays longos virariam
      silêncio visual — então caem rápido em sequência.
    - Rehearsal zera tudo (testes/automação não esperam), inclusive o jitter.
    """
    count = len(bubbles)
    if is_rehearsal or count == 0:
        return [0.0] * count

    first_delay = max(0.0, _typing_secs(bubbles[0]) - llm_latency) + max(0.0, extra_first_delay)
    delays = [first_delay]
    for prev_bubble in bubbles[:-1]:
        delays.append(_subsequent_secs(prev_bubble))
    return delays


async def _sleep_with_typing_renewal(delay: float, provider, wamid: str | None) -> None:
    """Aguarda `delay` segundos re-pulsando o "digitando…" a cada _TYPING_RENEWAL_INTERVAL.

    O indicador da Meta expira (~25s) e pode esfriar antes sob carga; sem renovação, em
    delays longos o status some na tela do lead antes do balão chegar. Pulsamos no INÍCIO
    de cada fatia (t=0, t=interval, t=2·interval…) usando sempre o mesmo wamid da última
    mensagem do lead. Best-effort: falha no pulso nunca interrompe a espera. Sem wamid,
    apenas dorme (não há como pulsar pela Cloud API).
    """
    remaining = delay
    while remaining > 0:
        if wamid:
            try:
                await provider.send_typing_indicator(wamid)
            except Exception as e:
                logger.debug(f"[TYPING] renovação falhou: {e}")
        chunk = min(_TYPING_RENEWAL_INTERVAL, remaining)
        await asyncio.sleep(chunk)
        remaining -= chunk


async def _pulse_typing_loop(provider, wamid: str) -> None:
    """Pulsa "digitando…" imediatamente e a cada _TYPING_RENEWAL_INTERVAL até ser cancelado.

    Roda como task de fundo DURANTE o processamento do LLM/tools (antes da 1ª bolha existir).
    O 1º pulso é em t=0 (imediato). Best-effort: falha de pulso nunca derruba o turno.
    """
    try:
        while True:
            try:
                await provider.send_typing_indicator(wamid)
            except Exception as e:
                logger.debug("[TYPING] pulso de processamento falhou: %s", e)
            await asyncio.sleep(_TYPING_RENEWAL_INTERVAL)
    except asyncio.CancelledError:
        pass


def _start_typing_pulse(provider, wamid: str | None, is_rehearsal: bool):
    """Dispara o "digitando…" AGORA e o mantém pulsando enquanto o agente pensa.

    Cobre o vácuo de 30-47s de latência do LLM ANTES da 1ª bolha — sem isso o lead olha
    pra tela vazia e manda outra mensagem (o gatilho da race condition, auditoria
    5544991611703). Sem wamid (nada a referenciar na Cloud API) ou em rehearsal → no-op.
    """
    if not wamid or is_rehearsal:
        return None
    return asyncio.create_task(_pulse_typing_loop(provider, wamid))


def _stop_typing_pulse(task) -> None:
    """Cancela o pulso de digitação (idempotente). A partir daqui o pacing das bolhas
    assume a renovação do indicador via _sleep_with_typing_renewal."""
    if task is not None and not task.done():
        task.cancel()

# Marcador único de falha de áudio — usado tanto no replace do texto quanto na
# detecção de insistência (escalonamento). Mantido como constante para evitar drift.
_AUDIO_FAIL_MARKER = "[audio: nao foi possivel transcrever]"

# Áudio em canal humano: NÃO é falha — a transcrição não foi sequer tentada, porque
# ninguém lê o texto lá (o prompt da Valéria não roda e o chat só mostra o player).
# Marcador próprio, distinto do _AUDIO_FAIL_MARKER de propósito: aquele alimenta o
# _count_recent_failed_audio e escalaria o lead para humano por um problema inexistente.
# O texto casa com _MEDIA_PLACEHOLDERS["audio"] (app/conversations/service.py), que é o
# que a camada de leitura já renderiza para áudio sem conteúdo.
_AUDIO_NO_TRANSCRIPTION_MARKER = "[áudio]"

# B3 (graceful degradation de mídia): mídia visual sem texto vira um marcador legível para
# o agente (a persona reconhece "[imagem]"/"[documento]" via base.py e não diz "chegou cortada").
# Os rótulos devem casar com os marcadores citados na seção "TRATAMENTO DE MÍDIA" do base.py.
_MEDIA_MARKERS = {
    "image": "[imagem]",
    "document": "[documento]",
    "video": "[vídeo]",
    "sticker": "[figurinha]",
}


def _apply_media_signal(resolved_text: str | None, message_type: str | None) -> str:
    """Injeta um marcador legível quando a mensagem é mídia visual SEM texto.

    Imagem/documento/vídeo/figurinha são resolvidos para texto vazio (o id é extraído e o
    conteúdo não é baixado). Sem um sinal textual, o agente recebe "" e divaga. Áudio NÃO entra
    aqui (tem fluxo próprio de transcrição/_AUDIO_FAIL_MARKER). Texto já presente é preservado
    (caption de imagem, por exemplo). Fail-safe: tipo desconhecido → retorna o texto original.
    """
    text = resolved_text or ""
    if text.strip():
        return text
    return _MEDIA_MARKERS.get(message_type or "", text)

# Transcrição de áudio: o endpoint OpenAI-compat do Gemini NÃO expunha
# /audio/transcriptions (Whisper) — a chamada antiga falhava 100% (auditoria
# 2026-06-22: 9 falhas/dia). O caminho suportado é generate_content com bytes
# inline (aceita OGG/opus, formato do áudio do WhatsApp) — hoje via núcleo
# nativo `app.agent.gemini_client.transcribe_audio` (thinking off + teto 2048).
def _audio_mime_type(content_type: str | None) -> str:
    """Normaliza o content-type p/ um mime aceito pelo Gemini.

    O WhatsApp manda 'audio/ogg; codecs=opus' — o parâmetro codecs quebra o Gemini,
    então mantemos só o tipo base. Default audio/ogg (voz do WhatsApp).
    """
    base = (content_type or "").split(";")[0].strip().lower()
    return base or "audio/ogg"


async def _transcribe_audio(
    audio_bytes: bytes, content_type: str | None,
    lead_id: str | None = None, stage: str = "",
) -> str:
    """Transcreve áudio via núcleo Gemini nativo (bytes inline). Levanta em falha.

    FinOps 08/07: transcrição é tarefa MECÂNICA — thinking dinâmico aqui era raciocínio
    pago à toa. O núcleo (`gemini_client.transcribe_audio`) já chama com thinking OFF +
    saída limitada, e o usage_metadata (antes descartado) vira linha de token_usage
    (call_type=media_transcription) para o gasto parar de ser invisível ao budget_guard.
    `lead_id`/`stage` chegam de process_buffered_messages via _resolve_media;
    contabilidade é fail-soft — jamais derruba a transcrição.
    """
    mime = _audio_mime_type(content_type)
    transcript, um = await transcribe_audio(settings.transcription_model, audio_bytes, mime)

    # Contabilidade ANTES da validação de vazio: os tokens foram consumidos mesmo quando a
    # transcrição volta vazia (o núcleo devolve o usage mesmo sem texto).
    try:
        from app.agent.token_tracker import track_token_usage
        track_token_usage(
            lead_id=lead_id,
            stage=stage or "",
            model=settings.transcription_model,
            call_type="media_transcription",
            prompt_tokens=um.prompt_token_count if um else 0,
            # thinking é COBRADO como saída → completion = candidates + thoughts
            completion_tokens=um.billed_output_tokens if um else 0,
            cached_tokens=um.cached_content_token_count if um else 0,
            reasoning_tokens=um.thoughts_token_count if um else 0,
        )
    except Exception as exc:  # contabilidade nunca derruba a transcrição
        logger.warning("[AUDIO] falha ao registrar token_usage da transcrição (ignorado): %s", exc)

    if not transcript:
        raise RuntimeError("transcrição vazia")
    return transcript


async def _download_media_with_retry(provider, media_ref: str, attempts: int = 3, delay: int = 2):
    """download_media com retry em erros transientes (rede/GOAWAY)."""
    last_exc: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            return await provider.download_media(media_ref)
        except Exception as exc:  # noqa: BLE001 — instrumentação: queremos o tipo real
            last_exc = exc
            logger.warning(
                "[AUDIO] download tentativa %d/%d falhou para %s: %s: %s",
                attempt, attempts, media_ref, type(exc).__name__, exc,
            )
            if attempt < attempts:
                await asyncio.sleep(delay)
    raise last_exc


def _fetch_persona_messages(conversation_id: str) -> list[dict]:
    """Histórico leve da conversa para resolução dinâmica de persona (Eixo 1).

    Só precisa de role/sent_by/metadata — ordenado por created_at. Fail-open: em
    qualquer erro de DB retorna [] (→ persona inbound, o default seguro).
    """
    if not conversation_id:
        return []
    try:
        result = (
            get_supabase()
            .table("messages")
            .select("role, sent_by, metadata")
            .eq("conversation_id", conversation_id)
            .order("created_at", desc=False)
            .execute()
        )
        return result.data or []
    except Exception as exc:
        logger.warning("[PERSONA] falha ao buscar mensagens da conv %s: %s", conversation_id, exc)
        return []


def _resolve_agent_profile_id(conversation: dict, channel: dict) -> str | None:
    """Resolve dinamicamente o agent_profile_id desta conversa (Eixo 1).

    A persona é RECOMPUTADA por turno a partir do histórico (ignora o pin estático da
    conversa, que pode estar frio por engano — ver lp_webhook). Regra em app.agent.persona:
    - cold-open frio NÃO respondido e sem humano → valeria_outbound (1º turno reativo);
    - caso contrário (lead respondeu / disparo quente / inbound orgânico / humano) → inbound.

    Para inbound, prefere o agente default do canal; se ausente, resolve via prompt_key.
    """
    messages = _fetch_persona_messages(conversation.get("id"))
    prompt_key = resolve_persona_prompt_key(messages)

    if prompt_key == "valeria_outbound":
        outbound_id = get_profile_id_by_prompt_key("valeria_outbound")
        if outbound_id:
            return outbound_id
        # outbound ausente → fail-open para inbound abaixo

    channel_profile = channel.get("agent_profiles")
    if channel_profile and channel_profile.get("id"):
        return channel_profile.get("id")
    return get_profile_id_by_prompt_key("valeria_inbound")


def _wamid_already_processed(wamid: str) -> bool:
    """Return True if a message with this wamid is already persisted in the messages table.

    This is a durable, defense-in-depth backstop: catches duplicates that survive
    a Redis flush/restart (which would allow the SETNX check at ingestion to pass again).
    Fail-open: on any exception, log a warning and return False — never drop a real message
    because of a DB hiccup.
    """
    try:
        sb = get_supabase()
        result = (
            sb.table("messages")
            .select("id")
            .eq("wamid", wamid)
            .limit(1)
            .execute()
        )
        return len(result.data) > 0
    except Exception as exc:
        logger.warning(
            "[DEDUP-DB] falha ao verificar wamid=%s no banco — fail-open (mensagem será processada): %s",
            wamid, exc,
        )
        return False


def _is_recent_duplicate(
    conversation_id: str, content: str, role: str, window_seconds: int = 30
) -> bool:
    """Return True only if an identical user message was recently saved AND received an assistant reply.

    A user message without a following assistant reply means the agent crashed — allow retry.
    """
    if role != "user":
        # For non-user roles, use simple time-based dedup
        cutoff = (datetime.now(timezone.utc) - timedelta(seconds=window_seconds)).isoformat()
        sb = get_supabase()
        result = (
            sb.table("messages")
            .select("id")
            .eq("conversation_id", conversation_id)
            .eq("role", role)
            .eq("content", content)
            .gte("created_at", cutoff)
            .limit(1)
            .execute()
        )
        return len(result.data) > 0

    # For user messages: only deduplicate if an assistant reply followed the last identical message
    cutoff = (datetime.now(timezone.utc) - timedelta(seconds=window_seconds)).isoformat()
    sb = get_supabase()

    # Find the most recent identical user message within window
    dup = (
        sb.table("messages")
        .select("id, created_at")
        .eq("conversation_id", conversation_id)
        .eq("role", "user")
        .eq("content", content)
        .gte("created_at", cutoff)
        .order("created_at", desc=True)
        .limit(1)
        .execute()
    )
    if not dup.data:
        return False  # No duplicate found

    dup_created_at = dup.data[0]["created_at"]

    # Check if an assistant reply was sent AFTER that duplicate user message
    reply = (
        sb.table("messages")
        .select("id")
        .eq("conversation_id", conversation_id)
        .eq("role", "assistant")
        .gt("created_at", dup_created_at)
        .limit(1)
        .execute()
    )
    # Only skip if a real reply was already sent — otherwise allow retry
    return len(reply.data) > 0


_FRUSTRATION_PATTERNS = [
    r"\bdesisto\b",
    r"\bdesisti\b",
    r"quero falar com (um |uma )?(humano|pessoa|atendente|vendedor)\b",
    r"\bfalar com atendente\b",
    r"\bfalar com (uma )?pessoa\b",
    r"\bfalar com humano\b",
    r"\bme passa (pro|para o) (humano|atendente|vendedor)\b",
    r"atendimento (pessimo|ruim|horrivel|terrivel|uma merda)\b",
    r"nao (quero|vou) (mais )?(falar|conversar) com (robo|ia|bot)\b",
]


async def _check_frustration_guardrail(
    text: str,
    lead_id: str,
    phone: str,
    conversation_id: str,
) -> bool:
    """Return True if a high-confidence frustration signal was found and encaminhar_humano was triggered.

    Bypasses the LLM entirely for unambiguous desistência or explicit human-agent requests.
    Only fires for very clear signals to avoid false positives.
    """
    import re
    import unicodedata

    def _normalize(s: str) -> str:
        return "".join(
            c for c in unicodedata.normalize("NFD", s.lower())
            if unicodedata.category(c) != "Mn"
        )

    normalized = _normalize(text)
    matched = next((p for p in _FRUSTRATION_PATTERNS if re.search(p, normalized)), None)
    if matched is None:
        return False

    logger.warning(
        "[FRUSTRATION_GUARDRAIL] sinal de frustração detectado para lead %s (conv=%s) "
        "— disparando encaminhar_humano direto sem chamar LLM. padrao=%r texto=%r",
        lead_id, conversation_id, matched, text[:120],
    )
    try:
        from app.agent.tools import execute_tool
        await execute_tool(
            "encaminhar_humano",
            {
                "vendedor": "Joao Bras",
                "motivo": "lead demonstrou frustracao ou desistencia — guardrail ativado",
            },
            lead_id=lead_id,
            phone=phone,
            conversation_id=conversation_id,
        )
    except Exception as exc:
        logger.error(
            "[FRUSTRATION_GUARDRAIL] execute_tool(encaminhar_humano) falhou para lead %s: %s",
            lead_id, exc, exc_info=True,
        )
    return True


def _count_recent_failed_audio(conversation_id: str, window_minutes: int = 30) -> int:
    """Conta mensagens recentes do lead cuja transcrição de áudio falhou.

    Usado para escalonar p/ humano quando o lead insiste em áudio que não transcreve,
    em vez de repetir "me manda em texto" num loop (auditoria 2026-06-22: Cris Bonanno).
    Fail-open: 0 em qualquer erro (nunca bloqueia o fluxo por causa da contagem).
    """
    try:
        cutoff = (datetime.now(timezone.utc) - timedelta(minutes=window_minutes)).isoformat()
        sb = get_supabase()
        result = (
            sb.table("messages")
            .select("id")
            .eq("conversation_id", conversation_id)
            .eq("role", "user")
            .ilike("content", f"%{_AUDIO_FAIL_MARKER}%")
            .gte("created_at", cutoff)
            .execute()
        )
        return len(result.data)
    except Exception as exc:
        logger.warning("[AUDIO] falha ao contar áudios sem transcrição p/ conv %s: %s", conversation_id, exc)
        return 0


# Contador de falhas consecutivas do LLM — cobre AMBOS os ramos de esgotamento do
# retry em process_buffered_messages: AMBOS os ramos agora encaminham ao humano via
# _handle_llm_down — `except LLMUnavailableError` (403/429/5xx/conexão) e o `else`
# genérico [AGENT FAILED] (400/401 do Gemini relançado cru pelo orchestrator, ou exceção
# pré-API, que ANTES morria ali em silêncio sem handoff — assinatura do apagão 01-02/07
# e do fantasma do Alessandro 04/07). Ver _handle_agent_exhausted. O limiar
# (_LLM_DOWN_ALERT_THRESHOLD) dispara o alerta llm_down independente de qual ramo esgotou.
_LLM_FAILURE_KEY = "llm:consecutive_failures"
_LLM_DOWN_ALERT_THRESHOLD = 3


async def _reset_llm_failures() -> None:
    """Zera o contador de falhas consecutivas de LLM no 1º sucesso. Fail-soft."""
    try:
        await _get_buffer_redis().delete(_LLM_FAILURE_KEY)
    except Exception as exc:
        logger.debug("[LLM DOWN] falha ao resetar contador: %s", exc)


async def _record_llm_failure() -> int:
    """INCR do contador de falhas consecutivas de LLM. Fail-open (0 em erro)."""
    try:
        return int(await _get_buffer_redis().incr(_LLM_FAILURE_KEY))
    except Exception as exc:
        logger.warning("[LLM DOWN] falha ao incrementar contador: %s", exc)
        return 0


def _broadcast_recently_active(hours: int = 2) -> bool:
    """True se houve envio de broadcast nas últimas `hours` horas.

    Sensibiliza o alerta llm_down durante janela de disparo (auditoria 08/07:
    outage de 13min em cima do run queimou 2/9 respostas e o limiar fixo de 3
    falhas consecutivas nunca disparou). Fail-open=False.
    """
    try:
        sb = get_supabase()
        cutoff = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()
        res = (
            sb.table("broadcast_leads").select("id")
            .gte("sent_at", cutoff).limit(1).execute()
        )
        return isinstance(res.data, list) and bool(res.data)
    except Exception as exc:
        logger.debug("[LLM DOWN] checagem de disparo ativo falhou: %s", exc)
        return False


def _llm_down_reason(exc: Exception) -> str:
    """Mapeia o TIPO da exceção do agente → reason do parking (wartime 10/07).

    Exaustão longa (budget interno / quota-billing do Google) precisa de deadline até
    a virada do dia, não de 30min — sem essa distinção, todo lead que respondia ao
    disparo após o estouro era estacionado por 30min e depois recebia handoff cego
    definitivo (repetição industrializada do incidente de 08/07). A ordem importa:
    ambas as classes herdam de LLMUnavailableError, então o isinstance vem primeiro.
    """
    if isinstance(exc, LLMBudgetExceededError):
        return "budget"
    if isinstance(exc, LLMQuotaExhaustedError):
        return "quota"
    return "transient"


async def _handle_llm_down(
    lead: dict, phone: str, conversation: dict, inbound_text: str | None = None,
    reason: str = "transient",
) -> None:
    """Fallback quando o LLM está fora: encaminha o lead ao humano (cartão do João)
    em vez de fantasmá-lo. Reutiliza encaminhar_humano (desativa IA, cria deal,
    cancela follow-ups, envia o cartão de contato do João, agenda rescue). Fail-soft:
    nenhuma falha aqui pode escalar. Incrementa o contador consecutivo e alerta no
    limiar — que cai para 2 quando há disparo ativo (janela mais sensível).

    `inbound_text` é o texto que disparou o turno: autoresponder de empresa NUNCA
    vira handoff (auditoria 08/07: o bot da gelateria foi encaminhado ao João, que
    ainda mandou follow-up pro robô — dois sistemas conversando).

    Onda 2 (09/07): com LLM_PARKING ligado (default), o turno é ESTACIONADO para
    retry automático no worker em vez de handoff imediato — outage de minutos não
    custa mais o funil do lead (2/9 respostas do run de 08/07 viraram handoff cego).
    O contador/alerta continuam rodando ANTES do desvio; o handoff imediato segue
    sendo o fallback quando o parking está off ou o Redis falha, e o próprio drain
    faz o handoff se a janela de parking estourar com o LLM ainda fora.

    Wartime 10/07: `reason` ("transient"/"budget"/"quota", ver _llm_down_reason) é
    propagado até park_turn, que grava o deadline correspondente (exaustão = virada do
    dia, não 30min). Com reason="budget" o alerta llm_down é SUPRIMIDO — o alerta
    dedicado llm_budget_exceeded (budget_guard) já cobre o incidente e um segundo
    alerta critical seria ruído duplo; o contador de falhas consecutivas continua
    rodando (é ele que zera no 1º sucesso do drain).
    """
    from app.buffer.parking import park_turn, parking_enabled
    _parking_on = False
    try:
        _parking_on = parking_enabled()
    except Exception:
        _parking_on = False
    # Inicializado FORA do try: o contador também alimenta o deadline do parking
    # (auditoria 27/07). Se o Redis cair aqui, `_count` seguia indefinido e o park
    # abaixo levantaria NameError — 0 é o default seguro (janela de 30min, contrato antigo).
    _count = 0
    try:
        _count = await _record_llm_failure()
        _threshold = 2 if _broadcast_recently_active() else _LLM_DOWN_ALERT_THRESHOLD
        if _count >= _threshold and reason != "budget":
            _fire_llm_down_alert(_count, handoff_ativo=not _parking_on)
    except Exception as exc:
        logger.warning("[LLM DOWN] falha ao registrar/alertar contador p/ %s: %s", phone, exc)
    try:
        from app.agent.adherence import detect_autoresponder
        if inbound_text and detect_autoresponder(inbound_text):
            logger.warning(
                "[LLM DOWN] inbound de %s tem cara de autoresponder — handoff suprimido (conv=%s)",
                phone, conversation.get("id"),
            )
            return
    except Exception as exc:
        logger.debug("[LLM DOWN] checagem de autoresponder falhou: %s", exc)
    if _parking_on:
        try:
            if await park_turn(
                conversation, lead, phone, inbound_text,
                reason=reason, failure_count=_count,
            ):
                return  # estacionado — o drain do worker responde ou faz o handoff no prazo
        except Exception as exc:
            logger.error("[LLM DOWN] falha ao estacionar turno p/ %s: %s", phone, exc)
        # Redis fora/falha ao estacionar → degrada para o handoff imediato (abaixo).
    try:
        from app.agent.tools import execute_tool
        await execute_tool(
            "encaminhar_humano",
            {"vendedor": "Joao Bras",
             "motivo": "IA temporariamente indisponível — atendimento encaminhado ao humano"},
            lead_id=lead["id"], phone=phone, conversation_id=conversation["id"],
        )
    except Exception as exc:
        logger.error(
            "[LLM DOWN] falha no handoff automático p/ %s (conv=%s): %s",
            phone, conversation.get("id"), exc, exc_info=True,
        )


_AUTORESPONDER_PROBE = "oi, consigo falar com alguém por aqui?"


async def _handle_autoresponder(
    lead: dict, phone: str, conversation: dict, provider, text: str,
) -> bool:
    """Gate determinístico de autoresponder (caso Letícia, 08/07). True = mensagem
    tratada aqui; o turno NÃO deve marcar lido nem rodar o agente.

    1º hit: UMA sondagem humana curta + marca o lead. 2º+ hit: silêncio + nota
    analítica (número de empresa / mudou de dono). Nunca handoff, nunca funil.
    Fail-soft: qualquer erro devolve False (fluxo normal).
    """
    from app.agent.adherence import detect_autoresponder
    try:
        if not detect_autoresponder(text):
            return False
    except Exception:
        return False
    lead_id = lead.get("id")
    conv_id = conversation.get("id")
    meta = dict(lead.get("metadata") or {})
    hits = int(meta.get("autoresponder_hits") or 0)
    meta["autoresponder_hits"] = hits + 1
    try:
        from app.leads.service import update_lead
        update_lead(lead_id, metadata=meta)
    except Exception as exc:
        logger.warning("[AUTORESPONDER] falha ao marcar hits p/ %s: %s", phone, exc)
    if hits == 0:
        if os.environ.get("REHEARSAL_MODE") != "true":
            try:
                send_result = await provider.send_text(
                    resolve_send_target(lead, phone), _AUTORESPONDER_PROBE,
                )
                save_message(
                    conv_id, lead_id, "assistant", _AUTORESPONDER_PROBE,
                    conversation.get("stage"), sent_by="agent",
                    wamid=extract_wamid(send_result),
                )
            except Exception as exc:
                logger.warning("[AUTORESPONDER] sondagem falhou p/ %s: %s", phone, exc)
        logger.info("[AUTORESPONDER] 1º hit p/ %s — sondagem única enviada", phone)
        return True
    if hits == 1:
        try:
            get_supabase().table("lead_notes").insert({
                "lead_id": lead_id,
                "author": "sistema-autoresponder",
                "content": (
                    "número responde com atendimento automático (provável número de "
                    "empresa ou que mudou de dono) — funil automático silenciado; "
                    "nenhuma sondagem adicional será enviada"
                ),
            }).execute()
        except Exception as exc:
            logger.warning("[AUTORESPONDER] falha ao gravar nota p/ %s: %s", phone, exc)
    logger.info("[AUTORESPONDER] hit %d p/ %s — silêncio", hits + 1, phone)
    return True


async def _handle_agent_exhausted(
    lead: dict, phone: str, conversation: dict, inbound_text: str | None = None,
    reason: str = "transient",
) -> None:
    """Ramo terminal do loop de retry do agente ([AGENT FAILED]).

    Antes: quando `run_agent` esgotava as tentativas por uma exceção genérica (400/401
    do Gemini relançado cru por `_create_with_retry`, erro pré-API, ou qualquer bug
    inesperado), este ramo só INCREMENTAVA o contador e, no limiar, disparava um alerta
    llm_down SEM handoff (handoff_ativo=False) — o lead ficava no vácuo. Era a mesma
    assinatura do apagão 01-02/07 ("400/401 relançado cru morria em silêncio") e a causa
    do fantasma do lead Alessandro (04/07: IA ligada, nenhuma resposta, humano pegou 4h
    depois).

    Agora encaminha ao humano pela MESMA rede do `LLMUnavailableError`
    (`encaminhar_humano` via `_handle_llm_down`, que também registra o contador e dispara
    o alerta llm_down no limiar). Fail-soft de ponta a ponta: nada aqui pode escalar — é
    o último anteparo do turno.

    `reason` (wartime 10/07) segue o mesmo mapeamento de _llm_down_reason. Na prática
    este ramo só recebe exceções genéricas (as LLM* são capturadas antes pelo `except
    LLMUnavailableError` do loop) → default "transient"; o parâmetro existe p/ manter o
    contrato simétrico com _handle_llm_down caso um caller futuro capture diferente.
    """
    conv_id = conversation["id"]
    pop_interest_marked(conv_id)  # não vaza flag p/ o próximo turno
    pop_quote_executed(conv_id)  # idem (Frente B3)
    try:
        await _handle_llm_down(lead, phone, conversation, inbound_text=inbound_text, reason=reason)
    except Exception as exc:  # _handle_llm_down já é fail-soft; guarda extra de segurança
        logger.error(
            "[AGENT FAILED] handoff terminal falhou p/ %s (conv=%s): %s",
            phone, conv_id, exc, exc_info=True,
        )
    _update_last_msg(conv_id)


def _fire_llm_down_alert(count: int, *, handoff_ativo: bool = True) -> None:
    """Grava 1 alerta llm_down em system_alerts (dedup: 1 não-resolvido por hora).

    Espelha o padrão de fire_billing_alert. Transforma o apagão silencioso do LLM em
    incidente visível no CRM (o caso Welita passou sem qualquer alerta). Fail-soft.

    `handoff_ativo` (default True) controla a frase de encaminhamento do alerta. Desde
    04/07 AMBOS os ramos (LLMUnavailableError e o terminal [AGENT FAILED], via
    `_handle_agent_exhausted`) encaminham ao humano antes de alertar, então o valor
    efetivo é sempre True — o handoff automático (João) JÁ foi disparado quando este
    alerta grava. O parâmetro `handoff_ativo=False` é mantido por compatibilidade mas
    não é mais usado por nenhum caller (não há mais ramo "sem handoff").
    """
    try:
        sb = get_supabase()
        cutoff = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
        existing = (
            sb.table("system_alerts").select("id")
            .eq("type", "llm_down").eq("resolved", False)
            .gte("created_at", cutoff).limit(1).execute()
        )
        if existing.data:
            return
    except Exception as exc:
        logger.warning("[LLM DOWN] falha ao checar alerta existente: %s", exc)
    if handoff_ativo:
        encaminhamento = "Leads estão sendo encaminhados automaticamente ao humano (João)."
    else:
        encaminhamento = (
            "Turnos estão sendo ESTACIONADOS para retry automático (LLM_PARKING); "
            "se o LLM não voltar dentro da janela, o worker encaminha ao humano."
        )
    create_system_alert(
        "llm_down",
        "IA (Valéria) indisponível — LLM fora",
        f"{count} turnos consecutivos falharam ao chamar o LLM. {encaminhamento} "
        "Verifique quota/saúde do provedor.",
        severity="critical",
    )


# Ponte pós-handoff (Frente B — casos Maycon/Juliana 01-02/07): depois do handoff a IA
# fica muda no canal da Valéria e o lead que continua escrevendo aqui cai no vácuo.
# A ponte é uma sinalização ESTÁTICA de roteamento (sem LLM — handoff encerra a conversa
# automática por contrato), com cooldown pra nunca virar spam.
#
# O VENDEDOR É PARÂMETRO, não literal (30/09/2026). A ValerIA de botões entrega os leads
# de EXPORTAÇÃO ao Arthur (`agent/tools.EXPORTACAO_NAME`) e o resto ao João; a ponte
# reenviava sempre o cartão do João, com o texto "tá com o João". Um lead do Arthur que
# escrevesse de novo recebia a pessoa errada exatamente no degrau mais caro do funil — a
# troca de número no handoff perde 26% dos leads (131 de 500, Diagnóstico 01/09 p.5), e o
# cartão é o único atalho que o lead tem até quem vai atendê-lo. Quem resolve o
# destinatário é `_vendedor_da_ponte`, e o default continua sendo o João.
def _primeiro_nome_do_cartao(nome: str) -> str:
    """"João - Café Canastra" -> "João": os textos da ponte chamam o vendedor pelo nome.

    Derivado do nome do vCard em vez de escrito à mão para não haver duas grafias do
    mesmo vendedor no módulo — trocar a pessoa em `agent/tools` passa a bastar.
    """
    return (nome.split(" - ")[0].strip().split() or [""])[0]


_BRIDGE_COOLDOWN_SECONDS = 4 * 3600      # 1 ponte a cada 4h por conversa
_BRIDGE_CARD_COOLDOWN_SECONDS = 24 * 3600  # cartão do vendedor no máx 1x/24h por conversa
_BRIDGE_TEXT_MOLDE = (
    "seu atendimento tá com o {vendedor} agora\n\n"
    "se preferir, chama ele direto no contato que te mandei aqui em cima que ele te responde por lá"
)

# Escudo seguro da ponte (auditoria 15/07, casos Itamar/Aislan). ANTES: pergunta de
# negócio pós-handoff → silêncio TOTAL (o lead ficava sem NENHUM retorno, dependente do
# SLA humano). AGORA: aviso curto, NÃO-COMERCIAL, de recebimento — não responde a
# pergunta (o humano ainda lê e responde), só fecha o vácuo. Estático, sem LLM.
_BRIDGE_ACK_MOLDE = (
    "recebi sua mensagem!\n\n"
    "seu atendimento já tá com o {vendedor} e ele te responde por aqui mesmo, tá?"
)
# Reclamação pós-handoff (caso Aislan: cliente queimado devolvido ao mesmo gargalo em
# silêncio) → aviso de escalonamento ao lead + alerta CRÍTICO à gerência.
_BRIDGE_ESCALATION_MOLDE = (
    "puxa, sinto muito por isso\n\n"
    "já sinalizei aqui internamente pra olharem o seu caso com prioridade — "
    "o {vendedor} te responde por aqui"
)

# Os três textos renderizados com o vendedor PADRÃO. Continuam existindo como
# constantes porque são o contrato de copy que a suíte da ponte trava
# (test_processor_handoff_bridge_2026_07_03, test_bridge_*): o conserto de 30/09 é de
# destinatário, não de texto — com o vendedor padrão a ponte é byte a byte a de antes.
_PRIMEIRO_NOME_SUPERVISOR = _primeiro_nome_do_cartao(SUPERVISOR_NAME)
_BRIDGE_TEXT = _BRIDGE_TEXT_MOLDE.format(vendedor=_PRIMEIRO_NOME_SUPERVISOR)
_BRIDGE_ACK_TEXT = _BRIDGE_ACK_MOLDE.format(vendedor=_PRIMEIRO_NOME_SUPERVISOR)
_BRIDGE_ESCALATION_TEXT = _BRIDGE_ESCALATION_MOLDE.format(vendedor=_PRIMEIRO_NOME_SUPERVISOR)
_BRIDGE_ACK_COOLDOWN_SECONDS = 3600            # 1 aviso de recebimento a cada 1h por conversa
_BRIDGE_ESCALATION_COOLDOWN_SECONDS = 12 * 3600  # 1 escalonamento a cada 12h (não spammar a gerência)


def _token_de_vendedor(nome: str | None) -> str:
    """Primeiro nome, sem acento e em minúsculas — a chave de `_PONTE_POR_VENDEDOR`.

    O MESMO vendedor é gravado com grafias diferentes por caminhos diferentes:
    `encaminhar_humano` escreve o que o LLM mandou ("João Brás", "Joao Bras", e o
    default literal "Vendedor"), `button_flow/effects._aplicar_handoff` escreve
    `SUPERVISOR_NAME` ("João - Café Canastra") ou o identificador do registry da
    ValerIA de botões ("Joao Bras", "Arthur"). Casar a string inteira erraria em
    quase todas; o primeiro nome normalizado casa em todas — e os dois destinos de
    transbordo que existem não compartilham primeiro nome.
    """
    cru = unicodedata.normalize("NFKD", (nome or "").strip().lower())
    sem_acento = "".join(ch for ch in cru if not unicodedata.combining(ch))
    return next((parte for parte in re.split(r"[^a-z]+", sem_acento) if parte), "")


# (nome do vCard, telefone) por primeiro nome do vendedor. Reusa `agent/tools`, onde os
# números já moram e de onde `encaminhar_humano` e `valeria_runner.CARTOES` já os leem —
# um segundo lugar com o telefone do vendedor é um segundo lugar para ele ficar velho.
_PONTE_POR_VENDEDOR: dict[str, tuple[str, str]] = {
    _token_de_vendedor(SUPERVISOR_NAME): (SUPERVISOR_NAME, SUPERVISOR_PHONE),
    _token_de_vendedor(EXPORTACAO_NAME): (EXPORTACAO_NAME, EXPORTACAO_PHONE),
}


def _vendedor_da_ponte(lead: dict) -> tuple[str, str, str]:
    """(nome do vCard, telefone, primeiro nome) de quem de fato recebeu ESTE lead.

    A fonte é o carimbo `leads.metadata.handoff.vendedor`, que os DOIS caminhos de
    handoff gravam — `agent/tools.encaminhar_humano` e
    `button_flow/effects._aplicar_handoff` (que também o repete no marcador
    `[encaminhar_humano]` contado pelo KPI do dashboard). Ele já vem em memória:
    `get_or_create_lead` faz `select("*")`, então resolver o destinatário custa zero
    consulta no caminho mais quente do sistema.

    Fail-OPEN no vendedor padrão, e em tudo: carimbo ausente (o lead pré-existente ao
    carimbo estruturado), `metadata` NULL, carimbo corrompido ou nome que não casa com
    ninguém caem todos no João — que é exatamente o comportamento de antes desta
    função. A ponte é uma cortesia de roteamento; nunca pode ser o que derruba o turno.
    """
    meta = lead.get("metadata") if isinstance(lead, dict) else None
    carimbo = meta.get("handoff") if isinstance(meta, dict) else None
    # b67f1c6b: a chave é `metadata.handoff.vendedor_id` (cadastro `vendedores`): quem
    # atende exportação (o Arthur) recebe a ponte do fixo, o resto a do João. O nome fica
    # como reserva — carimbo antigo, sem id, ou id que o cadastro não conhece.
    vendedor_id = carimbo.get("vendedor_id") if isinstance(carimbo, dict) else None
    if isinstance(vendedor_id, str) and vendedor_id:
        try:
            from app.vendedores.service import por_id
            linha = por_id(vendedor_id)
        except Exception as exc:  # fail-open: cai no nome
            logger.warning("[BRIDGE] vendedor %s não resolvido pelo id: %s", vendedor_id, exc)
            linha = None
        if linha:
            nome, telefone = (
                (EXPORTACAO_NAME, EXPORTACAO_PHONE)
                if "exportacao" in (linha.get("segmentos") or [])
                else (SUPERVISOR_NAME, SUPERVISOR_PHONE)
            )
            return nome, telefone, _primeiro_nome_do_cartao(nome)
    registrado = carimbo.get("vendedor") if isinstance(carimbo, dict) else None
    nome, telefone = _PONTE_POR_VENDEDOR.get(
        _token_de_vendedor(registrado if isinstance(registrado, str) else None),
        (SUPERVISOR_NAME, SUPERVISOR_PHONE),
    )
    return nome, telefone, _primeiro_nome_do_cartao(nome)


# Filtro de intenção da ponte (auditoria 11/07): "obrigado" pós-handoff recebia o
# texto de transbordo — ruído em cima de um encerramento social. Vocabulário
# ESTREITO e sem acentos (o texto é normalizado antes): a frase inteira precisa
# ser composta só destes tokens (dúvida real sempre carrega outra palavra ou "?").
_SOCIAL_CLOSING_TOKENS = frozenset({
    "obrigado", "obrigada", "obrigadao", "obg", "brigado", "brigada", "brigadao",
    "agradecido", "agradecida", "agradeco", "gratidao", "valeu", "vlw",
    "ok", "okay", "okk", "blz", "beleza", "show", "top", "joia", "otimo",
    "ta", "to",  # "tá joia", "tô junto" — auditoria 12/07 (casos Bianca/Rosângela)
    "perfeito", "certo", "entendi", "entendido", "tranquilo", "suave",
    "fechou", "fechado", "combinado", "tamo", "tmj", "junto", "juntos",
    "de", "nada", "disponha", "abraco", "abracos", "abs",
    "amem", "deus", "abencoe", "abencoado", "muito", "muita", "mto",
    "te", "pela", "pelo", "atencao", "ate", "mais", "logo", "breve",
})
_SOCIAL_CLOSING_MAX_TOKENS = 6
_SOCIAL_CLOSING_EMOJI = "❤️"

# Vocabulário de negócio da ponte (auditoria 11/07, casos Mateus/Leonardo): pergunta
# substantiva ("Qual o valor da unidade", "valor das sacas no grão") recebia o carimbo
# estático — aborrece o lead e enterra a pergunta que o humano deveria ler. Tokens SEM
# acento (o texto é normalizado antes de comparar). Deliberadamente ABRANGENTE, ao
# contrário do vocabulário social (estreito): aqui superabranger é o fail-safe — um
# silêncio a mais custa menos que um carimbo em cima de pergunta de preço.
_BUSINESS_QUESTION_TOKENS = frozenset({
    "preco", "precos", "valor", "valores", "custo", "custos", "custa", "custam",
    "caro", "cara", "barato", "barata", "quanto", "quantos", "quantas",
    "minimo", "minima", "moq", "lote", "lotes", "tabela", "orcamento",
    "orcamentos",  # plural — auditoria 12/07 (caso Ana Weiss: "vou esperar os outros orçamentos")
    "frete", "prazo", "prazos", "entrega", "desconto", "pagamento",
    "pix", "boleto", "parcela", "parcelas", "parcelado",
    "pedido", "pedidos", "unidade", "unidades", "saca", "sacas",
    "kg", "quilo", "quilos", "kilo", "kilos", "grama", "gramas",
    "grao", "graos", "embalagem", "embalagens", "catalogo",
    "exportacao", "exporta", "exportam", "importacao", "cnpj", "nota", "orcar",
})


def _is_social_closing(text: str | None) -> bool:
    """True para mensagens de encerramento social ("obrigado", "valeu", emoji só).

    Regras (função pura, sem I/O):
    - "?" em qualquer lugar → dúvida, nunca encerramento.
    - Só emoji (sem letra/dígito e sem "?") → encerramento (👍, 🙏…).
    - Senão: normaliza (minúsculas, sem acento), tokeniza por letras/dígitos e
      exige que TODOS os tokens (máx. _SOCIAL_CLOSING_MAX_TOKENS) estejam no
      vocabulário estreito. Qualquer palavra fora dele → dúvida real → ponte.
    """
    if not text or not text.strip():
        return False
    if "?" in text:
        return False
    normalized = unicodedata.normalize("NFKD", text.lower())
    normalized = "".join(ch for ch in normalized if not unicodedata.combining(ch))
    tokens = re.findall(r"[a-z0-9]+", normalized)
    if not tokens:
        # Sem nenhuma palavra: sobra emoji/pontuação. Emoji-only é encerramento;
        # pontuação-só ("...", "!!") não sinaliza dúvida nem pede ponte — também ❤️?
        # Não: exigimos ao menos um emoji de verdade (categoria Symbol) para reagir.
        return any(unicodedata.category(ch).startswith("S") for ch in text)
    if len(tokens) > _SOCIAL_CLOSING_MAX_TOKENS:
        return False
    return all(t in _SOCIAL_CLOSING_TOKENS for t in tokens)


def _looks_like_business_question(text: str | None) -> bool:
    """True para mensagem pós-handoff com cara de pergunta/assunto de negócio.

    Regras (função pura, sem I/O — mesma normalização de _is_social_closing):
    - None/vazio → False;
    - "?" em QUALQUER posição → True (um único "?" basta);
    - qualquer token no vocabulário _BUSINESS_QUESTION_TOKENS → True;
    - senão → False.

    Fail-safe por diretriz: na dúvida a mensagem fica INTOCADA para o humano ler.
    Superabranger é aceitável — o custo de um silêncio a mais é menor que um
    carimbo em cima de pergunta de preço (casos Mateus/Leonardo 11/07).
    """
    if not text or not text.strip():
        return False
    if "?" in text:
        return True
    normalized = unicodedata.normalize("NFKD", text.lower())
    normalized = "".join(ch for ch in normalized if not unicodedata.combining(ch))
    tokens = re.findall(r"[a-z0-9]+", normalized)
    return any(t in _BUSINESS_QUESTION_TOKENS for t in tokens)


# Reclamação sobre o atendimento HUMANO pós-handoff (auditoria 15/07, caso Aislan:
# "faz quase 1 ano tentando negociar e não me enviaram nada… visualizam e não respondem…
# esse aí é um deles que me deixou várias vezes sem me responder"). Casamento por
# SUBSTRING no texto normalizado (as reclamações são frases, não tokens isolados).
# Deliberadamente focado em sinais de FALHA DE SERVIÇO — não confundir com pergunta
# comercial normal (essa cai no aviso de recebimento, não no escalonamento).
_BRIDGE_COMPLAINT_PATTERNS = (
    "nao respond", "nao me respond", "sem me respond", "sem responder", "sem resposta",
    "nao tive retorno", "sem retorno", "nao me deram retorno", "ninguem respond", "ninguem me",
    "visualiza", "nao atende", "nao me atende", "nao me atenderam",
    "nao me enviaram", "nao enviaram", "nao me mandaram", "nao entregaram", "nao entregou",
    "nao chegou", "nao recebi", "nunca recebi", "nao consigo falar", "nao consigo comprar",
    "prometeram", "nao cumpriram", "descaso", "me deixou sem", "me deixaram sem",
    "me deixou varias vezes", "varias vezes sem", "ja tentei varias", "ja tentei de tudo",
    "faz meses", "faz semanas", "meses tentando", "semanas tentando",
    "pessimo atendimento", "atendimento pessimo", "atendimento ruim", "mal atendido", "mau atendido",
    "um absurdo", "que descaso", "enrolando", "enrolacao", "ignoraram", "ignorando", "ta me ignorando",
    "paguei e nao", "ja paguei e",
)


def _looks_like_complaint(text: str | None) -> bool:
    """True para reclamação pós-handoff sobre o ATENDIMENTO HUMANO / pedido não entregue.

    Função pura (mesma normalização das demais). Casa por substring no texto sem acento.
    Fail-safe: escopo estreito em sinais de FALHA DE SERVIÇO — um falso-negativo só cai no
    aviso de recebimento normal; um falso-positivo apenas aciona um alerta a mais à gerência.
    """
    if not text or not text.strip():
        return False
    normalized = unicodedata.normalize("NFKD", text.lower())
    normalized = "".join(ch for ch in normalized if not unicodedata.combining(ch))
    return any(pat in normalized for pat in _BRIDGE_COMPLAINT_PATTERNS)


_REACTION_ONLY_RE = re.compile(r"^\[reagiu com [^\]]*\]$")


def _is_reaction_only_turn(text: str | None, message_type: str | None) -> bool:
    """True quando o inbound é UMA reação isolada (sem texto do lead junto).

    Forense 11/07 (caso Anderson): a reação 🙏 rodava run_agent completo e a IA
    emitia um turno de venda novo — "falando sozinha" na percepção da operação.
    Reação isolada = message_type "reaction" E o texto resolvido é só o marcador
    "[reagiu com X]" (ou vazio, quando o decode do metadata falhou). Texto real
    coalescido junto da reação → turno normal (há pergunta do lead no pacote).
    Função pura — sem I/O.
    """
    if message_type != "reaction":
        return False
    stripped = (text or "").strip()
    if not stripped:
        return True
    return bool(_REACTION_ONLY_RE.match(stripped))


async def _react_to_social_closing(
    lead: dict, phone: str, conversation: dict, provider, inbound_wamid: str | None,
) -> bool:
    """Reage com ❤️ ao encerramento social do lead pós-handoff (fail-soft total).

    Sem wamid não há alvo → silêncio. Janela de 24h fechada, provider sem suporte
    (Evolution herda o default NotImplementedError do base) ou qualquer erro da
    Meta → silêncio; nunca degrada de volta para o texto da ponte.
    """
    if not inbound_wamid:
        return False
    try:
        send_to = resolve_send_target(lead, phone)
        result = await provider.send_reaction(send_to, inbound_wamid, _SOCIAL_CLOSING_EMOJI)
        save_message(
            conversation.get("id"), lead.get("id"), "assistant",
            _SOCIAL_CLOSING_EMOJI, conversation.get("stage"),
            sent_by="bridge", message_type="reaction",
            metadata={"emoji": _SOCIAL_CLOSING_EMOJI, "target_wamid": inbound_wamid},
            wamid=extract_wamid(result),
        )
        logger.info(
            "[BRIDGE] encerramento social — reação %s enviada conv=%s target=%s",
            _SOCIAL_CLOSING_EMOJI, conversation.get("id"), inbound_wamid,
        )
        return True
    except Exception as exc:
        logger.info(
            "[BRIDGE] reação de encerramento falhou (fail-soft, silêncio) conv=%s: %s",
            conversation.get("id"), exc,
        )
        return False


async def _deliver_bridge_notice(
    lead: dict, phone: str, conversation: dict, provider, text: str, marker: str,
) -> bool:
    """Envia um aviso ESTÁTICO da ponte (recebimento/escalonamento) + marcador de QA.

    O cooldown é do CALLER (cada aviso tem a sua janela). Aqui só sai o texto e o
    marcador. Fail-soft total: o marcador é telemetria e nunca pode quebrar o fluxo.
    Retorna True se o texto de fato saiu.
    """
    conv_id = conversation.get("id")
    lead_id = lead.get("id")
    sent = False
    try:
        send_result = await provider.send_text(resolve_send_target(lead, phone), text)
        save_message(
            conv_id, lead_id, "assistant", text, conversation.get("stage"),
            sent_by="bridge", wamid=extract_wamid(send_result),
        )
        sent = True
    except Exception as exc:
        logger.warning("[BRIDGE] falha ao enviar aviso conv=%s: %s", conv_id, exc)
    try:
        save_message(conv_id, lead_id, "system", marker, conversation.get("stage"), sent_by="bridge")
    except Exception as exc:
        logger.warning(
            "[BRIDGE] falha ao salvar marcador de aviso (fail-soft) conv=%s: %s", conv_id, exc,
        )
    return sent


async def _maybe_send_handoff_bridge(
    lead: dict, phone: str, conversation: dict, channel: dict, provider,
    inbound_text: str | None = None, inbound_wamid: str | None = None,
    inbound_message_type: str | None = None,
) -> bool:
    """Ponte estática pós-handoff: avisa o lead com QUEM o atendimento dele já está.

    Casos reais (auditoria 01-02/07): Maycon mandou um áudio reclamando e Juliana
    escreveu 4x seguidas ("Tem algum problema vocês responderem?") depois de já
    terem sido passados pro humano — o gate ai_enabled só logava e retornava,
    deixando os dois no vácuo. Esta ponte fecha esse vácuo SEM rodar a IA (o
    handoff encerra a conversa automática por contrato — isto é só um roteamento).

    Condições (todas): handoff formal — `human_control=True` (distingue de um órfão
    tipo Rafael, sem handoff de verdade, que o watchdog Check 2 cobre) —, sem
    opt-out, não descartado (`stage != 'perdido'`) e fora de rehearsal
    (testes/automação nunca devem gerar tráfego real).

    Cooldown Redis fail-CLOSED: se a chave já existe OU o Redis falhar, NÃO envia.
    Na dúvida, silêncio — martelar o lead de ponte em ponte é pior que um vácuo raro.

    SEMPRE fail-soft: nenhuma falha desta função pode escalar para o processor.
    Retorna True se o texto da ponte foi enviado (o cartão é um bônus dentro dela).
    """
    try:
        if not (
            lead.get("human_control") is True
            and not lead.get("opt_out")
            and lead.get("stage") != "perdido"
            and os.environ.get("REHEARSAL_MODE") != "true"
        ):
            return False

        # Filtro de intenção (11/07): encerramento social não é dúvida — o texto de
        # roteamento aqui era ruído ("obrigado" → "seu atendimento tá com o João…").
        # Reação inbound: silêncio (a Meta rejeita reação-sobre-reação; e reagir a
        # uma mensagem nossa também não é dúvida). Nenhum dos dois consome o
        # cooldown: a próxima dúvida REAL ainda recebe a ponte normalmente.
        if inbound_message_type == "reaction":
            logger.debug(
                "[BRIDGE] inbound é reação — silêncio conv=%s", conversation.get("id"),
            )
            return False
        if _is_social_closing(inbound_text):
            await _react_to_social_closing(lead, phone, conversation, provider, inbound_wamid)
            return False

        # Escada de decisão da ponte (auditoria 15/07 — ESCUDO SEGURO): reação → silêncio;
        # encerramento social → ❤️; RECLAMAÇÃO do atendimento humano → escala p/ gerência +
        # aviso ao lead (caso Aislan); PERGUNTA DE NEGÓCIO → aviso de RECEBIMENTO (não mais
        # silêncio total — caso Itamar: o humano ainda lê e responde, mas o lead não fica no
        # vácuo); resto (vácuo puro Maycon/Juliana) → carimbo + cartão.
        conv_id = conversation.get("id")
        redis = _get_buffer_redis()
        # QUEM recebeu este lead — resolvido UMA vez e usado nos três desfechos da
        # escada. Ver `_vendedor_da_ponte`: os leads de exportação da ValerIA de
        # botões são do Arthur, e mandá-los o cartão do João é mandar a pessoa errada.
        cartao_nome, cartao_fone, vendedor = _vendedor_da_ponte(lead)

        if _looks_like_complaint(inbound_text):
            # Escalonamento fail-OPEN de propósito: perder a reclamação de um cliente
            # queimado é pior que um alerta duplicado raro à gerência (assimetria vs. o
            # ack abaixo, que é fail-closed). Redis fora → ainda alerta uma vez.
            try:
                esc_fresh = await redis.set(
                    f"bridge_escalation:{conv_id}", "1", nx=True,
                    ex=_BRIDGE_ESCALATION_COOLDOWN_SECONDS,
                )
            except Exception as exc:
                logger.warning(
                    "[BRIDGE] Redis indisponível p/ escalonamento — fail-open (alerta 1x) conv=%s: %s",
                    conv_id, exc,
                )
                esc_fresh = True
            if not esc_fresh:
                logger.debug("[BRIDGE] escalonamento em cooldown — silêncio conv=%s", conv_id)
                return False
            logger.warning("[BRIDGE] RECLAMAÇÃO pós-handoff — escalonando p/ gerência conv=%s", conv_id)
            try:
                create_system_alert(
                    type="lead_post_handoff_complaint",
                    title="Reclamacao de lead pos-handoff — escalonar",
                    message=(
                        f"{lead.get('name') or 'sem nome'} ({phone}) reclamou APOS o handoff.\n"
                        f"Mensagem: {(inbound_text or '')[:400]}\n"
                        f"Revisar com prioridade — cliente insatisfeito com o time humano."
                    ),
                    severity="critical",
                    metadata={"lead_id": lead.get("id"), "phone": phone, "conversation_id": conv_id},
                )
            except Exception as exc:
                logger.warning("[BRIDGE] falha ao escalar reclamação (fail-soft) conv=%s: %s", conv_id, exc)
            return await _deliver_bridge_notice(
                lead, phone, conversation, provider,
                _BRIDGE_ESCALATION_MOLDE.format(vendedor=vendedor),
                "[ponte] RECLAMAÇÃO pós-handoff — escalonado para gerência + aviso ao lead",
            )

        if _looks_like_business_question(inbound_text):
            # Aviso de recebimento (não silêncio). Fail-CLOSED no Redis: sem cooldown
            # confiável, melhor calar que arriscar repetir o aviso a cada mensagem.
            try:
                ack_fresh = await redis.set(
                    f"bridge_ack:{conv_id}", "1", nx=True, ex=_BRIDGE_ACK_COOLDOWN_SECONDS,
                )
            except Exception as exc:
                logger.warning(
                    "[BRIDGE] Redis indisponível p/ aviso de recebimento — fail-closed conv=%s: %s",
                    conv_id, exc,
                )
                return False
            if not ack_fresh:
                logger.debug("[BRIDGE] aviso de recebimento em cooldown — silêncio conv=%s", conv_id)
                return False
            logger.info(
                "[BRIDGE] pergunta de negócio pós-handoff — aviso de recebimento conv=%s", conv_id,
            )
            return await _deliver_bridge_notice(
                lead, phone, conversation, provider,
                _BRIDGE_ACK_MOLDE.format(vendedor=vendedor),
                f"[ponte] pergunta de negócio pós-handoff — aviso de recebimento "
                f"enviado ({vendedor} responde)",
            )

        conversation_id = conversation.get("id")
        lead_id = lead.get("id")
        redis = _get_buffer_redis()

        try:
            acquired = await redis.set(
                f"bridge:{conversation_id}", "1", nx=True, ex=_BRIDGE_COOLDOWN_SECONDS,
            )
        except Exception as exc:
            # WARNING (não debug): em prod (log level INFO) uma queda de Redis
            # desligava a ponte inteira sem deixar rastro nenhum — o caminho já é
            # por-mensagem (cooldown natural do próprio fluxo), então 1 linha por
            # falha não vira spam.
            logger.warning(
                "[BRIDGE] Redis indisponível — fail-closed (não envia) conv=%s: %s",
                conversation_id, exc,
            )
            return False
        if not acquired:
            logger.debug("[BRIDGE] cooldown ativo — não reenvia conv=%s", conversation_id)
            return False

        send_to = resolve_send_target(lead, phone)
        # Rastreia se o texto de fato saiu — o retorno da função tem que refletir isso
        # (ver docstring: "Retorna True se o texto da ponte foi enviado"), não apenas
        # que chegamos até aqui sem exceção não-tratada.
        text_sent = False
        texto_da_ponte = _BRIDGE_TEXT_MOLDE.format(vendedor=vendedor)
        try:
            send_result = await provider.send_text(send_to, texto_da_ponte)
            save_message(
                conversation_id, lead_id, "assistant", texto_da_ponte,
                conversation.get("stage"), sent_by="bridge", wamid=extract_wamid(send_result),
            )
            logger.info(
                "[BRIDGE] texto enviado conv=%s channel=%s phone=%s",
                conversation_id, channel.get("id"), phone,
            )
            text_sent = True
        except Exception as exc:
            logger.warning("[BRIDGE] falha ao enviar texto conv=%s: %s", conversation_id, exc)

        # Cartão do vendedor: cooldown bem mais longo (24h) — reenviar o texto a cada 4h
        # não deve martelar o vCard junto (redundante depois da 1ª vez no período).
        try:
            card_acquired = await redis.set(
                f"bridge_card:{conversation_id}", "1", nx=True, ex=_BRIDGE_CARD_COOLDOWN_SECONDS,
            )
        except Exception as exc:
            logger.debug(
                "[BRIDGE] Redis indisponível p/ cooldown de cartão conv=%s: %s",
                conversation_id, exc,
            )
            card_acquired = False
        if card_acquired:
            try:
                await provider.send_contact(
                    send_to, contact_name=cartao_nome, contact_phone=cartao_fone,
                )
                save_message(
                    conversation_id, lead_id, "system",
                    f"[ponte] cartão de contato de {cartao_nome} reenviado",
                    conversation.get("stage"), sent_by="bridge",
                )
                logger.info("[BRIDGE] cartão de %s reenviado conv=%s",
                            cartao_nome, conversation_id)
            except Exception as exc:
                logger.warning(
                    "[BRIDGE] falha ao reenviar cartão conv=%s: %s", conversation_id, exc,
                )

        return text_sent
    except Exception as exc:
        logger.warning(
            "[BRIDGE] falha inesperada — fail-soft conv=%s: %s",
            conversation.get("id") if isinstance(conversation, dict) else None, exc,
        )
        return False


def _optout_deterministico_cabe(channel: dict, lead: dict, conversation: dict) -> bool:
    """True quando o caminho DETERMINISTICO de opt-out deve arbitrar este turno.

    Duas condicoes, e a segunda e a que conserta a colisao com o agente de botoes:

    1. O LLM nao vai arbitrar o turno — canal humano, ValerIA desligada, ou
       `ai_enabled=False`. Para o publico da IA continuam valendo a escada do prompt
       (Anchor-Disrupt-Ask antes de descartar) e o guardrail anti-falso-positivo de
       Blacklist de 22/06: o parser achata clique de botao em texto comum, entao
       blacklistar ali transformaria negativa reflexa digitada em banimento.

    2. A conversa NAO pertence a NENHUM fluxo de botoes. Cada fluxo tem opt-out
       proprio e mais rico (`button_flow/effects.py::_aplicar_optout`): move o card
       para "Descadastrado" e grava `opt_out_evidence`.

       Sem esta condicao os dois caminhos rodam no MESMO turno, porque o rotulo do
       botao de saida do bot e exatamente "Parar mensagens" (`button_flow/flows.py:95`)
       e `is_optout_reply` casa com ele. O primeiro caminho joga TODOS os deals do lead
       na Blacklist (`leads/service.py::move_lead_deals_to_blacklist`, que troca o
       `pipeline_id` sem fechar o card); ai a guarda de funil de `effects._mover_deal`
       (`if pipeline_id != PIPELINE_RECUPERACAO: return False`) recusa mover para
       "Descadastrado", e a etapa nunca recebe ninguem — ressuscitando exatamente o
       defeito que `effects.py:147-158` declara ter consertado.

       POR QUE `fluxo_da_conversa` E NAO UM PREDICADO DE UM FLUXO SO: a condicao e
       "esta conversa e de ALGUM fluxo de botoes". `is_button_flow_conversation`
       responde apenas pela Recuperacao por desenho, e com a ValerIA de botoes ligada
       um lead tocando no opt-out DELA rodaria a colisao acima — a ValerIA entrega
       lead ao vendedor e desliga `ai_enabled`, o que satisfaz a condicao 1 sozinho.

    `fluxo_da_conversa` e fail-open None (devolve None em qualquer erro) e sai sem
    TOCAR NO BANCO quando NENHUM fluxo esta ligado (`config.algum_fluxo_ligado`) — com
    um kill switch por fluxo, o contrato de "sem consulta" e sobre o CONJUNTO, nao mais
    sobre a chave da Recuperacao. Entao com os fluxos off este caminho continua valendo
    para todo mundo.
    """
    sem_llm_no_turno = (
        channel.get("mode", "ai") == "human"
        or not VALERIA_ENABLED
        or lead.get("ai_enabled") is False
    )
    if not sem_llm_no_turno:
        return False
    return fluxo_da_conversa(conversation, channel) is None


def _runner_do_fluxo(fluxo: str | None):
    """Qual runner atende `fluxo`, ou None quando o inbound segue o caminho normal.

    A decisao de despacho isolada numa funcao: `fluxo_da_conversa` diz DE QUEM e a
    conversa e esta diz QUEM a atende. Sao duas perguntas com dois donos — o gate do
    inbound so precisa saber se veio um runner.

    Resolve os runners pelo NOME no modulo (o `if` le as globais em tempo de chamada),
    e nao por uma tabela de funcoes montada no import: uma tabela congelada nao e
    alcancada por `patch.object(processor, "run_button_flow", ...)`, e os testes de
    gate que dirigem `process_buffered_messages` de ponta a ponta (o `_patch_pipeline`
    de tests/test_button_flow_runner_2026_09_09.py e de
    tests/test_valeria_processor_2026_09_30.py) passariam a exercitar o runner de
    verdade contra um Supabase dublado, em silencio.

    Fluxo sem runner devolve None (e ERROR, porque e bug de codigo, nao estado
    normal): um `flow_id` novo em `config._CHAVE_POR_FLUXO` sem uma linha aqui NAO
    pode herdar o runner da Recuperacao — seria o bot dela rodando no fluxo errado, no
    numero pessoal de um vendedor, por esquecimento de uma linha. E a mesma razao pela
    qual os kill switches sao por fluxo.
    """
    if fluxo == FLUXO_VALERIA_BOTOES:
        return run_valeria_botoes
    if fluxo == FLUXO_VALERIA_BOTOES_V2:
        return run_valeria_botoes_v2
    if fluxo == FLUXO_RECUPERACAO:
        return run_button_flow
    if fluxo:
        logger.error(
            "[BUTTON FLOW] fluxo %r esta ligado e nao tem runner no processor — "
            "inbound segue o caminho normal", fluxo,
        )
    return None


async def process_buffered_messages(
    phone: str, combined_text: str, channel_id: str = "",
    wamid: str | None = None, quoted_wamid: str | None = None,
):
    """Process accumulated buffer messages for a lead on a specific channel."""
    try:
        lead = get_or_create_lead(phone)

        # BLOQUEIO (hard opt-out): lead bloqueado não entra no CRM.
        #
        # POSIÇÃO DELIBERADA — aqui, e não mais abaixo. Esta função é o único
        # estreitamento por onde passam TODOS os caminhos inbound (meta_router,
        # webhook/router legado, buffer/flusher e buffer/recovery), e o gate precisa
        # ficar ANTES de:
        #   - get_or_create_conversation / save_message, que criariam a conversa e a
        #     linha em `messages`;
        #   - do unread_count++, que somaria badge de não lida numa conversa bloqueada;
        #   - de advance_deal_on_reply, que moveria o card de volta para 'Respondeu' e
        #     DESFARIA a ida para a Blacklist — um gate depois dele anularia o bloqueio;
        #   - de _resolve_media (download de mídia e transcrição de áudio), o item mais
        #     caro do turno.
        #
        # Consultamos SÓ `opt_out`: get_or_create_lead faz select("*"), então o campo já
        # veio em memória e a checagem custa zero. NÃO chame is_lead_blacklisted aqui — o
        # braço "tem deal no funil Blacklist" custaria uma query Supabase por mensagem
        # recebida, no caminho mais quente do sistema. Ele é dispensável porque a migration
        # 20260918 faz o backfill de opt_out=true em quem já tinha card na Blacklist e o
        # block_lead sempre grava os dois lados.
        #
        # CONSEQUÊNCIA (comportamento pedido, não é bug): as mensagens recebidas enquanto o
        # lead está bloqueado são DESCARTADAS EM DEFINITIVO. Não ficam em `messages` e não
        # reaparecem no desbloqueio — não há fila, buffer nem replay. É exatamente o que o
        # usuário pediu ("suas mensagens não chegam no CRM"); está escrito aqui para
        # ninguém tratar a lacuna no histórico como defeito mais tarde.
        if lead.get("opt_out"):
            logger.info(
                "[BLOQUEADO] inbound descartado — lead %s (phone %s) está com opt_out=true",
                lead.get("id"), phone,
            )
            return

        channel = get_channel_by_id(channel_id) if channel_id else None
        if not channel:
            logger.warning(f"No channel found for {phone} (channel_id={channel_id}), skipping")
            return

        provider = get_provider(channel)
        conversation = get_or_create_conversation(lead["id"], channel_id)
    except Exception as e:
        logger.error(f"Fatal setup error for {phone}: {e}", exc_info=True)
        return

    # Activate conversation when lead first responds after template dispatch
    if conversation.get("status") in ("imported", "template_sent"):
        try:
            activate_conversation(conversation["id"])
            conversation["status"] = "active"
        except Exception as e:
            logger.warning(f"Failed to activate conversation {conversation['id']}: {e}")

    # Resolve media placeholders (also uploads audio to Supabase Storage)
    _media_url: str | None = None
    _message_type: str | None = None
    _document_name: str | None = None
    _metadata: dict | None = None
    try:
        # Transcrição só no canal da IA: em canal humano (número do João) ninguém lê o
        # texto — a Valéria não responde ali e o chat do CRM mostra apenas o player.
        # Mesmo gate de `mode` já usado em follow-up, broadcast e watchdog.
        resolved_text, _media_url, _message_type, _document_name, _metadata = await _resolve_media(
            combined_text, provider, lead_id=lead.get("id"), stage=lead.get("stage") or "",
            transcribe=channel.get("mode", "ai") != "human",
        )
    except Exception as e:
        logger.warning(f"Failed to resolve media for {phone}: {e}")
        resolved_text = combined_text

    # B3 (graceful degradation de mídia): imagem/documento/vídeo/figurinha são resolvidos para
    # texto VAZIO (o marcador é removido em _resolve_media e o conteúdo não é baixado). Sem um
    # sinal textual, o agente recebe "" e divaga ou diz "chegou cortada" — exatamente a cegueira
    # de imagem da auditoria (lead 5561991573036 mandou a arte e foi ignorada). Injeta um marcador
    # legível que a persona reconhece (ver "TRATAMENTO DE MÍDIA" no base.py) e que vira preview no
    # CRM. Áudio tem fluxo próprio (transcrição/_AUDIO_FAIL_MARKER) e não entra aqui.
    resolved_text = _apply_media_signal(resolved_text, _message_type)

    # Dedup (wamid backstop — durable, defense-in-depth): runs FIRST because it is one cheap
    # indexed query with no time-window blind spot, making it the most reliable gate.
    # Rationale: catches duplicates that survive a Redis flush/restart (the SETNX layer at
    # ingestion would re-allow them after a flush, so this DB check is the last-resort backstop).
    # NOT race-safe: two concurrent deliveries of the same wamid can both pass here before either
    # saves. The Redis SETNX layer handles that race; this DB layer is last-resort only.
    if wamid:  # empty-string wamids are intentionally treated as absent (same as None)
        if await asyncio.to_thread(_wamid_already_processed, wamid):
            logger.warning(
                "[DEDUP-DB] wamid=%s já persistido no banco — descartando duplicata para phone=%s",
                wamid, phone,
            )
            return

    # Dedup por conteúdo+tempo SOMENTE quando NÃO há wamid.
    # Quando a Meta fornece wamid (sempre, no fluxo Meta Cloud), os layers por wamid
    # (Redis SETNX na ingestão + _wamid_already_processed acima) são a autoridade: cada
    # mensagem é unicamente identificada, e retries da Meta repetem o MESMO wamid.
    # O dedup por conteúdo dava FALSO POSITIVO em respostas curtas legítimas e repetidas
    # ("sim", "ok", "não") a perguntas consecutivas — wamids distintos, mas mesmo texto
    # dentro da janela → a 2ª resposta era descartada (bug: lead 5534932262600, 2026-06-16).
    # Sem wamid (ex.: providers sem id de mensagem), mantemos a rede de segurança.
    if not wamid and _is_recent_duplicate(conversation["id"], resolved_text, "user"):
        logger.warning(f"Duplicate user message detected for {phone} (sem wamid), skipping")
        return

    # Always save the incoming user message
    try:
        _saved_user = await _save_with_retry(
            f"save user msg {phone}",
            save_message,
            conversation["id"], lead["id"], "user",
            resolved_text, conversation.get("stage"),
            sent_by="user",
            media_url=_media_url,
            message_type=_message_type,
            document_name=_document_name,
            metadata=_metadata,
            wamid=wamid,
            quoted_wamid=quoted_wamid,
        )
    except Exception as e:
        logger.error(f"Failed to save user message for {phone}: {e}", exc_info=True)
        # Abort: do not run agent without persistence — avoids unlogged AI responses
        return

    # Watermark do turno = created_at (autoritativo do DB) da mensagem que engatilhou ESTE
    # worker. É a régua do re-coalescing: se aparecer um inbound do cliente MAIS NOVO que
    # este (ao adquirir o lock OU durante o envio das bolhas), abortamos para o worker
    # posterior — já na fila do lock — responder o contexto COMPLETO numa única resposta,
    # em vez de empilhar blocos atropelados (auditoria 5533999429785, 2026-06-25).
    turn_watermark = _saved_user.get("created_at") if isinstance(_saved_user, dict) else None

    # Registrar resposta ao disparo se o lead tiver um broadcast_lead ativo
    try:
        from app.broadcast.service import record_broadcast_reply
        record_broadcast_reply(lead["id"])
    except Exception as e:
        logger.warning("Failed to record broadcast reply for %s: %s", phone, e)

    # REFLEXO DE SISTEMA (sem LLM): card aberto em stage de pré-resposta (disparo_feito/frio/
    # entrada/novo) de QUALQUER funil da Valéria → 'Respondeu'. A IA não gasta tokens com isso;
    # é um reflexo do backend. Idempotente, nunca regride e auto-escopado (no-op em funil sem
    # 'respondeu'), roda mesmo com ai_enabled=false. Fail-soft.
    try:
        advance_deal_on_reply(lead["id"])
    except Exception as e:
        logger.warning("[REFLEX] advance_deal_on_reply falhou p/ %s: %s", phone, e)

    # OPT-OUT DETERMINÍSTICO (sem LLM) — a saída digna dos templates.
    #
    # Os templates de esteira/disparo trazem um QUICK_REPLY de saída ("Nao tenho interesse",
    # "Parar mensagens"). Só que `leads.opt_out` era gravado exclusivamente pela tool
    # `registrar_optout`, e só o agente LLM a chama. O público das esteiras tem
    # `ai_enabled=False` por definição (o handoff desliga a IA) num número de vendedor que
    # roda `mode='human'` — nos dois casos ESTE fluxo retorna antes do agente. Resultado:
    # apertar o botão cancelava um enrollment e nada mais; como as esteiras reinscrevem o
    # lead depois de terminarem, quem disse "não tenho interesse" voltava a receber.
    #
    # POSIÇÃO: aqui, e não dentro do ramo de `ai_enabled=False`. O gate de canal humano
    # (`mode == 'human'`) retorna ANTES daquele ramo, e é justamente o número do vendedor —
    # gravar lá em baixo não pegaria o público principal da esteira. Também precisa ficar
    # DEPOIS de `advance_deal_on_reply`: aquele reflexo move o card para 'Respondeu' e
    # desfaria a ida para a Blacklist.
    #
    # ESCOPO: só quando o LLM não vai arbitrar este turno. Para o público da IA continuam
    # valendo a escada do prompt (Anchor-Disrupt-Ask antes de descartar) e o guardrail
    # anti-falso-positivo de Blacklist de 22/06 — o parser achata clique de botão em texto
    # comum, então blacklistar aqui transformaria negativa reflexa digitada em banimento.
    if _optout_deterministico_cabe(channel, lead, conversation):
        try:
            from app.campaigns.worker import handle_optout_reply
            handle_optout_reply(lead, resolved_text, conversation["id"])
        except Exception as oe:
            logger.warning("[OPT-OUT] caminho determinístico falhou p/ %s: %s", phone, oe)

    # Notify campaign worker of reply.
    #
    # O TEXTO E O TIPO VÃO JUNTO (§11, 16/09/2026). Até aqui só o id atravessava esta
    # fronteira, e o motor de cadências ficava sabendo apenas que o lead falou: um
    # template com os botões "Continuar" e "Parar atendimento" aplicava a MESMA política
    # aos dois cliques. O dado já estava na mão — `_message_type` vale "button" quando
    # `meta_parser` decodifica um QUICK_REPLY — e era descartado nesta linha.
    try:
        from app.campaigns.worker import handle_campaign_reply
        handle_campaign_reply(lead["id"], resolved_text, _message_type)
    except Exception as ce:
        logger.debug("[CAMPAIGNS] handle_campaign_reply error: %s", ce)

    # Fire keyword_received trigger for automation campaigns
    try:
        import asyncio as _asyncio
        from app.automation.triggers import fire_trigger
        _asyncio.create_task(fire_trigger(
            "message_received",
            lead_id=lead["id"],
            data={"body": resolved_text},
        ))
    except Exception as ke:
        logger.debug("[AUTOMATION] keyword fire_trigger error: %s", ke)

    # Track last inbound message time for WhatsApp 24h window enforcement
    try:
        run_with_retry(
            lambda: get_supabase().table("leads").update(
                {"last_customer_message_at": datetime.now(timezone.utc).isoformat()}
            ).eq("id", lead["id"]).execute(),
            label="last_customer_message_at",
        )
    except Exception as e:
        logger.warning(f"Failed to update last_customer_message_at for {lead['id']}: {e}")

    # Incrementa contador de não-lidas para o vendedor (resetado quando o vendedor responde)
    try:
        current = run_with_retry(
            lambda: get_supabase()
            .table("conversations")
            .select("unread_count")
            .eq("id", conversation["id"])
            .single()
            .execute(),
            label="unread_count read",
        )
        new_count = (current.data.get("unread_count") or 0) + 1
        run_with_retry(
            lambda: get_supabase().table("conversations").update(
                {"unread_count": new_count}
            ).eq("id", conversation["id"]).execute(),
            label="unread_count write",
        )
    except Exception as e:
        logger.warning(f"Failed to increment unread_count for {conversation['id']}: {e}")

    # PESQUISA DE PERDA E NPS (S17, H118): resposta a uma pesquisa aberta é tratada aqui,
    # depois do opt-out (que já fechou quem tocou "Parar mensagens") e antes dos fluxos de
    # botões e da IA — a nota do NPS não pode receber resposta da Valéria por cima.
    # Consumida = fim do turno. Qualquer falha segue o caminho normal.
    try:
        from app.pesquisas.resposta import tratar_resposta
        if await tratar_resposta(lead, conversation, channel, resolved_text, provider=provider):
            _update_last_msg(conversation["id"])
            return
    except Exception as pe:
        logger.warning("[PESQUISA] gancho da resposta falhou p/ %s: %s", phone, pe)

    # Gate de reação isolada (forense 11/07, caso Anderson): reação do lead NÃO é
    # turno de conversa — rodar a IA aqui gerava um turno de venda novo sem o lead
    # ter dito nada. A reação já foi persistida acima (contexto p/ CRM e para o
    # enriquecimento "[O lead reagiu com X]" dos PRÓXIMOS turnos); daqui em diante,
    # silêncio. Roda antes de todos os gates de IA — vale p/ pré e pós-handoff.
    if _is_reaction_only_turn(resolved_text, _message_type):
        logger.info(
            "[REACTION GATE] inbound é reação isolada — sem turno de IA conv=%s phone=%s",
            conversation["id"], phone,
        )
        _update_last_msg(conversation["id"])
        return

    # Gate dos FLUXOS DE BOTÕES (fechados, sem LLM): Recuperação e ValerIA de botões.
    #
    # Um gate para os dois, e o DESPACHO por fluxo (`_runner_do_fluxo`): a posição, a
    # trava por lead e o re-coalescing abaixo são idênticos nos dois — o que muda é só
    # qual motor roda o turno. Dois gates em sequência duplicariam as três coisas e
    # divergiriam na primeira correção feita só em um deles.
    #
    # A POSIÇÃO desta chamada é o desenho inteiro do projeto, não uma conveniência:
    #
    # 1) ANTES do gate de canal humano (logo abaixo) ⇒ o bot funciona no número do
    #    JOÃO (mode='human'). A troca de número no handoff é o maior vazamento medido
    #    do funil: 131 de 500 leads (26%) não fazem o esforço de migrar de conversa
    #    (Diagnóstico 01/09, p.5). Rodar na thread do próprio vendedor elimina o
    #    degrau inteiro — o caminho mais curto do dataset até a venda foi exatamente
    #    esse (clique 16:58:19 → João responde na mesma thread 74s depois → R$ 470).
    #    A justificativa para furar o gate de mode='human' é substantiva: um fluxo
    #    fechado de botões NÃO é IA generativa. Todo texto que sai está declarado em
    #    button_flow/flows.py, revisado uma vez e versionado em código.
    #
    # 2) ANTES de VALERIA_ENABLED e de lead.ai_enabled ⇒ dispensa ligar `ai_enabled`
    #    nos 1.208 leads da coorte do Bling. Eles seguem `false`, e a ValerIA continua
    #    sem nenhum acesso ao número do João — que é o ponto.
    #
    # 3) DEPOIS do gate de reação isolada ⇒ um 👍 do lead não é um turno do fluxo.
    #
    # Fail-open: `fluxo_da_conversa` devolve None em qualquer erro, e sai sem TOCAR NO
    # BANCO quando NENHUM fluxo está ligado (`config.algum_fluxo_ligado`) — com um kill
    # switch por fluxo, o contrato de "sem consulta" é sobre o CONJUNTO dos fluxos, não
    # mais sobre a chave da Recuperação.
    #
    # `fluxo_efetivo` e não `fluxo_da_conversa`: entre a v1 e a v2 da ValerIA, quem
    # está no meio do atendimento termina no fluxo em que começou (o `flow_state.flow`
    # gravado vence o perfil do canal). Fora disso as duas respostas são idênticas —
    # inclusive o None, que é o que mantém o caminho normal e o "sem tocar no banco".
    _rodar_fluxo = _runner_do_fluxo(fluxo_efetivo(conversation, channel))
    if _rodar_fluxo is not None:
        # O LOCK É ADQUIRIDO AQUI, e não movendo o gate para dentro do lock da IA
        # (linha ~1690): o lock da IA vive DEPOIS do gate de canal humano, do
        # VALERIA_ENABLED e do lead.ai_enabled — os três matam este caminho antes de
        # chegar lá (o bot roda no número do João, mode='human', com os 1.208 leads
        # em ai_enabled=false). Mover o gate destruiria as duas razões de ele existir
        # nesta posição. Então o caminho do bot adquire a MESMA trava, aqui.
        #
        # A race é a mesma do lead 5544991611703 (app/buffer/lead_lock.py): dois
        # flushes do mesmo lead em paralelo. Sem trava, dois toques rodam o fluxo
        # duas vezes e duplicam efeito de CRM (dois handoffs, duas tags, duas
        # mensagens). Com trava + releitura do flow_state dentro dela
        # (button_flow/runner.py:_reler_estado), o segundo turno vê o nó já
        # 'encerrado' e o motor devolve `ignorar`.
        #
        # RE-COALESCING COM UMA EXCEÇÃO DELIBERADA: só descartamos turno de TEXTO
        # LIVRE. Um clique nunca é descartado. O turno da IA pode abortar porque o
        # worker posterior relê o histórico inteiro e responde tudo de uma vez; aqui
        # não existe esse resgate — o worker posterior traz o texto DELE, e a
        # identidade do botão (o payload) morre com o turno abortado. O clique é o
        # sinal que o projeto inteiro existe para capturar (35,7% dos cliques
        # positivos viraram venda), e ele é serializado pelo lock de qualquer forma.
        #
        # POR QUE UMA VARIÁVEL FORA DO LOCK: o motivo de o fluxo NÃO ter rodado é
        # lido depois dele (a ponte faz rede e Redis, e segurar a trava do lead
        # durante isso só serializaria inbounds por nada). None cobre os dois
        # caminhos que não chamam runner nenhum — turno stale abortado e runner que
        # atendeu — e é o valor que não aciona a ponte.
        _motivo_do_fluxo: str | None = None
        async with lead_run_lock(lead["id"]):
            _e_clique = e_clique_de_botao(_message_type, _metadata)
            if not _e_clique and (
                _has_newer_inbound(conversation["id"], turn_watermark)
                or await _has_pending_buffered_inbound(phone, channel["id"])
            ):
                logger.info(
                    "[BUTTON FLOW] texto mais novo do lead ao adquirir o lock "
                    "(conv=%s, phone=%s) — turno stale abortado; o worker posterior "
                    "classifica o texto completo.",
                    conversation["id"], phone,
                )
            else:
                # Os dois runners têm a MESMA assinatura de palavra-chave, de
                # propósito (`runner.run_button_flow` e
                # `valeria_runner.processar_inbound`): é o que permite um call-site só
                # e, com ele, uma única cópia da trava e do re-coalescing.
                #
                # E agora a mesma forma de RETORNO: o motivo de o fluxo não ter
                # rodado, ou None quando ele atendeu o turno. `run_button_flow`
                # devolve None sempre, então a Recuperação é byte-idêntica.
                _motivo_do_fluxo = await _rodar_fluxo(
                    lead=lead, conversation=conversation, channel=channel,
                    provider=provider, texto=resolved_text,
                    message_type=_message_type, metadata=_metadata, wamid=wamid,
                )

        # PONTE PÓS-HANDOFF QUANDO O FLUXO DECLINA O TURNO (regressão lida em
        # produção em 01/10): o lead 5511950821962, transbordado ao João em 31/07,
        # escreveu "O kilo sai 25 reais" às 12:47 e recebeu SILÊNCIO. Antes da
        # ativação o gate não reivindicava a conversa, o inbound caía no ramo de
        # `ai_enabled` lá embaixo e a ponte respondia ("recebi sua mensagem! seu
        # atendimento já tá com o João…") — está no histórico dele. Depois da
        # ativação o fluxo reivindica, o runner sai de cena e o `return` abaixo
        # fechava o caminho antes da ponte.
        #
        # Isto NÃO é um fall-through — o inbound não continua. O `return` incondicional
        # segue intacto (é ele que faz de "zero IA" um fato) e nenhum caminho novo
        # alcança `run_agent`. O gate só fala com o lead e retorna.
        #
        # UM motivo, e só ele: `MOTIVO_HANDOFF_FORMAL` é o único em que há pessoa
        # esperando do outro lado. Blacklist pediu para sair — mandar qualquer coisa é
        # o oposto do pedido; etapa de deal incompatível não tem promessa pendente ao
        # lead. A comparação é contra a constante do módulo DONO da frase
        # (`button_flow/runner`), nunca contra uma segunda cópia do texto.
        #
        # SÓ EM CANAL DE IA, que é a outra metade da decisão que
        # `TestOQueOCarimboAindaNaoAlcanca` deixou escrita: no número do próprio
        # vendedor (mode='human') a ponte é absurda — "chama ele direto no contato
        # que te mandei" na thread dele. Este gate roda ANTES do gate de canal humano
        # de propósito, então aqui a checagem tem de ser explícita.
        if (_motivo_do_fluxo == MOTIVO_HANDOFF_FORMAL
                and channel.get("mode", "ai") != "human"):
            await _maybe_send_handoff_bridge(
                lead, phone, conversation, channel, provider,
                inbound_text=resolved_text, inbound_wamid=wamid,
                inbound_message_type=_message_type,
            )
        _update_last_msg(conversation["id"])
        # RETURN INCONDICIONAL, inclusive quando o motor apenas IGNORA o evento.
        # Na Recuperação (número do João, mode='human') seguir o fluxo normal morreria
        # duas linhas abaixo no gate de canal humano — nada mudaria. Na VALERIA DE
        # BOTÕES, que roda no número da ValerIA (mode='ai') com leads de `ai_enabled`
        # ligado, é este return que faz de "zero IA" um fato: sem ele o inbound
        # continuaria até `run_agent` e a IA GENERATIVA falaria no meio de um fluxo
        # fechado de botões — exatamente o que a Decisão 2 do dossiê proíbe.
        # "Ignorado" aqui quer dizer "este evento não move o fluxo" (clique repetido,
        # clique de nível 2 fora de hora, conversa encerrada) — silêncio é a resposta
        # certa, não uma escalada para outro agente.
        return

    # Channel-level gate: human channels never run AI or schedule follow-ups
    if channel.get("mode", "ai") == "human":
        logger.info(
            f"[HUMAN CHANNEL] mode=human — IA e follow-up desativados "
            f"channel_id={channel_id} phone={phone}"
        )
        _update_last_msg(conversation["id"])
        return

    # If AI is disabled globally, skip agent
    if not VALERIA_ENABLED:
        logger.info(
            f"[AI DISABLED] kill switch ativo — conv={conversation['id']} phone={phone}"
        )
        _update_last_msg(conversation["id"])
        return

    # Single AI gate: lead.ai_enabled is the sole source of truth
    if not lead.get("ai_enabled", True):
        logger.info(
            f"[AI DISABLED] lead.ai_enabled=false — conv={conversation['id']} phone={phone}"
        )
        # Ponte pós-handoff (Frente B1): sem isso, um lead já transbordado pro João que
        # continua escrevendo NESTE número cai no vácuo (casos reais Maycon/Juliana,
        # 01-02/07) — a IA está muda por contrato, mas ninguém avisa o lead disso.
        # O contexto do inbound alimenta o filtro de intenção: encerramento social
        # recebe reação ❤️ em vez do texto de roteamento (auditoria 11/07).
        await _maybe_send_handoff_bridge(
            lead, phone, conversation, channel, provider,
            inbound_text=resolved_text, inbound_wamid=wamid,
            inbound_message_type=_message_type,
        )
        _update_last_msg(conversation["id"])
        return

    # Channel gate: if AI_PHONE_NUMBER_ID is configured, only those channels run AI
    allowed_ids = settings.ai_phone_number_ids
    if allowed_ids:
        channel_phone_number_id = (channel.get("provider_config") or {}).get("phone_number_id")
        if channel_phone_number_id not in allowed_ids:
            logger.info(
                f"[AI DISABLED] channel phone_number_id={channel_phone_number_id!r} not in allowlist "
                f"— conv={conversation['id']} phone={phone}"
            )
            _update_last_msg(conversation["id"])
            return

    # Gate de autoresponder (auditoria 08/07, caso Letícia/Duo Gelatto): resposta
    # automática de empresa não é engajamento humano — não marca lido, não roda o
    # agente e nunca vira handoff. 1º hit sonda uma única vez; depois, silêncio.
    try:
        if await _handle_autoresponder(lead, phone, conversation, provider, resolved_text):
            _update_last_msg(conversation["id"])
            return
    except Exception as exc:
        logger.warning("[AUTORESPONDER] gate falhou p/ %s (segue fluxo normal): %s", phone, exc)

    # GATILHO DETERMINÍSTICO DE PREFILL (B1, auditoria 10/07): a frase fixa de prefill de um
    # anúncio ("Olá! Quero saber mais sobre ter a Marca Própria de Café.") deveria mover o lead
    # pro funil certo já na entrada, mas dependia do LLM chamar mudar_stage — falhou em 1 de 4
    # leads (João Marcos preso em pending por 2 turnos, sem catálogo). Aqui o efeito é código:
    # só em stage de ENTRADA (None/''/pending/secretaria) e por IGUALDADE de frase (nunca
    # substring), aplicamos a transição pelo MESMO efeito de mudar_stage e atualizamos
    # conversation["stage"] para o turno atual já enxergar o funil novo (run_agent lê daí).
    # Fail-open: qualquer erro só loga e segue o fluxo normal do LLM.
    try:
        _cur_stage = conversation.get("stage")
        if (_cur_stage or "") in ("", "pending", "secretaria"):
            _matched_stage = None
            for _line in resolved_text.split("\n"):
                _matched_stage = match_prefill_stage(_line)
                if _matched_stage:
                    break
            if _matched_stage and _matched_stage != _cur_stage:
                if apply_stage_transition(lead["id"], conversation["id"], _matched_stage):
                    conversation["stage"] = _matched_stage
                    logger.info(
                        "[PREFILL STAGE] frase de prefill moveu conv %s (lead %s) de %r p/ %r",
                        conversation["id"], lead["id"], _cur_stage, _matched_stage,
                    )
    except Exception as exc:
        logger.warning(
            "[PREFILL STAGE] gatilho de prefill falhou p/ conv %s (fail-open, segue LLM): %s",
            conversation.get("id"), exc,
        )

    # Resolve agent profile: conversation takes priority over channel default
    # None means no explicit profile — orchestrator defaults to valeria_inbound
    agent_profile_id = _resolve_agent_profile_id(conversation, channel)
    # Persona (prompt_key) usada nesta resposta — persistida para rastreabilidade.
    agent_persona = resolve_prompt_key(agent_profile_id)
    # Sincroniza a persona efetiva na conversa para o frontend exibir a mesma persona que rodou.
    _sync_conversation_persona(conversation, agent_persona)

    # Frustration guardrail: bypass LLM for unambiguous desistência / explicit human requests.
    if await _check_frustration_guardrail(resolved_text, lead["id"], phone, conversation["id"]):
        _update_last_msg(conversation["id"])
        return

    # Áudio insistente sem transcrição: escala p/ humano em vez de pedir texto em loop.
    # (auditoria 2026-06-22: Cris Bonanno mandou 4 áudios, recebeu só "manda em texto" e
    # quase abandonou.) Só dispara a partir do 2º áudio falho na janela — o 1º ainda pede texto.
    if _AUDIO_FAIL_MARKER in resolved_text:
        failed_audios = _count_recent_failed_audio(conversation["id"])
        if failed_audios >= 2:
            logger.warning(
                "[AUDIO ESCALATION] %d áudios sem transcrição p/ conv %s (phone=%s) — encaminhando humano",
                failed_audios, conversation["id"], phone,
            )
            try:
                from app.agent.tools import execute_tool
                await execute_tool(
                    "encaminhar_humano",
                    {
                        "vendedor": "Joao Bras",
                        "motivo": (
                            "lead enviando áudios que o sistema não conseguiu transcrever — "
                            "escalonado p/ atendimento humano"
                        ),
                    },
                    lead_id=lead["id"], phone=phone, conversation_id=conversation["id"],
                )
            except Exception as exc:
                logger.error(
                    "[AUDIO ESCALATION] execute_tool(encaminhar_humano) falhou p/ conv %s: %s",
                    conversation["id"], exc, exc_info=True,
                )
            _update_last_msg(conversation["id"])
            return

    # CA#1 (movido pós-gates): tique azul SÓ quando a Valéria REALMENTE vai responder — após
    # todos os gates de handoff/canal-humano/kill-switch/allowlist/escalação. Em atendimento
    # humano (mode=human ou ai_enabled=false), NÃO marcamos lido aqui: o recibo passa a ser
    # disparado quando o vendedor humano responde pela plataforma (endpoint /read-receipt).
    # Regra "nunca lido sem resposta". Marcar a última msg é cumulativo na Meta (cobre o buffer).
    if wamid:
        try:
            await provider.mark_read(wamid)
        except Exception as e:
            logger.warning(f"[READ] falha ao marcar mensagem lida ({wamid}) p/ {phone}: {e}")

    # Run AI agent — up to 3 attempts with 5s backoff between failures
    _AGENT_MAX_ATTEMPTS = 3
    _AGENT_RETRY_DELAY = 5

    conversation["leads"] = lead
    lead_context = lead.get("metadata") or {}
    # Memória de longo prazo (Dossiê do Lead): o rolling_summary é COLUNA do lead (não
    # metadata), então precisa ser injetado explicitamente no lead_context. base.py o
    # renderiza no bloco <lead_memory>. Ver app/agent/memory_manager.py.
    if lead.get("rolling_summary"):
        lead_context = {**lead_context, "rolling_summary": lead["rolling_summary"]}
    # Sinal "já é cliente / em tratativa": evita rodar o funil de lead novo com quem já
    # compra/está em atendimento (auditoria 2026-06-22: Grazieli). Surface via base prompt.
    try:
        from app.leads.service import lead_has_active_relationship
        if lead_has_active_relationship(lead["id"]):
            lead_context = {**lead_context, "lead_is_customer": True}
    except Exception as exc:
        logger.debug("[CUSTOMER SIGNAL] falha ao checar relacionamento p/ %s: %s", lead["id"], exc)

    # Personalização: dados que existem mas não chegavam ao prompt. lead_region é derivada
    # do DDD do telefone (proxy geográfico — único disponível em escala); company quando houver.
    personalization: dict = {}
    try:
        region = ddd_to_region(lead.get("phone"))
        if region:
            personalization["lead_region"] = region
    except Exception as exc:
        logger.debug("[PERSONALIZATION] falha ao derivar região do DDD p/ %s: %s", lead["id"], exc)
    if lead.get("company"):
        personalization["company"] = lead["company"]
    if personalization:
        lead_context = {**lead_context, **personalization}

    # Eixo 3B: se um retorno agendado venceu fora da janela e foi reaberto por template, esta
    # resposta do lead é o gatilho de retomada. Injeta o motivo/contexto salvos (dentro do TTL
    # de 7 dias; após isso, descarta — anti-contexto-zumbi). Fail-open: nunca derruba o turno.
    try:
        from app.follow_up.service import consume_reopen_context
        _reopen_ctx = consume_reopen_context(conversation["id"], datetime.now(timezone.utc))
        if _reopen_ctx:
            lead_context = {**lead_context, "scheduled_return_context": _reopen_ctx}
    except Exception as exc:
        logger.debug("[REOPEN] falha ao consumir contexto de retomada p/ conv %s: %s", conversation["id"], exc)

    # SERIALIZAÇÃO POR LEAD (mutex Redis) + EARLY TYPING — auditoria race condition do
    # lead 5544991611703 (2026-06-24). A latência de 30-47s do LLM cria um vácuo; o lead
    # double-texta achando que travou; o 2º flush rodava CONCORRENTE e lia o histórico
    # antes do 1º persistir as bolhas → saída duplicada/atropelada. O lock serializa o
    # turno por lead (a RUN 2 espera a RUN 1 liberar); o early typing mostra "digitando…"
    # imediatamente e pulsa enquanto a IA pensa, fechando o vácuo que dispara o double-text.
    is_rehearsal = os.environ.get("REHEARSAL_MODE", "").lower() == "true"
    _typing_task = _start_typing_pulse(provider, wamid, is_rehearsal)
    try:
        async with lead_run_lock(lead["id"]):
            # RE-COALESCING (stale worker abort): enquanto este worker esperava na fila do
            # lock, o cliente pode ter mandado OUTRA mensagem — já salva por um worker que
            # está logo atrás na fila. Esse worker posterior lerá o histórico COMPLETO
            # (inclusive a mensagem deste turno) e formulará UMA resposta holística. Então
            # abortamos este turno stale em SILÊNCIO, sem gerar nem enviar nada — evita os
            # blocos empilhados/contraditórios da auditoria 5533999429785.
            if _has_newer_inbound(conversation["id"], turn_watermark) or \
               await _has_pending_buffered_inbound(phone, channel["id"]):
                logger.info(
                    "[RECOALESCE] inbound mais novo ao adquirir lock (conv=%s, phone=%s) — "
                    "abortando turno stale; worker posterior responde o contexto completo.",
                    conversation["id"], phone,
                )
                pop_interest_marked(conversation["id"])  # não vaza flag p/ o próximo turno
                pop_quote_executed(conversation["id"])  # idem (Frente B3)
                _update_last_msg(conversation["id"])
                return

            response = None
            _agent_t0 = time.monotonic()  # latência da LLM → desconta do delay do 1º balão (CA#4)
            for attempt in range(1, _AGENT_MAX_ATTEMPTS + 1):
                try:
                    response = await run_agent(
                        conversation, resolved_text,
                        lead_context=lead_context,
                        agent_profile_id=agent_profile_id,
                    )
                    await _reset_llm_failures()
                    break
                except LLMUnavailableError as e:
                    # Wartime 10/07: o tipo da exceção decide o reason do parking —
                    # budget/quota (exaustão longa) estaciona até a virada do dia;
                    # o resto mantém a janela transitória de 30min.
                    _reason = _llm_down_reason(e)
                    logger.error(
                        "[LLM DOWN] LLM indisponível para %s (conv=%s, reason=%s): %s",
                        phone, conversation["id"], _reason, e, exc_info=True,
                    )
                    pop_interest_marked(conversation["id"])
                    pop_quote_executed(conversation["id"])  # idem (Frente B3)
                    await _handle_llm_down(
                        lead, phone, conversation, inbound_text=resolved_text, reason=_reason,
                    )
                    _update_last_msg(conversation["id"])
                    return
                except Exception as e:
                    if attempt < _AGENT_MAX_ATTEMPTS:
                        logger.warning(
                            f"[AGENT RETRY] Tentativa {attempt}/{_AGENT_MAX_ATTEMPTS} falhou para {phone} "
                            f"(conv={conversation['id']}): {e} — nova tentativa em {_AGENT_RETRY_DELAY}s"
                        )
                        await asyncio.sleep(_AGENT_RETRY_DELAY)
                    else:
                        logger.error(
                            f"[AGENT FAILED] Todas as {_AGENT_MAX_ATTEMPTS} tentativas falharam para {phone} "
                            f"(conv={conversation['id']}): {e} — encaminhando ao humano",
                            exc_info=True,
                        )
                        # Fecha o fantasma silencioso: 400/401 do Gemini (relançado cru por
                        # _create_with_retry) e qualquer exceção genérica agora encaminham
                        # ao humano pela MESMA rede do LLMUnavailableError, em vez de só
                        # alertar sem handoff. Ver _handle_agent_exhausted.
                        await _handle_agent_exhausted(lead, phone, conversation, inbound_text=resolved_text)
                        return

            # LLM terminou de pensar/resolver tools → encerra o pulso de "digitando…": daqui
            # o pacing das bolhas (_sleep_with_typing_renewal) assume a renovação do indicador.
            _stop_typing_pulse(_typing_task)

            # Pop the interest flag once right after the agent attempt — before any early returns
            # so stale state never leaks into the next turn (handoff, empty-response, or normal path).
            interest = pop_interest_marked(conversation["id"])
            # Frente B3: mesmo ponto/mesma razão — a flag de "cotou preço" (calcular_orcamento)
            # também não pode vazar para o próximo turno.
            quote_flag = pop_quote_executed(conversation["id"])

            if response is None:
                # Intentional: encaminhar_humano was called — handoff message already sent by the tool.
                logger.info(
                    "[AGENT HANDOFF] encaminhar_humano executado para %s (conv=%s, stage=%s) — "
                    "mensagem de handoff enviada pela tool.",
                    phone, conversation["id"], conversation.get("stage"),
                )
                _update_last_msg(conversation["id"])
                return

            if not response.strip():
                # Unexpected empty response — the AI returned no text and no handoff tool was called.
                logger.warning(
                    "[AGENT EMPTY RESPONSE] resposta de texto vazia inesperada para %s "
                    "(conv=%s, stage=%s) — nenhuma mensagem enviada ao lead.",
                    phone, conversation["id"], conversation.get("stage"),
                )
                _update_last_msg(conversation["id"])
                return

            # Send bubbles — persist only after all bubbles are delivered.
            # Destino de envio = wa_id real do lead quando houver (entregável); senão phone.
            # Evita 131026 em números BR registrados sem o 9º dígito (ver resolve_send_target).
            send_to = resolve_send_target(lead, phone)
            bubbles = split_into_bubbles(response)
            llm_latency = time.monotonic() - _agent_t0
            # Jitter de reação humana (auditoria 08/07: latência constante de ~20s a
            # qualquer hora denuncia o robô). Só no 1º balão; rehearsal e env off zeram.
            _jitter = 0.0
            if not is_rehearsal and _human_jitter_enabled():
                _jitter = _human_extra_first_delay(datetime.now(_BRT).hour)
            delays = _bubble_delays(
                bubbles, is_rehearsal, llm_latency=llm_latency, extra_first_delay=_jitter,
            )
            send_ok = True
            # B2: handoff/opt-out concorrente desligou a IA durante o envio → abortamos as
            # bolhas restantes (e a mídia/follow-up abaixo). O handoff é a última ação.
            handoff_aborted = False
            # RE-COALESCING em voo: cliente mandou inbound novo no meio do envio. Cortamos a
            # cauda (bolhas restantes + mídia diferida) e liberamos o lock cedo — o worker
            # posterior responde o contexto completo. Otimiza a cauda do lock só quando ela
            # empilharia (auditoria 5533999429785). Sem isso, mover a mídia p/ fora do lock
            # quebraria a ordem (fotos do turno antigo interleavando com o texto do novo).
            superseded = False
            sent_wamids: list[str | None] = []
            # Fechamento do gap de status (CA#4): os delays já foram TODOS pré-calculados acima.
            # _sleep_with_typing_renewal pulsa o "digitando…" no início e a cada ~10s durante a
            # espera, mantendo o status na tela do lead mesmo em delays longos (a Meta expira o
            # indicador em ~25s). O primeiro pulso é imediato, então — como não há await entre o
            # send_text de um balão e a entrada no helper do próximo — o "digitando…" reaparece
            # logo após cada balão, sem lacuna além da latência de rede inerente.
            for delay, bubble in zip(delays, bubbles):
                if delay > 0:
                    await _sleep_with_typing_renewal(delay, provider, wamid)
                # Trava anti-race (B2): se um handoff/opt-out concorrente desligou a IA
                # enquanto pacejávamos, não despeja mais bolha de venda em cima do lead
                # já transbordado — para imediatamente e preserva só o que já saiu.
                if not _ai_still_enabled(lead["id"]):
                    handoff_aborted = True
                    logger.warning(
                        "[HANDOFF GUARD] ai_enabled=false durante o envio — abortando bolhas "
                        "restantes (%d já enviadas) p/ conv %s",
                        len(sent_wamids), conversation["id"],
                    )
                    break
                # Trava de re-coalescing in-flight: o cliente falou no meio do envio. Paramos
                # de despejar o resto deste turno (já há um worker na fila p/ o inbound novo);
                # ele responderá imagem+texto numa única resposta, sem atropelar este bloco.
                if _has_newer_inbound(conversation["id"], turn_watermark) or \
                   await _has_pending_buffered_inbound(phone, channel["id"]):
                    superseded = True
                    logger.info(
                        "[RECOALESCE] inbound mais novo durante o envio — abortando %d bolha(s) "
                        "restante(s) p/ conv %s; worker posterior responde holisticamente.",
                        len(bubbles) - len(sent_wamids), conversation["id"],
                    )
                    break
                try:
                    send_result = await provider.send_text(send_to, bubble)
                    sent_wamids.append(extract_wamid(send_result))
                except Exception as e:
                    logger.error(f"Failed to send bubble to {send_to}: {e}", exc_info=True)
                    send_ok = False
                    break

            # Handoff concorrente OU re-coalescing in-flight: drena o catálogo de fotos
            # enfileirado sem enviar (handoff = transbordo; superseded = o worker posterior
            # reavalia a mídia no contexto completo). Popar evita que vaze ao próximo turno.
            if handoff_aborted or superseded:
                pop_deferred_media(conversation["id"])

            if send_ok:
                for bubble, bubble_wamid in zip(bubbles, sent_wamids):
                    try:
                        await _save_with_retry(
                            f"save assistant msg {phone}",
                            save_message,
                            conversation["id"], lead["id"], "assistant",
                            bubble, conversation.get("stage"),
                            sent_by="agent",
                            wamid=bubble_wamid,
                            agent_persona=agent_persona,
                        )
                    except Exception as e:
                        logger.error(f"Failed to save assistant message for {phone}: {e}", exc_info=True)

                # Agenda follow-up em três gatilhos:
                #  (1) interesse comercial claro (marcar_interesse) — qualquer fluxo, tem precedência;
                #  (2) OUTBOUND "engajou e esfriou": o lead respondeu à abordagem ativa e pode sumir
                #      em seguida. Agendamos proativamente para resgatar o vácuo (ghosting), mesmo sem
                #      interesse declarado.
                #  (3) INBOUND "cotou preço" (Frente B3 — casos Samuel/Angelo/Welita 01-02/07): o
                #      turno executou calcular_orcamento e/ou a resposta final contém "R$", mas o
                #      lead pode sumir sem o LLM chamar marcar_interesse — o gatilho (1) dependia
                #      100% disso e não disparou nenhuma vez na janela desses casos. Preço cotado já
                #      é sinal comercial forte o bastante para justificar o resgate proativo.
                # schedule_followup é idempotente (cancela+recria) e já tem cap de T1 same-day
                # (_already_touched_today); a cadência é cancelada em handoff/opt-out/descarte via
                # cancel_followups_by_phone — nada disso muda com os gatilhos (2)/(3).
                # Guard crítico dos gatilhos (2) e (3): opt-out e soft-rejection desativam a IA no
                # mesmo turno — nesses casos NÃO se agenda follow-up (re-checa ai_enabled fresco do
                # banco). Handoff retorna response=None e já saiu antes deste bloco.
                is_outbound = agent_persona == "valeria_outbound"
                # Sinal "este turno cotou preço": tool executada (determinístico) OU "R$" no texto
                # final (cobre o LLM parafraseando o valor sem re-chamar a tool). Por este ponto
                # `response` já passou pelos early-returns de None/vazio acima, mas usamos
                # `response or ""` por segurança contra futuras reordenações do bloco.
                price_signal = quote_flag or ("R$" in (response or ""))
                # Não agenda follow-up se a IA foi desligada por handoff/opt-out concorrente
                # durante o envio (B2) — o lead já está com o vendedor humano.
                if conversation.get("followup_enabled", True) and channel and not handoff_aborted and not superseded:
                    should_schedule = bool(interest)
                    warm = bool(interest)
                    reason = "interesse comercial" if interest else ""
                    if not should_schedule and is_outbound:
                        fresh = get_lead(lead["id"]) or {}
                        if fresh.get("ai_enabled", True):
                            should_schedule = True
                            reason = "outbound engajou-e-esfriou"
                        else:
                            logger.info(
                                "[FOLLOWUP] outbound com IA desativada (opt-out/soft) — não agenda p/ %s",
                                phone,
                            )
                    if not should_schedule and agent_persona == "valeria_inbound" and price_signal:
                        fresh = get_lead(lead["id"]) or {}
                        if fresh.get("ai_enabled", True):
                            should_schedule = True
                            reason = "inbound cotou preço"
                            warm = True
                        else:
                            logger.info(
                                "[FOLLOWUP] inbound cotou preço mas IA desativada (opt-out/soft) — "
                                "não agenda p/ %s",
                                phone,
                            )
                    if should_schedule:
                        try:
                            _schedule_followup(
                                conversation_id=conversation["id"],
                                lead_id=lead["id"],
                                channel_id=channel["id"],
                                warm=warm,
                                # Onda 2: outbound frio ganha o nudge "retomar_pos_sim"
                                # (+18h, janela de 24h) no lugar do T1 suprimido.
                                outbound=is_outbound,
                            )
                            logger.info("[FOLLOWUP] agendado (%s, warm=%s) para %s", reason, warm, phone)
                        except Exception as e:
                            logger.warning(f"[FOLLOWUP] Falha ao agendar follow-up para {phone}: {e}")
                    else:
                        logger.info(
                            "[FOLLOWUP] sem gatilho de follow-up — não agendado para %s",
                            phone,
                        )

                # Dispatch deferred media (enviar_fotos / enviar_foto_produto) after text so
                # WhatsApp shows the explanatory text BEFORE the photos — preserves message order.
                # B2: se o handoff abortou o turno, a fila já foi drenada acima — não despeja
                # catálogo de fotos sobre o lead transbordado.
                if not (handoff_aborted or superseded):
                    await _dispatch_deferred_media(provider, send_to, conversation, lead)

            _update_last_msg(conversation["id"])
    finally:
        # Rede de segurança: garante que o pulso de digitação nunca vaza (idempotente).
        _stop_typing_pulse(_typing_task)


async def _dispatch_deferred_media(provider, send_to: str, conversation: dict, lead: dict) -> None:
    """Envia a mídia diferida e SÓ ENTÃO persiste o marcador de entrega.

    Verdade-no-marcador (auditoria Wander 5567999295671, 08/07): o marcador
    "[enviar_fotos] ... enviadas (4/4)" nascia no ENFILEIRAMENTO (tools.py). Quando o
    turno era superseded pelo re-coalescing, o drain descartava a fila SEM enviar (zero
    requests de mídia no meta_webhook_logs), mas o marcador ficava no histórico — o
    dedup da tool recusava reenvio para sempre e o modelo negava a realidade do lead
    ("as fotos já foram enviadas aqui no chat"), até o handoff com "Não chegou nada".
    Agora o marcador nasce AQUI, após o envio real, com contagem honesta (k/n); falha
    total não deixa marcador e o próximo turno pode reenviar.
    """
    deferred = pop_deferred_media(conversation["id"])
    if not deferred:
        return
    groups: list[dict] = []
    by_marker: dict[str, dict] = {}
    for item in deferred:
        marker = str(item.get("marker", ""))
        g = by_marker.get(marker)
        if g is None:
            g = {"marker": marker, "sent": 0, "total": 0, "catalog": False}
            by_marker[marker] = g
            groups.append(g)
        g["total"] += 1
        try:
            send_result = await provider.send_image_base64(
                send_to, item["b64"], item["mimetype"], caption=item.get("caption", "")
            )
            g["sent"] += 1
            g["catalog"] = g["catalog"] or bool(item.get("catalog"))
        except Exception as _e:
            logger.error(
                "Failed to send deferred media to %s: %s", send_to, _e, exc_info=True
            )
            continue
        # Persistência por imagem (auditoria 11/07): sem esta linha em `messages`,
        # um reply do lead à foto era irresolvível (frontend "Mensagem original não
        # disponível"; prompt com marcador genérico) e o CRM nem mostrava a foto.
        # O wamid é o que torna a citação resolvível; a cópia no Storage dá a URL
        # permanente da bolha. Fail-soft: a mídia JÁ foi entregue — falha aqui
        # nunca escala nem impede o marcador k/n.
        try:
            storage_url = _upload_image_to_storage(
                base64.b64decode(item["b64"]), item.get("mimetype") or "image/jpeg",
            )
            save_message(
                conversation.get("id"), lead.get("id"), "assistant",
                item.get("caption", "") or "",
                conversation.get("stage"),
                sent_by="agent",
                message_type="image",
                media_url=storage_url,
                media_mime=item.get("mimetype"),
                wamid=extract_wamid(send_result),
            )
        except Exception as _persist_exc:
            logger.error(
                "Falha ao persistir foto diferida (envio OK) conv=%s: %s",
                conversation.get("id"), _persist_exc, exc_info=True,
            )
        await asyncio.sleep(1)
    try:
        record_deferred_media_delivery(lead["id"], conversation["id"], groups)
    except Exception as _e:
        logger.error(
            "Falha ao registrar entrega de mídia diferida p/ conv %s: %s",
            conversation["id"], _e, exc_info=True,
        )


def _ai_still_enabled(lead_id: str) -> bool:
    """Re-lê ai_enabled fresco do banco — trava anti-race ENTRE gerar e ENVIAR as bolhas.

    B2 (auditoria lead 5544991611703, 2026-06-24): um turno concorrente (ou um guardrail
    no mesmo lead) chamou encaminhar_humano/registrar_optout e desligou a IA enquanto as
    bolhas deste turno ainda eram pacejadas — e três bolhas de PREÇO saíram coladas no
    handoff do João. Antes de cada bolha revalidamos: se a IA já foi desligada, paramos de
    despejar venda sobre um lead que já foi transbordado. O handoff é a ação definitiva.

    Fail-open: erro de leitura → True (na dúvida, não engole a mensagem do lead legítimo).
    """
    try:
        fresh = get_lead(lead_id) or {}
        return bool(fresh.get("ai_enabled", True))
    except Exception as exc:
        logger.warning(
            "[HANDOFF GUARD] falha ao reler ai_enabled p/ %s: %s — assume habilitado",
            lead_id, exc,
        )
        return True


def _has_newer_inbound(conversation_id: str, after_created_at: str | None) -> bool:
    """True se já existe mensagem do cliente (role='user') MAIS NOVA que a que engatilhou
    este turno (created_at > watermark).

    Régua do re-coalescing (auditoria 5533999429785, 2026-06-25), usada em dois pontos:
      (a) ao adquirir o lead_run_lock → aborta o turno stale (worker posterior responde tudo);
      (b) entre as bolhas do envio → corta a cauda quando o cliente fala no meio.
    Em ambos, a meta é uma ÚNICA resposta holística em vez de blocos empilhados.

    Fail-open: sem watermark (ex.: save não devolveu created_at) ou erro de leitura → False.
    NUNCA abortamos às cegas — engolir a única resposta de um lead legítimo é pior que o
    raro empilhamento que esta trava existe para evitar.
    """
    if not after_created_at:
        return False
    try:
        sb = get_supabase()
        result = (
            sb.table("messages")
            .select("id")
            .eq("conversation_id", conversation_id)
            .eq("role", "user")
            .gt("created_at", after_created_at)
            .limit(1)
            .execute()
        )
        return bool(result.data)
    except Exception as exc:
        logger.warning(
            "[RECOALESCE] falha ao checar inbound mais novo p/ conv %s: %s — fail-open (não aborta)",
            conversation_id, exc,
        )
        return False


import redis.asyncio as _aioredis_buf

_buffer_redis_client: "_aioredis_buf.Redis | None" = None
# Cooldown pós-falha (mesmo padrão do lead_lock): evita pagar o timeout de conexão a cada chamada
# quando o Redis está fora — degradação graciosa, mantém a suíte rápida e o atendimento responsivo.
_buffer_unavailable_until: float = 0.0
_BUFFER_UNAVAILABLE_COOLDOWN = 30.0


def _get_buffer_redis() -> "_aioredis_buf.Redis":
    """Conexão Redis para espiar o buffer do lead (mesma chave do buffer.manager)."""
    global _buffer_redis_client
    if _buffer_redis_client is None:
        _buffer_redis_client = _aioredis_buf.from_url(
            settings.redis_url, decode_responses=True,
            socket_connect_timeout=2, socket_timeout=2,
        )
    return _buffer_redis_client


async def _has_pending_buffered_inbound(phone: str, channel_id: str) -> bool:
    """True se há mensagem do lead AINDA no buffer Redis (recebida, não flushada → invisível ao DB).

    Fecha a cegueira do `_has_newer_inbound` (só-DB): a irmã fica ~buffer_base_timeout no buffer antes
    de ir pro DB; sem espiar o buffer, o 1º worker enviava e a irmã virava um 2º turno (bombing,
    auditoria 5531999844461). Fail-open: erro/sem conexão → False (nunca engole a única resposta).
    """
    global _buffer_unavailable_until, _buffer_redis_client
    if time.monotonic() < _buffer_unavailable_until:
        return False  # Redis em cooldown → fail-open imediato, sem pagar o timeout
    try:
        buf_key = f"buffer:{phone}:{channel_id}"
        return bool(await _get_buffer_redis().llen(buf_key))
    except Exception as exc:
        _buffer_unavailable_until = time.monotonic() + _BUFFER_UNAVAILABLE_COOLDOWN
        _buffer_redis_client = None  # força reconexão limpa na próxima tentativa pós-cooldown
        logger.warning(
            "[RECOALESCE] falha ao espiar buffer p/ %s:%s: %s — fail-open (não aborta)",
            phone, channel_id, exc,
        )
        return False


def _update_last_msg(conversation_id: str) -> None:
    try:
        update_conversation(
            conversation_id,
            last_msg_at=datetime.now(timezone.utc).isoformat(),
        )
    except Exception as e:
        logger.warning(f"Failed to update last_msg_at for {conversation_id}: {e}")


def _sync_conversation_persona(conversation: dict, agent_persona: str) -> None:
    """Persiste a persona EFETIVA resolvida nesta resposta na conversa (display no frontend).

    Elimina a "mentira visual": o frontend lia o pin estático agent_profile_id (escolha do
    broadcast) e mostrava outbound mesmo quando o backend rodava inbound. Agora a conversa
    carrega a persona realmente executada. Escreve só quando muda. Fail-soft: erro de escrita
    (ex.: coluna ainda ausente no schema durante o deploy) nunca interrompe o processamento.
    """
    try:
        if conversation.get("agent_persona") == agent_persona:
            return
        update_conversation(conversation["id"], agent_persona=agent_persona)
        conversation["agent_persona"] = agent_persona
    except Exception as exc:
        logger.warning(
            "[PERSONA] falha ao sincronizar agent_persona conv=%s: %s",
            conversation.get("id"), exc,
        )


def _upload_image_to_storage(image_bytes: bytes, mimetype: str) -> str | None:
    """Cópia permanente de uma imagem outbound no Storage (bucket whatsapp-media).

    Mesmo bucket/prefixo do send-media do CRM — a bolha do frontend renderiza
    qualquer media_url http diretamente. Fail-soft: None em erro (a linha da
    mensagem ainda nasce; só degrada para o ícone de imagem).
    """
    try:
        import uuid
        from app.db.supabase import get_supabase
        sb = get_supabase()
        ext = "png" if "png" in (mimetype or "") else "jpg"
        path = f"outbound/agent_{uuid.uuid4().hex}.{ext}"
        sb.storage.from_("whatsapp-media").upload(
            path, image_bytes,
            file_options={"content-type": mimetype or "image/jpeg", "x-upsert": "true"},
        )
        return sb.storage.from_("whatsapp-media").get_public_url(path)
    except Exception as e:
        logger.warning(f"Failed to upload outbound image to storage: {e}")
        return None


def _upload_audio_to_storage(audio_bytes: bytes, content_type: str, media_ref: str, ext: str) -> str | None:
    """Upload audio to Supabase Storage and return permanent public URL."""
    try:
        from app.db.supabase import get_supabase
        sb = get_supabase()
        path = f"{media_ref}.{ext}"
        sb.storage.from_("audio").upload(
            path, audio_bytes,
            file_options={"content-type": content_type, "x-upsert": "true"},
        )
        return sb.storage.from_("audio").get_public_url(path)
    except Exception as e:
        logger.warning(f"Failed to upload audio to storage: {e}")
        return None


# Cartão da1f51a7 (27/10/2026): foto/vídeo/documento/figurinha do cliente ficavam só como
# media_id da Meta, que some em ~5-7 dias (medido: 23-24/10 abriam, ≤19/10 davam 400).
# Cópia em whatsapp-media/inbound/ — mesmo bucket público que a bolha já carrega.
_INBOUND_MAX_MEDIA = 16 * 1024 * 1024       # teto da Meta p/ imagem/vídeo/figurinha
_INBOUND_MAX_DOCUMENT = 100 * 1024 * 1024   # teto da Meta p/ documento
_INBOUND_EXT = {
    "image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "image/gif": "gif",
    "video/mp4": "mp4", "video/3gpp": "3gp", "application/pdf": "pdf",
}
_INBOUND_EXT_PADRAO = {"image": "jpg", "video": "mp4", "sticker": "webp", "document": "bin"}


def _inbound_ext(content_type: str | None, kind: str) -> str:
    base = (content_type or "").split(";")[0].strip().lower()
    if base in _INBOUND_EXT:
        return _INBOUND_EXT[base]
    import mimetypes
    guessed = mimetypes.guess_extension(base) if base else None
    return guessed.lstrip(".") if guessed else _INBOUND_EXT_PADRAO.get(kind, "bin")


async def _copy_inbound_media(provider, media_ref: str, kind: str) -> str | None:
    """Baixa a mídia do cliente na Meta e sobe para whatsapp-media/inbound/. Fail-soft:
    None em qualquer erro ou acima do teto — o chamador mantém o media_id (como antes)."""
    if not media_ref or media_ref.startswith("http") or provider is None \
            or not hasattr(provider, "download_media"):
        return None
    try:
        data, content_type = await _download_media_with_retry(provider, media_ref)
    except Exception as e:  # noqa: BLE001
        logger.warning("[MEDIA-INBOUND] download falhou p/ %s (%s): %s", media_ref, kind, e)
        return None
    teto = _INBOUND_MAX_DOCUMENT if kind == "document" else _INBOUND_MAX_MEDIA
    if not isinstance(data, (bytes, bytearray)) or not data or len(data) > teto:
        logger.warning("[MEDIA-INBOUND] %s (%s) fora do teto/sem bytes — mantém media_id", media_ref, kind)
        return None
    path = f"inbound/{media_ref}.{_inbound_ext(content_type, kind)}"

    def _upload() -> str:
        from app.db.supabase import get_supabase
        sb = get_supabase()
        sb.storage.from_("whatsapp-media").upload(
            path, bytes(data),
            file_options={"content-type": content_type or "application/octet-stream", "x-upsert": "true"},
        )
        return sb.storage.from_("whatsapp-media").get_public_url(path)

    try:
        # Em thread: o upload do supabase-py é síncrono e um documento pode ter até 100 MB.
        return await asyncio.to_thread(_upload)
    except Exception as e:  # noqa: BLE001
        logger.warning("[MEDIA-INBOUND] upload falhou p/ %s (%s): %s", media_ref, kind, e)
        return None


async def _resolve_media(
    text: str, provider, lead_id: str | None = None, stage: str = "",
    transcribe: bool = True,
) -> tuple[str, str | None, str | None, str | None, dict | None]:
    """Replace media placeholders with type/url metadata.

    Returns (resolved_text, media_url, message_type, document_name, metadata).
    Audio: downloaded, uploaded to Supabase Storage e — se `transcribe` — transcrito.
    `transcribe=False` (canal humano) pula SÓ a chamada ao Gemini: o download e o
    upload continuam, então `media_url` segue preenchido e o player do CRM não quebra.
    Image/video/document/sticker: copiados para whatsapp-media/inbound/ (fail-soft: fica o media_id).
    Location/contact/reaction/button: metadata dict extracted from base64 JSON.
    `lead_id`/`stage`: atribuição da contabilidade da transcrição (token_usage).
    """
    audio_id_pattern = r"\[audio: media_id=(\S+)\]"
    audio_url_pattern = r"\[audio: media_url=(\S+)\]"
    image_id_pattern = r"\[image: media_id=(\S+)\]"
    image_url_pattern = r"\[image: media_url=(\S+)\]"
    video_id_pattern = r"\[video: media_id=(\S+)\]"
    video_url_pattern = r"\[video: media_url=(\S+)\]"
    doc_url_pattern = r"\[document: media_url=(\S+?)(?:\s+filename_b64=([A-Za-z0-9+/=]+))?\]"
    sticker_url_pattern = r"\[sticker: media_url=(\S+)\]"
    meta_b64_pattern = r"\[(\w+): meta_b64=([A-Za-z0-9+/=]+)\]"

    storage_url: str | None = None
    message_type: str | None = None
    document_name: str | None = None
    metadata: dict | None = None

    for pattern in [audio_id_pattern, audio_url_pattern]:
        for match in re.finditer(pattern, text):
            media_ref = match.group(1)
            message_type = "audio"
            storage_url = media_ref

            # ETAPA 1 — DOWNLOAD (com retry em erro transiente). Instrumentado p/
            # distinguir falha de download de falha de transcrição (auditoria 2026-06-22).
            try:
                audio_bytes, content_type = await _download_media_with_retry(provider, media_ref)
            except Exception as e:
                logger.error(
                    "[AUDIO] DOWNLOAD falhou definitivamente para %s: %s: %s",
                    media_ref, type(e).__name__, e,
                )
                text = text.replace(match.group(0), _AUDIO_FAIL_MARKER)
                continue

            ext = "ogg" if "ogg" in (content_type or "") else "mp4"
            uploaded_url = _upload_audio_to_storage(audio_bytes, content_type, media_ref, ext)
            if uploaded_url:
                storage_url = uploaded_url

            # Canal humano (número do João): o texto não tem consumidor — o prompt da
            # Valéria não roda aqui e o chat do CRM só exibe o player. Pagar
            # generateContent por ele é desperdício integral. O áudio já subiu pro
            # Storage acima, então o player continua funcionando normalmente.
            if not transcribe:
                logger.info(
                    "[AUDIO] transcrição pulada (canal humano) para %s", media_ref,
                )
                text = text.replace(match.group(0), _AUDIO_NO_TRANSCRIPTION_MARKER)
                continue

            # ETAPA 2 — TRANSCRIÇÃO (Gemini generateContent). Log granular do erro real.
            try:
                transcript_text = await _transcribe_audio(audio_bytes, content_type, lead_id=lead_id, stage=stage)
                text = text.replace(match.group(0), f"[audio transcrito: {transcript_text}]")
            except httpx.HTTPStatusError as e:
                logger.error(
                    "[AUDIO] TRANSCRICAO HTTP %s para %s (model=%s, mime=%s): %s",
                    e.response.status_code, media_ref, settings.transcription_model,
                    _audio_mime_type(content_type), e.response.text[:300],
                )
                text = text.replace(match.group(0), _AUDIO_FAIL_MARKER)
            except Exception as e:
                logger.error(
                    "[AUDIO] TRANSCRICAO falhou para %s (model=%s, mime=%s, bytes=%d): %s: %s",
                    media_ref, settings.transcription_model, _audio_mime_type(content_type),
                    len(audio_bytes), type(e).__name__, e,
                )
                text = text.replace(match.group(0), _AUDIO_FAIL_MARKER)

    for pattern in [image_id_pattern, image_url_pattern]:
        for match in re.finditer(pattern, text):
            media_ref = match.group(1)
            if message_type is None:
                message_type = "image"
                storage_url = media_ref
                copied = await _copy_inbound_media(provider, media_ref, "image")
                if copied:
                    storage_url = copied
            text = text.replace(match.group(0), "")

    for pattern in [video_id_pattern, video_url_pattern]:
        for match in re.finditer(pattern, text):
            media_ref = match.group(1)
            if message_type is None:
                message_type = "video"
                storage_url = media_ref
                copied = await _copy_inbound_media(provider, media_ref, "video")
                if copied:
                    storage_url = copied
            text = text.replace(match.group(0), "")

    for match in re.finditer(doc_url_pattern, text):
        media_ref = match.group(1)
        fname_b64 = match.group(2)
        if message_type is None:
            message_type = "document"
            storage_url = media_ref
            copied = await _copy_inbound_media(provider, media_ref, "document")
            if copied:
                storage_url = copied
            if fname_b64:
                try:
                    document_name = base64.b64decode(fname_b64).decode()
                except Exception:
                    pass
        text = text.replace(match.group(0), "")

    for match in re.finditer(sticker_url_pattern, text):
        media_ref = match.group(1)
        if message_type is None:
            message_type = "sticker"
            storage_url = media_ref
            copied = await _copy_inbound_media(provider, media_ref, "sticker")
            if copied:
                storage_url = copied
        text = text.replace(match.group(0), "")

    for match in re.finditer(meta_b64_pattern, text):
        meta_type = match.group(1)
        replacement = ""
        if meta_type == "button" and metadata is None:
            # Decodifica mesmo que outro tipo já tenha reivindicado message_type: o lead
            # pode ter tocado no botão E mandado uma foto na mesma janela. O clique é a
            # intenção determinística do turno e não pode ser engolido pela mídia — quem
            # prova o clique é a presença de `payload` no metadata, não o message_type.
            try:
                metadata = json.loads(base64.b64decode(match.group(2)).decode())
                # message_type só é reivindicado quando está livre: a mídia da mesma janela
                # mantém o seu próprio tipo (e a sua storage_url), que o CRM usa p/ renderizar.
                if message_type is None:
                    message_type = "button"
                # O título vira o texto visível, para o vendedor ver no histórico em qual
                # botão o lead tocou. Sem título, "[botão]" — nunca mensagem em branco, que
                # no CRM vira "mensagem fantasma" (mesmo motivo da reação, logo abaixo).
                replacement = (metadata or {}).get("title") or "[botão]"
            except Exception as e:
                logger.warning(f"Failed to decode metadata for {meta_type}: {e}")
        elif meta_type in ("location", "contact", "reaction") and message_type is None:
            try:
                metadata = json.loads(base64.b64decode(match.group(2)).decode())
                message_type = meta_type
                if meta_type == "reaction":
                    # Reação NUNCA pode ser salva em branco — senão vira "mensagem fantasma"
                    # no CRM, sem o vendedor saber o que houve (auditoria 2026-06-22, lead
                    # 5531985712321). Mostra o emoji; o alvo é resolvido via target_wamid.
                    _emoji = (metadata or {}).get("emoji") or "👍"
                    replacement = f"[reagiu com {_emoji}]"
            except Exception as e:
                logger.warning(f"Failed to decode metadata for {meta_type}: {e}")
        elif meta_type in ("location", "contact", "reaction", "button"):
            # Segundo marcador de metadado na mesma janela: só um cabe no turno (há um único
            # slot de message_type/metadata). Antes ele sumia sem rastro — agora fica o log,
            # senão o suporte não tem como explicar a mensagem que o lead jura ter mandado.
            logger.info(
                "[BUFFER] 2º marcador %s na mesma janela descartado (turno já resolvido como %s)",
                meta_type, message_type,
            )
        text = text.replace(match.group(0), replacement)

    return text.strip(), storage_url, message_type, document_name, metadata
