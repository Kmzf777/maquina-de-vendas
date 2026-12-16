"""Onde o agente de feed guarda posts, trabalhos e lâminas: tabelas `feed_posts` e `feed_trabalhos` e o bucket
`feed` do Supabase da ValerIA (migrações supabase/migrations/20261215_feed_agente.sql e 20261216_feed_agente_fatia2.sql). `RepoMemoria` é só para teste."""
from __future__ import annotations

import asyncio
import copy

from app.feed.tipos import Post, Trabalho

BUCKET = "feed"
TIPOS = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "webp": "image/webp"}


def tipo_do_arquivo(caminho: str) -> str:
    return TIPOS.get(caminho.rsplit(".", 1)[-1].lower(), "application/octet-stream")


class RepoMemoria:
    def __init__(self):
        self._p: dict[str, Post] = {}
        self._t: dict[str, Trabalho] = {}
        self.arquivos: dict[str, bytes] = {}

    async def posts(self) -> list[Post]:
        return [copy.deepcopy(p) for p in self._p.values()]

    async def gravar_post(self, p: Post) -> None:
        self._p[p.id] = copy.deepcopy(p)

    async def trabalhos(self) -> list[Trabalho]:
        return [copy.deepcopy(t) for t in self._t.values()]

    async def gravar_trabalho(self, t: Trabalho) -> None:
        self._t[t.id] = copy.deepcopy(t)

    async def guardar_arquivo(self, caminho: str, dados: bytes) -> None:
        self.arquivos[caminho] = dados

    async def baixar(self, caminho: str) -> bytes:
        return self.arquivos[caminho]


class RepoSupabase:
    """Cliente síncrono do supabase-py rodado em thread (o worker é assíncrono)."""

    def __init__(self, sb):
        self.sb = sb

    async def _rodar(self, fn):
        return await asyncio.to_thread(fn)

    async def posts(self) -> list[Post]:
        r = await self._rodar(lambda: self.sb.table("feed_posts").select("dados").order("criado_em").execute())
        return [Post.de_dict(x["dados"]) for x in r.data or []]

    async def gravar_post(self, p: Post) -> None:
        linha = {"id": p.id, "estado": p.estado, "dados": p.para_dict(), "criado_em": p.criado_em, "atualizado_em": p.atualizado_em}
        await self._rodar(lambda: self.sb.table("feed_posts").upsert(linha).execute())

    async def trabalhos(self) -> list[Trabalho]:
        r = await self._rodar(lambda: self.sb.table("feed_trabalhos").select("dados").order("criado_em").execute())
        return [Trabalho.de_dict(x["dados"]) for x in r.data or []]

    async def gravar_trabalho(self, t: Trabalho) -> None:
        linha = {"id": t.id, "post": t.post, "estado": t.estado, "dados": t.para_dict(), "criado_em": t.criado_em}
        await self._rodar(lambda: self.sb.table("feed_trabalhos").upsert(linha).execute())

    async def guardar_arquivo(self, caminho: str, dados: bytes) -> None:
        opcoes = {"content-type": tipo_do_arquivo(caminho), "upsert": "true"}
        await self._rodar(lambda: self.sb.storage.from_(BUCKET).upload(caminho, dados, opcoes))

    async def baixar(self, caminho: str) -> bytes:
        return await self._rodar(lambda: self.sb.storage.from_(BUCKET).download(caminho))
