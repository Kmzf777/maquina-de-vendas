import asyncio
import base64
import json
import logging
import time

import redis.asyncio as aioredis

FLUSH_QUEUE_KEY = "flush_queue"

from app.config import settings
from app.leads.service import normalize_phone
from app.webhook.parser import IncomingMessage

logger = logging.getLogger(__name__)

# Track active timers per phone number
_active_timers: dict[str, asyncio.Task] = {}


async def push_to_buffer(r: aioredis.Redis, msg: IncomingMessage):
    """Push a message to the buffer (or process immediately if buffer is off)."""
    from app.buffer.processor import process_buffered_messages

    # Identity = normalized phone, or the BSUID when the phone was omitted (username adopter).
    # normalize_phone passes a BSUID through unchanged, so the key stays unique per user.
    phone = normalize_phone(msg.from_number) or (msg.bsuid or "")
    channel_id = msg.channel_id or ""

    # Determine text content (will be resolved later for media)
    _MEDIA_TYPES = ("image", "video", "audio", "document", "sticker")
    # "button" entra aqui para o payload do clique sobreviver ao achatamento do
    # buffer — o bot de botões precisa distinguir clique de texto digitado.
    _META_TYPES = ("location", "contact", "reaction", "button")
    if msg.media_url and msg.type in _MEDIA_TYPES:
        if msg.type == "document" and msg.document_name:
            fname_b64 = base64.b64encode(msg.document_name.encode()).decode()
            placeholder = f"[{msg.type}: media_url={msg.media_url} filename_b64={fname_b64}]"
        else:
            placeholder = f"[{msg.type}: media_url={msg.media_url}]"
        text = f"{msg.text}\n{placeholder}" if msg.text else placeholder
    elif msg.metadata and msg.type in _META_TYPES:
        meta_b64 = base64.b64encode(json.dumps(msg.metadata).encode()).decode()
        text = f"[{msg.type}: meta_b64={meta_b64}]"
    elif msg.text:
        text = msg.text
    else:
        text = f"[{msg.type}: sem conteudo]"

    # Save push_name for later use
    if msg.push_name:
        await r.set(f"pushname:{phone}", msg.push_name, ex=86400)

    # Check if buffer is enabled
    buffer_enabled = await r.get("config:buffer_enabled")
    if buffer_enabled == "0":
        logger.info(f"Buffer OFF — processing immediately for {phone}")
        asyncio.create_task(
            process_buffered_messages(
                phone, text, channel_id,
                wamid=msg.message_id or None,
                quoted_wamid=msg.quoted_wamid,
            )
        )
        return

    # Buffer is keyed per phone+channel so messages from different channels
    # never share a timer or get flushed under the wrong channel's mode.
    buf_key = f"buffer:{phone}:{channel_id}"
    lock_key = f"buffer:{phone}:{channel_id}:lock"
    deadline_key = f"buffer:{phone}:{channel_id}:deadline"
    timer_key = f"{phone}:{channel_id}"

    # Store per-message metadata for retrieval at flush time (last-write wins)
    if msg.message_id:
        await r.set(f"pending_wamid:{phone}:{channel_id}", msg.message_id, ex=120)
    if msg.quoted_wamid:
        await r.set(f"pending_quoted:{phone}:{channel_id}", msg.quoted_wamid, ex=120)
    elif msg.message_id:
        # No quoted_wamid — clear any stale value from previous messages
        await r.delete(f"pending_quoted:{phone}:{channel_id}")

    # Push message to the list
    await r.rpush(buf_key, text)

    # Check if timer is already active
    has_lock = await r.exists(lock_key)

    # Clique de botão não espera os 15 s: a espera existe para juntar texto picado
    # ("espero ele parar de digitar"), e um toque já é a resposta inteira. Medido em
    # 24–27/11/2026: mediana de 16,6 s entre o clique e a tela seguinte, perto de 2
    # minutos de espera num atacado completo (F2, achado 7). O clique também encurta um
    # buffer já aberto: o que o lead digitou antes sai junto, no mesmo turno.
    if msg.type == "button":
        ttl_clique = max(1, int(getattr(settings, "buffer_click_timeout", 2) or 2))
        if has_lock:
            await r.expire(lock_key, ttl_clique)
            logger.info(f"Buffer shortened by click for {phone}: TTL now {ttl_clique}s")
            return
        flush_at = time.time() + settings.buffer_max_timeout
        await r.set(deadline_key, str(flush_at), ex=settings.buffer_max_timeout + 5)
        await r.set(lock_key, "1", ex=ttl_clique)
        logger.info(f"Buffer started by click for {phone}: {ttl_clique}s")
        if timer_key in _active_timers:
            _active_timers[timer_key].cancel()
        _active_timers[timer_key] = asyncio.create_task(
            _wait_and_flush(r, phone, channel_id)
        )
        return

    if has_lock:
        # CA#2: reset REAL — cada nova mensagem do lead volta o timer ao base (15s),
        # simulando "espero ele parar de digitar". Nunca ultrapassa o deadline absoluto
        # (buffer_max_timeout): se o lead metralhar mensagens, a IA força o flush ao
        # atingir o teto para não travar o bot.
        deadline_raw = await r.get(deadline_key)
        remaining = max(1, float(deadline_raw) - time.time()) if deadline_raw else settings.buffer_max_timeout
        new_ttl = min(settings.buffer_base_timeout, int(remaining))
        await r.expire(lock_key, new_ttl)
        logger.info(f"Buffer reset for {phone}: TTL now {new_ttl}s (deadline in {remaining:.1f}s)")
    else:
        # First message — record absolute deadline, set lock, start timer
        flush_at = time.time() + settings.buffer_max_timeout
        await r.set(deadline_key, str(flush_at), ex=settings.buffer_max_timeout + 5)
        await r.set(lock_key, "1", ex=settings.buffer_base_timeout)
        logger.info(f"Buffer started for {phone}: {settings.buffer_base_timeout}s (deadline in {settings.buffer_max_timeout}s)")

        # Start async timer
        if timer_key in _active_timers:
            _active_timers[timer_key].cancel()

        _active_timers[timer_key] = asyncio.create_task(
            _wait_and_flush(r, phone, channel_id)
        )


