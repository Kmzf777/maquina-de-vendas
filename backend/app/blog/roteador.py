"""Desvio, no webhook da Meta, do que é do robô do blog (decisão 2A do Rafael, 05/12/2026).

Só olha mensagens do número do Rafael (BLOG_ADMIN_PHONE) com BLOG_ATIVO=true. Vão para a fila do blog:
- o clique num botão `blog:*`;
- o texto que ele escreve quando o robô está esperando um (ajuste depois de uma prévia, data do agendamento,
  resposta ao pulso da janela de 24 h) — uma vez só; o próximo texto já segue para a ValerIA.
Todo o resto segue para a ValerIA, como sempre. Qualquer mensagem dele renova a janela de 24 h.
O worker do blog (serviço `blog`) consome a fila `blog:eventos`.
"""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone

from app.blog import janela
from app.blog.whatsapp import ler_botao

logger = logging.getLogger(__name__)

FILA = "blog:eventos"
CHAVE_AGUARDANDO = "blog:aguardando"
TTL_AGUARDANDO = 7 * 86400


def _texto(x) -> str | None:
    return x.decode() if isinstance(x, bytes) else x


def admin() -> str | None:
    if (os.environ.get("BLOG_ATIVO") or "").strip().lower() != "true":
        return None
    return "".join(c for c in (os.environ.get("BLOG_ADMIN_PHONE") or "") if c.isdigit()) or None


async def aguardar(redis, tipo: str, guia: str | None) -> None:
    """O próximo texto do Rafael é deste tipo: `ajuste`, `data` ou `pulso`."""
    await redis.set(CHAVE_AGUARDANDO, json.dumps({"tipo": tipo, "guia": guia}), ex=TTL_AGUARDANDO)


async def aguardando(redis) -> dict | None:
    v = _texto(await redis.get(CHAVE_AGUARDANDO))
    return json.loads(v) if v else None


async def _enfileirar(redis, tipo: str, op: str | None, guia: str | None, texto: str | None) -> None:
    await redis.rpush(FILA, json.dumps({"tipo": tipo, "op": op, "guia": guia, "texto": texto}))


async def capturar(redis, msg) -> bool:
    """True = a mensagem é do blog e já foi para a fila; o webhook não a entrega à ValerIA."""
    numero = admin()
    if not numero or "".join(c for c in (msg.from_number or "") if c.isdigit()) != numero:
        return False
    try:
        await janela.registrar_entrada(redis, datetime.now(timezone.utc))
        if msg.type == "button":
            b = ler_botao((msg.metadata or {}).get("payload"))
            if b:
                await _enfileirar(redis, "botao", b[0], b[1], None)
                return True
            return False
        if msg.type == "text" and msg.text:
            esp = await aguardando(redis)
            if esp:
                await redis.delete(CHAVE_AGUARDANDO)
                await _enfileirar(redis, esp["tipo"], None, esp.get("guia"), msg.text.strip())
                return True
    except Exception:  # noqa: BLE001 — falha do blog nunca derruba o webhook da ValerIA
        logger.exception("[BLOG] desvio falhou; a mensagem segue para a ValerIA")
    return False
