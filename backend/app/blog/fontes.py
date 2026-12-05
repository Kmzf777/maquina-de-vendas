"""As três fontes de vídeo, só leitura.

- Instagram (@cafecanastra): Graph API com o token do usuário do sistema (META_IG_TOKEN, META_IG_USER_ID), os
  Reels com `media_url`, `thumbnail_url` e insights (views, salvamentos, compartilhamentos).
- YouTube (@cafecanastra): Data API v3 — OAuth do dono do canal (YOUTUBE_CLIENT_ID/SECRET/REFRESH_TOKEN), que
  também deixa pôr o link do guia na descrição; sem OAuth, YOUTUBE_API_KEY + YOUTUBE_CANAL_ID só leem.
- TikTok (@cafecanastraoficial): perfil público pelo `yt-dlp --flat-playlist -J`.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
from datetime import datetime, timezone

import httpx

from app.blog.tipos import Video

GRAPH = "https://graph.facebook.com/v25.0"
YT = "https://www.googleapis.com/youtube/v3"


def _agora() -> str:
    return datetime.now(timezone.utc).isoformat()


def _limpar(t: str, *segredos: str | None) -> str:
    for s in segredos:
        if s and len(s) >= 8:
            t = t.replace(s, "***")
    return re.sub(r"(access_token|key)=[^&\s\"']+", r"\1=***", t)


# ── Instagram ──

class Instagram:
    METRICAS = "reach,views,likes,comments,saved,shares"

    def __init__(self, token: str, user_id: str):
        self.token, self.user_id = token, user_id

    async def _get(self, c: httpx.AsyncClient, caminho: str, params: dict) -> dict:
        r = await c.get(f"{GRAPH}/{caminho}", params={**params, "access_token": self.token})
        j = r.json()
        if r.status_code >= 400 or "error" in j:
            raise RuntimeError(_limpar(f"Graph {caminho}: {j.get('error', {}).get('message', r.status_code)}", self.token))
        return j

    async def listar(self, maximo: int = 200) -> list[Video]:
        campos = "id,caption,media_type,media_product_type,permalink,timestamp,like_count,comments_count,media_url,thumbnail_url"
        r: list[Video] = []
        async with httpx.AsyncClient(timeout=60) as c:
            pagina = await self._get(c, f"{self.user_id}/media", {"fields": campos, "limit": "100"})
            midias = list(pagina.get("data", []))
            proximo = pagina.get("paging", {}).get("next")
            while proximo and len(midias) < maximo:
                j = (await c.get(proximo)).json()
                midias += j.get("data", [])
                proximo = j.get("paging", {}).get("next")
            for m in midias[:maximo]:
                if m.get("media_type") != "VIDEO" or not m.get("permalink"):
                    continue
                ins: dict = {}
                try:
                    d = await self._get(c, f"{m['id']}/insights", {"metric": self.METRICAS})
                    for i in d.get("data", []):
                        v = (i.get("values") or [{}])[0].get("value", (i.get("total_value") or {}).get("value"))
                        if isinstance(v, (int, float)):
                            ins[i["name"]] = int(v)
                except RuntimeError:
                    pass  # post sem insight: métricas ficam None
                ts = m.get("timestamp")
                r.append(Video(
                    id=f"instagram:{m['id']}", rede="instagram", id_rede=m["id"], url=m["permalink"], legenda=m.get("caption") or "",
                    publicado_em=datetime.strptime(ts, "%Y-%m-%dT%H:%M:%S%z").isoformat() if ts else None,
                    thumbnail_url=m.get("thumbnail_url"), media_url=m.get("media_url"),
                    views=ins.get("views"), curtidas=ins.get("likes", m.get("like_count")), comentarios=ins.get("comments", m.get("comments_count")),
                    saves=ins.get("saved"), shares=ins.get("shares"), coletado_em=_agora()))
        return r

    async def media_url(self, id_: str) -> str | None:
        async with httpx.AsyncClient(timeout=30) as c:
            return (await self._get(c, id_, {"fields": "media_url"})).get("media_url")


# ── YouTube ──

def duracao_iso(d: str) -> int | None:
    m = re.fullmatch(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", d or "")
    if not m or d in ("P", "PT"):
        return None
    dd, h, mi, s = (int(x or 0) for x in m.groups())
    return dd * 86400 + h * 3600 + mi * 60 + s


def descricao_com_link(descricao: str, url: str) -> str | None:
    if url in descricao:
        return None
    return f"{descricao.rstrip()}\n\nGuia completo: {url}".lstrip()


class YouTube:
    def __init__(self, *, client_id=None, client_secret=None, refresh_token=None, api_key=None, canal_id=None):
        self.cid, self.segredo, self.refresh = client_id, client_secret, refresh_token
        self.api_key, self.canal_id = api_key, canal_id
        self._acesso: tuple[str, float] | None = None

    @property
    def pode_editar(self) -> bool:
        return bool(self.cid and self.segredo and self.refresh)

    async def _token(self, c: httpx.AsyncClient) -> str:
        if self._acesso and asyncio.get_running_loop().time() < self._acesso[1] - 60:
            return self._acesso[0]
        r = await c.post("https://oauth2.googleapis.com/token", data={
            "grant_type": "refresh_token", "client_id": self.cid, "client_secret": self.segredo, "refresh_token": self.refresh})
        j = r.json()
        if r.status_code >= 400 or "access_token" not in j:
            raise RuntimeError(f"Google recusou o token do YouTube: {j.get('error', r.status_code)}")
        self._acesso = (j["access_token"], asyncio.get_running_loop().time() + j.get("expires_in", 3599))
        return self._acesso[0]

    async def _pedir(self, c, metodo: str, caminho: str, params: dict, corpo: dict | None = None) -> dict:
        headers = {}
        if self.pode_editar:
            headers["Authorization"] = f"Bearer {await self._token(c)}"
        elif self.api_key:
            params = {**params, "key": self.api_key}
        else:
            raise RuntimeError("YouTube sem credencial")
        r = await c.request(metodo, f"{YT}/{caminho}", params=params, json=corpo, headers=headers)
        j = r.json()
        if r.status_code >= 400 or "error" in j:
            raise RuntimeError(_limpar(f"YouTube {caminho}: {j.get('error', {}).get('message', r.status_code)}", self.api_key, self.segredo, self.refresh))
        return j

    async def listar(self, maximo: int = 200) -> list[Video]:
        async with httpx.AsyncClient(timeout=60) as c:
            canal = await self._pedir(c, "GET", "channels", {"part": "contentDetails", **({"mine": "true"} if self.pode_editar else {"id": self.canal_id or ""})})
            uploads = (canal.get("items") or [{}])[0].get("contentDetails", {}).get("relatedPlaylists", {}).get("uploads")
            if not uploads:
                raise RuntimeError("YouTube: canal sem playlist de uploads")
            ids, pagina = [], None
            while True:
                p = await self._pedir(c, "GET", "playlistItems", {"part": "contentDetails", "playlistId": uploads, "maxResults": "50", **({"pageToken": pagina} if pagina else {})})
                ids += [i["contentDetails"]["videoId"] for i in p.get("items", [])]
                pagina = p.get("nextPageToken")
                if not pagina or len(ids) >= maximo:
                    break
            r = []
            for i in range(0, min(len(ids), maximo), 50):
                vs = await self._pedir(c, "GET", "videos", {"part": "snippet,statistics,contentDetails", "id": ",".join(ids[i:i + 50])})
                for it in vs.get("items", []):
                    sn, st = it.get("snippet", {}), it.get("statistics", {})
                    th = sn.get("thumbnails", {})
                    thumb = next((th[k]["url"] for k in ("maxres", "standard", "high", "medium", "default") if k in th), None)
                    num = lambda k: int(st[k]) if st.get(k, "").isdigit() else None  # noqa: E731
                    r.append(Video(id=f"youtube:{it['id']}", rede="youtube", id_rede=it["id"], url=f"https://www.youtube.com/watch?v={it['id']}",
                                   titulo=sn.get("title"), legenda=sn.get("description") or "", publicado_em=sn.get("publishedAt"),
                                   duracao_s=duracao_iso(it.get("contentDetails", {}).get("duration", "")), thumbnail_url=thumb,
                                   views=num("viewCount"), curtidas=num("likeCount"), comentarios=num("commentCount"), coletado_em=_agora()))
            return r

    async def acrescentar_link(self, video_id: str, url: str) -> str:
        """Põe "Guia completo: <url>" no fim da descrição. Título, categoria e tags voltam junto (a API apaga o que não vier)."""
        async with httpx.AsyncClient(timeout=60) as c:
            v = await self._pedir(c, "GET", "videos", {"part": "snippet", "id": video_id})
            sn = (v.get("items") or [{}])[0].get("snippet")
            if not sn:
                raise RuntimeError(f"vídeo {video_id} não está no canal autorizado")
            nova = descricao_com_link(sn.get("description") or "", url)
            if nova is None:
                return "ja-tinha"
            corpo = {"id": video_id, "snippet": {"title": sn["title"], "categoryId": sn["categoryId"], "description": nova,
                                                   **({"tags": sn["tags"]} if sn.get("tags") else {})}}
            await self._pedir(c, "PUT", "videos", {"part": "snippet"}, corpo)
            return "feito"


# ── TikTok ──

def id_tiktok(url: str) -> str | None:
    m = re.search(r"tiktok\.com/@[^/]+/video/(\d+)", url or "")
    return m.group(1) if m else None


def videos_do_ytdlp(j: dict) -> list[Video]:
    r = []
    for e in j.get("entries") or []:
        url = e.get("webpage_url") or e.get("url") or ""
        id_ = id_tiktok(url)
        if not id_:
            continue
        num = lambda k: e.get(k) if isinstance(e.get(k), (int, float)) else None  # noqa: E731
        thumb = e.get("thumbnail") or next((t.get("url") for t in e.get("thumbnails") or [] if t.get("url")), None)
        r.append(Video(id=f"tiktok:{id_}", rede="tiktok", id_rede=id_, url=url, titulo=e.get("title"),
                       legenda=e.get("description") or e.get("title") or "",
                       publicado_em=datetime.fromtimestamp(e["timestamp"], timezone.utc).isoformat() if isinstance(e.get("timestamp"), (int, float)) else None,
                       duracao_s=num("duration"), thumbnail_url=thumb, views=num("view_count"), curtidas=num("like_count"),
                       comentarios=num("comment_count"), shares=num("repost_count"), coletado_em=_agora()))
    return r


async def listar_tiktok(perfil: str | None = None) -> list[Video]:
    perfil = perfil or os.environ.get("BLOG_TIKTOK_PERFIL") or "cafecanastraoficial"
    proc = await asyncio.create_subprocess_exec("yt-dlp", "--flat-playlist", "-J", "--no-warnings", f"https://www.tiktok.com/@{perfil}",
                                                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    out, err = await asyncio.wait_for(proc.communicate(), timeout=180)
    if proc.returncode != 0:
        raise RuntimeError(f"yt-dlp no TikTok saiu com {proc.returncode}: {err.decode(errors='replace')[-300:]}")
    return videos_do_ytdlp(json.loads(out))