def _pop_own_timer(timer_key: str) -> None:
    """Remove `timer_key` de `_active_timers` SOMENTE se a entrada registrada for A
    PRÓPRIA task chamando esta função (guard de identidade, não só de chave).

    Por quê: enquanto este timer roda `process_buffered_messages` (chamada lenta —
    LLM/WhatsApp), uma mensagem nova pode chegar e `push_to_buffer` registra um timer
    SUCESSOR sob a MESMA `timer_key` (mesma phone+channel). Se o pop fosse
    incondicional, o antecessor evictaria a referência VIVA do sucessor ao terminar;
    uma 3ª mensagem chegando depois não encontra ninguém para cancelar em
    `_active_timers` e cria um timer C — B (sucessor) e C acabam livres para drenar a
    mesma lista Redis (classe do bug de resposta duplicada, auditoria 2026-06-24). Só
    a própria task pode se remover — o sucessor permanece registrado até ele mesmo
    terminar.
    """
    if _active_timers.get(timer_key) is asyncio.current_task():
        _active_timers.pop(timer_key, None)


async def _wait_and_flush(r: aioredis.Redis, phone: str, channel_id: str):
    """Wait for the buffer to expire, then flush.

    Timer supervisionado: o corpo inteiro roda sob try/except para que uma falha
    (ex.: Redis fora do ar durante o polling do lock) nunca mate a task em
    silêncio — sem isso, a mensagem fica presa no buffer indefinidamente e só
    seria recuperada por um recover_orphaned_buffers futuro (startup/watchdog).
    """
    from app.buffer.processor import process_buffered_messages

    lock_key = f"buffer:{phone}:{channel_id}:lock"
    buf_key = f"buffer:{phone}:{channel_id}"
    timer_key = f"{phone}:{channel_id}"

    try:
        while True:
            await asyncio.sleep(1)
            exists = await r.exists(lock_key)
            if not exists:
                break

        # Get all messages
        messages = await r.lrange(buf_key, 0, -1)
        await r.delete(buf_key)

        # Limpa a referência do timer ANTES do processamento (que pode ser lento —
        # chamada ao LLM/WhatsApp). Se uma mensagem nova chegar durante esse
        # processamento, push_to_buffer não deve encontrar esta task em
        # _active_timers e tentar cancelá-la no meio do envio (perderia a resposta
        # do turno atual). O `finally` abaixo garante a limpeza mesmo se o timer
        # morrer ANTES de chegar aqui. Guard de identidade (_pop_own_timer): se um
        # timer SUCESSOR já sobrescreveu esta entrada (nova mensagem registrou outro
        # timer sob a mesma key enquanto ESTE processamento ainda não tinha chegado
        # aqui), não podemos evictar a referência viva dele.
        _pop_own_timer(timer_key)

        pending_wamid = await r.get(f"pending_wamid:{phone}:{channel_id}")
        pending_quoted = await r.get(f"pending_quoted:{phone}:{channel_id}")
        await r.delete(f"pending_wamid:{phone}:{channel_id}")
        await r.delete(f"pending_quoted:{phone}:{channel_id}")

        if messages:
            combined = "\n".join(messages)
            logger.info(f"Buffer flushed for {phone}: {len(messages)} messages")
            await process_buffered_messages(
                phone, combined, channel_id,
                wamid=pending_wamid,
                quoted_wamid=pending_quoted,
            )
    except Exception as exc:
        logger.error(
            "[BUFFER TIMER DIED] phone=%s channel=%s: %s",
            phone, channel_id, exc, exc_info=True,
        )
    finally:
        # Rede de segurança: garante que a task morta nunca vaze em _active_timers,
        # mesmo se a exceção tiver acontecido antes do pop acima (ex.: no polling).
        # Guard de identidade (_pop_own_timer): idem ao pop do meio do corpo — nunca
        # evictar um timer SUCESSOR que já assumiu esta timer_key.
        _pop_own_timer(timer_key)
