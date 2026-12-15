"""O robô do feed: roda dentro do serviço `blog` (a VPS não tem memória para mais um serviço).

A cada volta: consome a fila `feed:eventos` (cliques e pedidos do Rafael desviados pela central) e manda a prévia
dos posts que o estúdio acabou de enviar. Liga com FEED_ATIVO=true.
Fatia 1 (15/12/2026): publicar e agendar só registram a decisão. Nada vai ao Instagram.
"""
from __future__ import annotations

import json
import logging
import os
import re
import uuid
from datetime import datetime, timedelta, timezone

from app.central import config as central_config, janela
from app.feed import central as feed_central
from app.feed.tipos import FINAIS, Post, Trabalho
from app.feed.whatsapp import msg_previa, nome_do_post

logger = logging.getLogger(__name__)
BRT = timezone(timedelta(hours=-3))
SEM_PUBLICACAO = "A publicação no Instagram ainda não está ligada: nada foi postado."
PEDE_DATA = "Responda com o dia e a hora no formato DD/MM HH:MM (horário de Brasília), por exemplo 18/12 19:00."
_FOI = {"aprovado": "aprovado", "descartado": "descartado"}


def ler_data(texto: str, agora: datetime) -> datetime | None:
    """"DD/MM HH:MM" (ou DD/MM/AAAA HH:MM) no horário de Brasília. Sem ano: a próxima ocorrência."""
    m = re.fullmatch(r"\s*(\d{1,2})/(\d{1,2})(?:/(\d{4}))?\s+(\d{1,2})[:h](\d{2})\s*", texto or "")
    if not m:
        return None
    d, mes, ano, h, mi = (int(x) if x else None for x in m.groups())
    try:
        base = agora.astimezone(BRT)
        q = datetime(ano or base.year, mes, d, h, mi, tzinfo=BRT)
        if ano is None and q <= agora:
            q = q.replace(year=q.year + 1)
        return q
    except ValueError:
        return None


class Robo:
    def __init__(self, *, redis, mensageiro, repo, agora=None):
        self.redis, self.m, self.repo = redis, mensageiro, repo
        self._agora = agora or (lambda: datetime.now(timezone.utc))

    async def _post(self, post_id: str | None) -> Post | None:
        return next((p for p in await self.repo.posts() if p.id == post_id), None)

    async def _gravar(self, p: Post, estado: str) -> None:
        p.estado, p.atualizado_em = estado, self._agora().isoformat()
        await self.repo.gravar_post(p)

    # ── eventos do Rafael ──

    async def _evento(self, e: dict) -> None:
        p = await self._post(e.get("post"))
        if not p:
            await self.m.texto(f"Não encontrei o post {e.get('post')}.")
            return
        if p.estado in FINAIS:
            await self.m.texto(f"{nome_do_post(p).capitalize()} já foi {_FOI[p.estado]}; nada mudou.")
            return
        tipo, op = e.get("tipo"), e.get("op")
        if tipo == "botao" and op == "publicar":
            await self._gravar(p, "aprovado")
            await feed_central.limpar_esperando(self.redis)
            await self.m.texto(f"✅ Aprovação registrada: {nome_do_post(p)}. {SEM_PUBLICACAO}")
        elif tipo == "botao" and op == "descartar":
            await self._gravar(p, "descartado")
            await feed_central.limpar_esperando(self.redis)
            await self.m.texto(f"🗑️ Descartado: {nome_do_post(p)}.")
        elif tipo == "botao" and op == "agendar":
            await feed_central.marcar_esperando(self.redis, "data", p.id)
            await self.m.texto(f"🗓️ Para quando fica {nome_do_post(p)}? {PEDE_DATA}")
        elif tipo == "data":
            q = ler_data(e.get("texto") or "", self._agora())
            if not q:
                await feed_central.marcar_esperando(self.redis, "data", p.id)
                await self.m.texto(f"Não entendi a data de {nome_do_post(p)}. {PEDE_DATA}")
                return
            p.agendado_para = q.isoformat()
            await self._gravar(p, "agendado")
            await feed_central.limpar_esperando(self.redis)
            await self.m.texto(f"🗓️ Agendamento registrado: {nome_do_post(p)} em {q.strftime('%d/%m às %H:%M')}. {SEM_PUBLICACAO}")
        elif tipo == "ajuste":
            agora = self._agora().isoformat()
            await self.repo.gravar_trabalho(Trabalho(id=uuid.uuid4().hex[:12], post=p.id, tipo="ajuste",
                                                     texto=(e.get("texto") or "").strip(), criado_em=agora))
            await self._gravar(p, "ajuste")

    async def consumir_eventos(self) -> None:
        while True:
            bruto = await self.redis.lpop(feed_central.FILA)
            if bruto is None:
                return
            try:
                await self._evento(json.loads(bruto.decode() if isinstance(bruto, bytes) else bruto))
            except Exception:  # noqa: BLE001 — um evento ruim não trava a fila
                logger.exception("[FEED] evento falhou: %s", bruto)

    # ── prévia ──

    async def mostrar_recebidos(self) -> None:
        for p in await self.repo.posts():
            if p.estado != "recebido":
                continue
            try:
                prancha, capa = await self.repo.baixar(p.prancha), await self.repo.baixar(p.capa)
            except Exception as exc:  # noqa: BLE001
                logger.exception("[FEED] arquivos de %s indisponíveis", p.id)
                p.erro = f"não consegui ler as imagens: {exc}"
                await self._gravar(p, "erro")
                await self.m.texto(f"❌ Parou: {nome_do_post(p)}. Não consegui ler as imagens enviadas pelo estúdio; reenvie do PC.")
                continue
            corpo, botoes = msg_previa(p)
            await self.m.imagem(prancha, f"Prancha de {nome_do_post(p)}")
            await self.m.imagem(capa, f"Capa em tamanho real de {nome_do_post(p)}")
            await self.m.botoes(corpo, botoes)
            await self._gravar(p, "revisao")

    async def volta(self) -> None:
        await self.consumir_eventos()
        await self.mostrar_recebidos()


def ativo() -> bool:
    return (os.environ.get("FEED_ATIVO") or "").strip().lower() == "true"


def montar(redis) -> Robo:
    """Monta a partir do ambiente do serviço `blog` (mesmo canal, número e modelo de mensagem da central)."""
    from app.channels.service import get_active_channel, get_channel
    from app.db.supabase import get_supabase
    from app.feed.repo import RepoSupabase
    from app.whatsapp.registry import get_provider

    e = os.environ.get
    canal_id = e("FEED_CHANNEL_ID") or e("CENTRAL_CHANNEL_ID") or e("BLOG_CHANNEL_ID")
    canal = get_channel(canal_id) if canal_id else get_active_channel()
    if not canal:
        raise RuntimeError("nenhum canal ativo do WhatsApp para o agente de feed")
    admin = central_config.admin()
    if not admin:
        raise RuntimeError("defina CENTRAL_ADMIN_PHONE (ou BLOG_ADMIN_PHONE)")
    template = e("CENTRAL_TEMPLATE_JANELA") or e("BLOG_TEMPLATE_JANELA")
    parametros = e("CENTRAL_TEMPLATE_PARAMETROS") or e("BLOG_TEMPLATE_PARAMETROS") or ""
    m = janela.Prefixado(janela.Mensageiro(redis, get_provider(canal), admin, template,
                                           parametros=[x.strip() for x in parametros.split(",") if x.strip()]),
                         feed_central.AGENTE.rotulo)
    return Robo(redis=redis, mensageiro=m, repo=RepoSupabase(get_supabase()))
