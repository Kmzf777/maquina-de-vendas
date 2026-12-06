"""Onde a automação guarda vídeos e guias: tabelas `blog_videos` e `blog_guias` do Supabase da ValerIA
(migração supabase/migrations/20261205_blog_automacao.sql). `RepoMemoria` é só para teste."""
from __future__ import annotations

import asyncio
import copy
from datetime import datetime, timedelta, timezone

from app.blog.tipos import Guia, Video


class RepoMemoria:
    def __init__(self):
        self._v: dict[str, Video] = {}
        self._g: dict[str, Guia] = {}
        self._c: list[dict] = []

    async def gravar_custo(self, linha: dict) -> None:
        self._c.append(dict(linha))

    async def custos(self) -> list[dict]:
        return [dict(c) for c in self._c]

    async def videos(self) -> list[Video]:
        return [copy.deepcopy(v) for v in self._v.values()]

    async def gravar_videos(self, vs: list[Video]) -> int:
        for v in vs:
            self._v[v.id] = copy.deepcopy(v)
        return len(vs)

    async def guias(self) -> list[Guia]:
        return [copy.deepcopy(g) for g in self._g.values()]

    async def gravar_guia(self, g: Guia) -> None:
        self._g[g.id] = copy.deepcopy(g)


class RepoSupabase:
    """Cliente síncrono do supabase-py rodado em thread (o worker é assíncrono)."""

    def __init__(self, sb):
        self.sb = sb

    async def _rodar(self, fn):
        return await asyncio.to_thread(fn)

    async def videos(self) -> list[Video]:
        r = await self._rodar(lambda: self.sb.table("blog_videos").select("*").execute())
        return [Video.de_dict(x) for x in r.data or []]

    async def gravar_videos(self, vs: list[Video]) -> int:
        n = 0
        for i in range(0, len(vs), 200):
            lote = [v.para_dict() for v in vs[i:i + 200]]
            await self._rodar(lambda lote=lote: self.sb.table("blog_videos").upsert(lote, on_conflict="id").execute())
            n += len(lote)
        return n

    async def guias(self) -> list[Guia]:
        r = await self._rodar(lambda: self.sb.table("blog_guias").select("*").execute())
        return [Guia.de_dict(x) for x in r.data or []]

    async def gravar_custo(self, linha: dict) -> None:
        await self._rodar(lambda: self.sb.table("blog_custos").insert(linha).execute())

    async def custos(self) -> list[dict]:
        # Só os últimos ~13 meses: o resumo é por mês e a tabela cresce uma linha por chamada.
        desde = (datetime.now(timezone.utc) - timedelta(days=400)).isoformat()
        r = await self._rodar(lambda: self.sb.table("blog_custos").select("*").gte("quando", desde).execute())
        return list(r.data or [])

    async def gravar_guia(self, g: Guia) -> None:
        linha = g.para_dict()
        await self._rodar(lambda: self.sb.table("blog_guias").upsert(linha, on_conflict="id").execute())
