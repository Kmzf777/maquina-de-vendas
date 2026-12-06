"""Janela de 24 h do WhatsApp com o Rafael.

A Meta só aceita mensagem livre (texto, botões, imagem) até 24 h depois da última mensagem DELE. Combinado com o
Rafael (05/12/2026): com a janela fechada, o robô manda um modelo de utilidade já aprovado (BLOG_TEMPLATE_JANELA) e
guarda as mensagens; quando ele responde, elas saem na ordem. Para a janela não fechar, quando faltam menos de 4 h
o robô manda um "pulso" e ele responde qualquer coisa (resposta capturada pelo roteador, não vai para a ValerIA).
Desde 01/10/2026 a Meta cobra também a mensagem dentro da janela: um pulso por dia, no máximo.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Callable

CHAVE_ENTRADA = "blog:janela:ultima_entrada"
CHAVE_TEMPLATE = "blog:janela:template_em"
CHAVE_PULSO = "blog:janela:pulso_em"
CHAVE_PENDENTES = "blog:pendentes"
DURACAO = timedelta(hours=24)
MARGEM = timedelta(minutes=15)
PULSO_ANTES = timedelta(hours=4)

TEXTO_PULSO = "🤖 Robô do blog: responda qualquer coisa (um 👍 basta) para eu continuar podendo te mandar as prévias."


def _texto(x):
    return x.decode() if isinstance(x, bytes) else x


async def registrar_entrada(redis, quando: datetime) -> None:
    await redis.set(CHAVE_ENTRADA, quando.isoformat())


async def ultima_entrada(redis) -> datetime | None:
    v = _texto(await redis.get(CHAVE_ENTRADA))
    return datetime.fromisoformat(v) if v else None


async def aberta(redis, agora: datetime) -> bool:
    u = await ultima_entrada(redis)
    return u is not None and agora < u + DURACAO - MARGEM


class Mensageiro:
    """Envia ao Rafael respeitando a janela. Devolve True se saiu agora, False se ficou na fila."""

    def __init__(self, redis, provider, telefone: str, template: str | None, *, parametros: list[str] | None = None,
                 agora: Callable[[], datetime] | None = None, medidor=None):
        self.redis, self.p, self.tel, self.template = redis, provider, telefone, template
        self.medidor = medidor
        # Os modelos de utilidade aprovados da conta pedem o nome ({{1}}): BLOG_TEMPLATE_PARAMETROS=Rafael.
        self.parametros = parametros or []
        self._agora = agora or (lambda: datetime.now(timezone.utc))

    async def _abrir(self) -> None:
        """Manda o modelo de utilidade uma vez a cada 23 h enquanto a janela está fechada."""
        ultimo = _texto(await self.redis.get(CHAVE_TEMPLATE))
        if ultimo and self._agora() - datetime.fromisoformat(ultimo) < timedelta(hours=23):
            return
        if not self.template:
            raise RuntimeError("janela de 24 h fechada e sem BLOG_TEMPLATE_JANELA para reabrir")
        comp = [{"type": "body", "parameters": [{"type": "text", "text": x} for x in self.parametros]}] if self.parametros else None
        await self.p.send_template(self.tel, self.template, comp)
        if self.medidor:
            await self.medidor.whatsapp(None, "template")
        await self.redis.set(CHAVE_TEMPLATE, self._agora().isoformat())
        # A resposta do Rafael ao modelo é do robô, não da ValerIA (1º teste real: ela reagiu com ❤️ ao 👍 dele).
        from app.blog import roteador
        if not await roteador.aguardando(self.redis):
            await roteador.aguardar(self.redis, "pulso", None)

    async def _enviar(self, item: dict) -> None:
        if self.medidor:
            await self.medidor.whatsapp(None, "mensagem")
        if item["k"] == "texto":
            await self.p.send_text(self.tel, item["corpo"])
        elif item["k"] == "botoes":
            await self.p.send_interactive_buttons(self.tel, item["corpo"], [tuple(b) for b in item["botoes"]])
        elif item["k"] == "imagem":
            import base64
            await self.p.send_image_bytes(self.tel, base64.b64decode(item["b64"]), mimetype="image/png", caption=item.get("corpo"))

    async def _mandar(self, item: dict) -> bool:
        if await aberta(self.redis, self._agora()):
            await self._enviar(item)
            return True
        await self.redis.rpush(CHAVE_PENDENTES, json.dumps(item))
        await self._abrir()
        return False

    async def texto(self, corpo: str) -> bool:
        return await self._mandar({"k": "texto", "corpo": corpo})

    async def botoes(self, corpo: str, botoes: list[tuple[str, str]]) -> bool:
        return await self._mandar({"k": "botoes", "corpo": corpo, "botoes": [list(b) for b in botoes]})

    async def imagem(self, png: bytes, legenda: str | None = None) -> bool:
        import base64
        return await self._mandar({"k": "imagem", "b64": base64.b64encode(png).decode(), "corpo": legenda})

    async def despejar_pendentes(self) -> int:
        """Com a janela aberta, manda o que ficou guardado, na ordem."""
        if not await aberta(self.redis, self._agora()):
            return 0
        itens = await self.redis.lrange(CHAVE_PENDENTES, 0, -1)
        await self.redis.delete(CHAVE_PENDENTES)
        for x in itens:
            await self._enviar(json.loads(_texto(x)))
        return len(itens)

    async def pulso_se_preciso(self) -> bool:
        """Janela aberta mas perto de fechar e sem pulso nesta janela: manda o pulso e espera a resposta."""
        from app.blog import roteador
        agora = self._agora()
        u = await ultima_entrada(self.redis)
        if u is None or not await aberta(self.redis, agora) or agora < u + DURACAO - PULSO_ANTES:
            return False
        p = _texto(await self.redis.get(CHAVE_PULSO))
        if p and datetime.fromisoformat(p) > u:
            return False
        await self.p.send_text(self.tel, TEXTO_PULSO)
        await self.redis.set(CHAVE_PULSO, agora.isoformat())
        if not await roteador.aguardando(self.redis):
            await roteador.aguardar(self.redis, "pulso", None)
        return True
