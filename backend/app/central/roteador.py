"""Desvio, no webhook da Meta, do que vem do número do dono (central do Rafael, 11/12/2026).

Do número do dono (config.admin()):
- botão com o prefixo de um agente ativo → fila daquele agente (sem IA);
- imagem → o agente ativo que aceita imagem (o feed guarda os prints de referência); a legenda dela vai à central;
- com a central ligada (CENTRAL_ATIVO=true):
  - resposta curta a um pulso pendente → só renova a janela;
  - texto, áudio e o resto → fila da central (app/central/worker.py);
  - nunca vai para a ValerIA; se o desvio der erro, a mensagem é descartada com log (decisão: nada do dono vira lead);
- com a central desligada, o texto segue para a ValerIA, como antes.
Toda mensagem do dono renova a janela de 24 h.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone

from app.central import config, janela, registro
from app.central.agente import FILA

logger = logging.getLogger(__name__)
ACKS = {"ok", "okay", "sim", "blz", "beleza", "certo", "s", "tá", "ta", "show", "valeu", "feito", "pronto", "opa", "joia", "jóia", "top"}


def e_resposta_curta(texto: str | None) -> bool:
    t = (texto or "").strip().lower()
    if not t:
        return False
    if not any(c.isalnum() for c in t):
        return True  # só emoji ou pontuação
    palavras = re.sub(r"[^\w\s]", " ", t).split()
    return 0 < len(palavras) <= 3 and all(p in ACKS for p in palavras)


async def _enfileirar(redis, fila: str, ev: dict) -> None:
    await redis.rpush(fila, json.dumps(ev))


def _payload(msg) -> str | None:
    return (msg.metadata or {}).get("payload") if msg.type == "button" else None


async def capturar(redis, msg) -> bool:
    """True = a mensagem é da central ou de um agente e já foi para a fila; o webhook não a entrega à ValerIA."""
    numero = config.admin()
    if not numero or config.so_digitos(msg.from_number) != numero:
        return False
    try:
        await janela.registrar_entrada(redis, datetime.now(timezone.utc))
        payload = _payload(msg)
        a = registro.por_botao(payload)
        if a:
            ev = a.evento_do_botao(payload)
            if ev:
                await _enfileirar(redis, a.fila, ev)
                return True
        if msg.type == "image" and msg.media_url:
            for ag in registro.agentes():
                if ag.imagem and await ag.imagem(redis, msg.media_url, msg.media_mime):
                    # A legenda da imagem é o pedido ("faz um desse sobre..."): segue para a central como texto.
                    if config.ligada() and msg.text and msg.text.strip():
                        await _enfileirar(redis, FILA, {"tipo": "texto", "texto": msg.text.strip()})
                    return True
        if not config.ligada():
            return False
        pendente = await janela.pulso_pendente(redis)
        if pendente:
            await janela.limpar_pulso_pendente(redis)
            if msg.type == "text" and e_resposta_curta(msg.text):
                return True
        if msg.type == "text" and msg.text and msg.text.strip():
            await _enfileirar(redis, FILA, {"tipo": "texto", "texto": msg.text.strip()})
        elif msg.type == "audio" and msg.media_url:
            await _enfileirar(redis, FILA, {"tipo": "audio", "media": msg.media_url, "mime": msg.media_mime})
        elif msg.type != "reaction":
            await _enfileirar(redis, FILA, {"tipo": "outro", "msg_tipo": msg.type})
        return True
    except Exception:  # noqa: BLE001 — o desvio nunca derruba o webhook
        logger.exception("[CENTRAL] desvio falhou; mensagem do dono descartada (não vira lead)")
        return config.ligada()
