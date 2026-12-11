"""Janela de 24 h do WhatsApp com o dono, para a central e todos os agentes (saiu do robô do blog em 11/12/2026).

A Meta só aceita mensagem livre (texto, botões, imagem) até 24 h depois da última mensagem DELE. Com a janela fechada,
sai um modelo de utilidade aprovado (CENTRAL_TEMPLATE_JANELA) e as mensagens ficam guardadas; quando ele responde,
saem na ordem. Para a janela não fechar, quando faltam menos de 4 h a central manda UM pulso, valendo por todos os
agentes; a resposta curta dele só renova a janela (app/central/roteador.py). Desde 01/10/2026 a Meta cobra também a
mensagem dentro da janela: um pulso por janela, no máximo.
"""
from __future__ import annotations

import base64
import json
from datetime import datetime, timedelta, timezone
from typing import Callable

CHAVE_ENTRADA = "central:janela:ultima_entrada"
CHAVE_TEMPLATE = "central:janela:template_em"
CHAVE_PULSO = "central:janela:pulso_em"
CHAVE_PULSO_PENDENTE = "central:janela:pulso_pendente"
CHAVE_PENDENTES = "central:pendentes"
ANTIGAS = {"blog:janela:ultima_entrada": CHAVE_ENTRADA, "blog:janela:template_em": CHAVE_TEMPLATE,
           "blog:janela:pulso_em": CHAVE_PULSO}
ANTIGA_PENDENTES = "blog:pendentes"
DURACAO = timedelta(hours=24)
MARGEM = timedelta(minutes=15)
PULSO_ANTES = timedelta(hours=4)
LIMITE_CORPO = 1024

TEXTO_PULSO = "🤖 Central: responda qualquer coisa (um 👍 basta) para os agentes continuarem falando com você."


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


async def marcar_pulso_pendente(redis) -> None:
    await redis.set(CHAVE_PULSO_PENDENTE, "1", ex=int(DURACAO.total_seconds()))


async def pulso_pendente(redis) -> bool:
    return bool(await redis.get(CHAVE_PULSO_PENDENTE))


async def limpar_pulso_pendente(redis) -> None:
    await redis.delete(CHAVE_PULSO_PENDENTE)


async def migrar_chaves_do_blog(redis) -> int:
    """Primeiro boot da central: traz a janela e as mensagens guardadas pelo blog. Devolve quantas chaves/itens moveu."""
    n = 0
    for velha, nova in ANTIGAS.items():
        v = await redis.get(velha)
        if v is None:
            continue
        if not await redis.get(nova):
            await redis.set(nova, v)
            n += 1
        await redis.delete(velha)
    itens = await redis.lrange(ANTIGA_PENDENTES, 0, -1)
    if itens:
        await redis.rpush(CHAVE_PENDENTES, *itens)
        await redis.delete(ANTIGA_PENDENTES)
        n += len(itens)
    return n


def _corta(s: str | None) -> str | None:
    if s is None or len(s) <= LIMITE_CORPO:
        return s
    return s[: LIMITE_CORPO - 1] + "…"


class Mensageiro:
    """Envia ao dono respeitando a janela. Devolve True se saiu agora, False se ficou guardada."""

    def __init__(self, redis, provider, telefone: str, template: str | None, *, parametros: list[str] | None = None,
                 agora: Callable[[], datetime] | None = None, medidor=None):
        self.redis, self.p, self.tel, self.template = redis, provider, telefone, template
        self.medidor = medidor
        # Os modelos de utilidade aprovados da conta pedem o nome ({{1}}): CENTRAL_TEMPLATE_PARAMETROS=Rafael.
        self.parametros = parametros or []
        self._agora = agora or (lambda: datetime.now(timezone.utc))

    async def _abrir(self) -> None:
        """Manda o modelo de utilidade uma vez a cada 23 h enquanto a janela está fechada."""
        ultimo = _texto(await self.redis.get(CHAVE_TEMPLATE))
        if ultimo and self._agora() - datetime.fromisoformat(ultimo) < timedelta(hours=23):
            return
        if not self.template:
            raise RuntimeError("janela de 24 h fechada e sem CENTRAL_TEMPLATE_JANELA para reabrir")
        comp = [{"type": "body", "parameters": [{"type": "text", "text": x} for x in self.parametros]}] if self.parametros else None
        await self.p.send_template(self.tel, self.template, comp)
        if self.medidor:
            await self.medidor.whatsapp(None, "template")
        await self.redis.set(CHAVE_TEMPLATE, self._agora().isoformat())
        # A resposta do dono ao modelo é só para reabrir (1º teste real do blog: a ValerIA reagiu com ❤️ ao 👍 dele).
        await marcar_pulso_pendente(self.redis)

    async def _enviar(self, item: dict) -> None:
        if self.medidor:
            await self.medidor.whatsapp(None, "mensagem")
        if item["k"] == "texto":
            await self.p.send_text(self.tel, item["corpo"])
        elif item["k"] == "botoes":
            await self.p.send_interactive_buttons(self.tel, item["corpo"], [tuple(b) for b in item["botoes"]])
        elif item["k"] == "imagem":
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
        """Janela aberta mas perto de fechar e sem pulso nesta janela: manda o pulso."""
        agora = self._agora()
        u = await ultima_entrada(self.redis)
        if u is None or not await aberta(self.redis, agora) or agora < u + DURACAO - PULSO_ANTES:
            return False
        p = _texto(await self.redis.get(CHAVE_PULSO))
        if p and datetime.fromisoformat(p) > u:
            return False
        await self.p.send_text(self.tel, TEXTO_PULSO)
        await self.redis.set(CHAVE_PULSO, agora.isoformat())
        await marcar_pulso_pendente(self.redis)
        return True


class Prefixado:
    """As mensagens de um agente: toda mensagem começa com o emoji e o nome dele ("📝 Blog: …")."""

    def __init__(self, m: Mensageiro, rotulo: str):
        self.m, self.rotulo = m, rotulo

    def _p(self, corpo: str) -> str:
        return _corta(f"{self.rotulo}: {corpo}")

    async def texto(self, corpo: str) -> bool:
        return await self.m.texto(self._p(corpo))

    async def botoes(self, corpo: str, botoes: list[tuple[str, str]]) -> bool:
        return await self.m.botoes(self._p(corpo), botoes)

    async def imagem(self, png: bytes, legenda: str | None = None) -> bool:
        return await self.m.imagem(png, self._p(legenda) if legenda else None)
