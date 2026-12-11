"""Serviço `central` da VPS (python -m app.central.worker).

A cada volta (1 s): consome `central:eventos` (texto, áudio e o resto que o webhook desviou do número do dono),
responde pelo cérebro e, com a janela aberta, despeja as mensagens guardadas de todos os agentes e manda o pulso.
Liga com CENTRAL_ATIVO=true. No primeiro boot, traz a janela e as pendentes que eram do blog.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
from typing import Callable

from app.central import cerebro, config, janela, registro
from app.central.agente import FILA

logger = logging.getLogger(__name__)
VOLTA_S = 1
CHAVE_HISTORICO = "central:historico"
HISTORICO_MAX = 40
TEXTO_AUDIO = "🤖 Central: não consegui ouvir o áudio, manda por texto?"
TEXTO_SO_TEXTO = "🤖 Central: por enquanto eu entendo texto e áudio."
TEXTO_FORA = f"🤖 Central: {cerebro.TEXTO_FORA}"


def _texto(x):
    return x.decode() if isinstance(x, bytes) else x


class Central:
    def __init__(self, *, redis, mensageiro: janela.Mensageiro, provider, gerar, transcrever, medidor=None,
                 lista: Callable[[], list[registro.Agente]] = registro.agentes):
        self.redis, self.m, self.p, self.gerar, self.transcrever = redis, mensageiro, provider, gerar, transcrever
        self.medidor, self.lista = medidor, lista

    async def historico(self) -> list[dict]:
        return [json.loads(_texto(x)) for x in await self.redis.lrange(CHAVE_HISTORICO, 0, -1)]

    async def guardar(self, role: str, content: str) -> None:
        itens = await self.redis.lrange(CHAVE_HISTORICO, 0, -1) + [json.dumps({"role": role, "content": content})]
        await self.redis.delete(CHAVE_HISTORICO)
        await self.redis.rpush(CHAVE_HISTORICO, *itens[-HISTORICO_MAX:])

    async def _texto_do_evento(self, ev: dict) -> str | None:
        if ev.get("tipo") == "texto":
            return ev.get("texto")
        if ev.get("tipo") == "audio":
            try:
                dados, tipo = await self.p.download_media(ev["media"])
                return await self.transcrever(dados, tipo or ev.get("mime"))
            except Exception:  # noqa: BLE001
                logger.exception("[CENTRAL] áudio %s não deu para ouvir", ev.get("media"))
                await self.m.texto(TEXTO_AUDIO)
                return None
        await self.m.texto(TEXTO_SO_TEXTO)
        return None

    async def tratar(self, ev: dict) -> None:
        texto = await self._texto_do_evento(ev)
        if not texto:
            return
        r = await cerebro.responder(self.redis, texto, lista=self.lista(), historico=await self.historico(),
                                    gerar=self.gerar, medidor=self.medidor)
        corpo = janela.Prefixado(self.m, r.rotulo)._p(r.texto)
        if r.botoes:
            await self.m.botoes(corpo, r.botoes)
        else:
            await self.m.texto(corpo)
        await self.guardar("user", texto)
        await self.guardar("assistant", corpo)

    async def volta(self) -> int:
        n = 0
        while True:
            bruto = await self.redis.lpop(FILA)
            if not bruto:
                break
            n += 1
            try:
                await self.tratar(json.loads(_texto(bruto)))
            except Exception:  # noqa: BLE001
                logger.exception("[CENTRAL] evento falhou: %s", bruto)
                await self.m.texto(TEXTO_FORA)
        await self.m.despejar_pendentes()
        await self.m.pulso_se_preciso()
        return n


def montar(redis) -> Central:
    """Monta a central a partir do ambiente do serviço `central`."""
    from app.agent.gemini_client import generate, transcribe_audio
    from app.blog.custos import Medidor
    from app.blog.repo import RepoSupabase
    from app.channels.service import get_active_channel, get_channel
    from app.config import settings
    from app.db.supabase import get_supabase
    from app.whatsapp.registry import get_provider

    e = os.environ.get
    canal_id = e("CENTRAL_CHANNEL_ID") or e("BLOG_CHANNEL_ID")
    canal = get_channel(canal_id) if canal_id else get_active_channel()
    if not canal:
        raise RuntimeError("nenhum canal ativo do WhatsApp para a central")
    admin = config.admin()
    if not admin:
        raise RuntimeError("defina CENTRAL_ADMIN_PHONE (ou BLOG_ADMIN_PHONE)")
    provider = get_provider(canal)
    medidor = Medidor(RepoSupabase(get_supabase()))
    parametros = e("CENTRAL_TEMPLATE_PARAMETROS") or e("BLOG_TEMPLATE_PARAMETROS") or ""
    m = janela.Mensageiro(redis, provider, admin, e("CENTRAL_TEMPLATE_JANELA") or e("BLOG_TEMPLATE_JANELA"), medidor=medidor,
                          parametros=[x.strip() for x in parametros.split(",") if x.strip()])

    async def transcrever(dados: bytes, tipo: str | None) -> str:
        mime = (tipo or "").split(";")[0].strip().lower() or "audio/ogg"
        texto, um = await transcribe_audio(settings.transcription_model, dados, mime)
        if um:
            await medidor.tokens(None, settings.transcription_model, um.prompt_token_count, um.billed_output_tokens, item="central_audio")
        if not texto:
            raise RuntimeError("transcrição vazia")
        return texto

    registro.validar(registro.agentes())
    return Central(redis=redis, mensageiro=m, provider=provider, gerar=generate, transcrever=transcrever, medidor=medidor)


async def principal() -> None:
    import redis.asyncio as aioredis
    from app.config import settings
    redis = aioredis.from_url(settings.redis_url, decode_responses=True)
    movidas = await janela.migrar_chaves_do_blog(redis)
    if movidas:
        logger.info("[CENTRAL] trouxe %d chaves/mensagens da janela do blog", movidas)
    central = montar(redis)
    logger.info("[CENTRAL] central no ar com %s", ", ".join(a.id for a in registro.agentes()))
    while True:
        try:
            await central.volta()
        except Exception:  # noqa: BLE001 — o relógio nunca morre
            logger.exception("[CENTRAL] volta falhou")
        await asyncio.sleep(VOLTA_S)


if __name__ == "__main__":
    from app.logging_setup import setup_logging
    from app.observability import init_sentry

    setup_logging()
    init_sentry()
    if not config.ligada():
        logger.warning("[CENTRAL] CENTRAL_ATIVO não é true: a central fica parada")
        asyncio.run(asyncio.Event().wait())  # parada, sem reiniciar em loop no Swarm
    asyncio.run(principal())
