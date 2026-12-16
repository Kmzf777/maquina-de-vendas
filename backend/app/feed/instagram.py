"""Publica um post de feed no @cafecanastra pela Content Publishing API (Instagram com login do Facebook).

Mesmo caminho do publicador da central-claude (src/agentes/instagram/publicar/publicador.ts):
- a API só aceita `image_url` pública e o bucket do Supabase da VPS não é público. Cada JPEG sobe como foto
  NÃO publicada da Página (não aparece no Facebook), a URL do CDN da Meta vai para o Instagram e a foto é
  apagada no fim, também quando a publicação falha;
- 1 lâmina = imagem única; 2 a 10 = carrossel. A legenda vai no contêiner que é publicado;
- o POST de `media_publish` nunca é repetido: repetir pode publicar duas vezes. Se ele cai sem resposta (rede ou
  5xx), o erro sai com `incerto=True` e o robô para o post para o Rafael conferir o perfil.

Variáveis: META_IG_TOKEN e META_IG_USER_ID (as mesmas do blog) e META_PAGINA_ID (sem ela, a Página é descoberta
por /me/accounts). O token nunca vai para log nem para mensagem de erro.
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
from typing import Awaitable, Callable

import httpx

logger = logging.getLogger(__name__)
GRAPH = "https://graph.facebook.com/v25.0"
MAX_LAMINAS = 10
# As métricas que a API entrega para post de feed (medido em 15/12/2026 no coletor da central-claude,
# src/agentes/instagram/metricas/coletor.ts). Se a Meta recusar as três últimas, vale a lista básica.
METRICAS_BASE = ("reach", "views", "likes", "comments", "saved", "shares")
METRICAS_FEED = (*METRICAS_BASE, "follows", "profile_visits", "profile_activity")


class ErroInstagram(Exception):
    """`incerto`: o pedido de publicação saiu e não dá para saber se o post foi ao ar."""

    def __init__(self, mensagem: str, *, incerto: bool = False):
        super().__init__(mensagem)
        self.incerto = incerto


class Publicador:
    def __init__(self, token: str | None, ig_user_id: str | None, pagina_id: str | None = None, *,
                 transporte: httpx.AsyncBaseTransport | None = None,
                 esperar: Callable[[float], Awaitable[None]] = asyncio.sleep,
                 intervalo_s: float = 3.0, espera_max_s: float = 300.0):
        self.token, self.ig_user_id, self.pagina_id = token or "", ig_user_id or "", pagina_id or None
        self._transporte, self._esperar = transporte, esperar
        self.intervalo_s, self.espera_max_s = intervalo_s, espera_max_s
        self._pagina: tuple[str, str] | None = None     # (id, token da Página)

    def _limpar(self, t: str) -> str:
        for s in (self.token, self._pagina[1] if self._pagina else ""):
            if s and len(s) >= 8:
                t = t.replace(s, "***")
        return re.sub(r"access_token=[^&\s\"']+", "access_token=***", t)

    async def _pedir(self, c: httpx.AsyncClient, metodo: str, caminho: str, etapa: str, *, params: dict | None = None,
                     data: dict | None = None, files: dict | None = None, token: str | None = None,
                     publicacao: bool = False) -> dict:
        """Uma chamada à Graph API. `etapa` é o que aparece para o Rafael se falhar ("criar a lâmina 2")."""
        token = token or self.token
        if metodo == "POST":
            data = {**(data or {}), "access_token": token}
        else:
            params = {**(params or {}), "access_token": token}
        try:
            r = await c.request(metodo, f"{GRAPH}/{caminho}", params=params, data=data, files=files)
        except httpx.HTTPError as exc:
            logger.warning("[FEED] sem resposta da Meta ao %s: %s", etapa, self._limpar(f"{type(exc).__name__}: {exc}"))
            raise ErroInstagram(f"a Meta não respondeu ao {etapa} (falha de conexão)", incerto=publicacao) from None
        try:
            j = r.json()
        except ValueError:
            j = {}
        if not isinstance(j, dict):
            j = {}
        if r.status_code < 400 and "error" not in j:
            return j
        motivo = (j.get("error") or {}).get("message") if isinstance(j.get("error"), dict) else None
        raise ErroInstagram(self._limpar(f"a Meta recusou {etapa}: {motivo or f'HTTP {r.status_code}'}"),
                            incerto=publicacao and r.status_code >= 500)

    async def _pagina_e_token(self, c: httpx.AsyncClient) -> tuple[str, str]:
        if self._pagina:
            return self._pagina
        if self.pagina_id:
            j = await self._pedir(c, "GET", self.pagina_id, "ler a Página do Facebook", params={"fields": "access_token"})
            if not isinstance(j.get("access_token"), str):
                raise ErroInstagram("a Página do Facebook não devolveu o token dela: falta permissão de Página no token da Meta")
            self._pagina = (self.pagina_id, j["access_token"])
            return self._pagina
        j = await self._pedir(c, "GET", "me/accounts", "listar as Páginas do Facebook",
                              params={"fields": "id,access_token,instagram_business_account"})
        p = next((x for x in j.get("data") or [] if (x.get("instagram_business_account") or {}).get("id") == self.ig_user_id), None)
        if not p or not p.get("access_token"):
            raise ErroInstagram("nenhuma Página do token da Meta está ligada a este Instagram (defina META_PAGINA_ID)")
        self._pagina = (str(p["id"]), p["access_token"])
        return self._pagina

    async def _hospedar(self, c: httpx.AsyncClient, jpeg: bytes, n: int) -> str:
        """Sobe o JPEG como foto não publicada da Página e devolve o id da foto (para ler a URL e apagar no fim)."""
        pagina, token = await self._pagina_e_token(c)
        r = await self._pedir(c, "POST", f"{pagina}/photos", f"subir a lâmina {n}", data={"published": "false"},
                              files={"source": (f"{n:02d}.jpg", jpeg, "image/jpeg")}, token=token)
        return str(r["id"])

    async def _url_da_foto(self, c: httpx.AsyncClient, foto: str, n: int) -> str:
        _, token = await self._pagina_e_token(c)
        j = await self._pedir(c, "GET", foto, f"ler o endereço da lâmina {n}", params={"fields": "images"}, token=token)
        imagens = sorted((x for x in j.get("images") or [] if x.get("source")), key=lambda x: x.get("width") or 0, reverse=True)
        if not imagens:
            raise ErroInstagram(f"a Meta não devolveu o endereço da lâmina {n}")
        return imagens[0]["source"]

    async def _aguardar(self, c: httpx.AsyncClient, conteiner: str, oque: str) -> None:
        gasto = 0.0
        while True:
            j = await self._pedir(c, "GET", conteiner, f"conferir {oque}", params={"fields": "status_code,status"})
            s = str(j.get("status_code") or "")
            if s in ("FINISHED", "PUBLISHED"):
                return
            if s in ("ERROR", "EXPIRED"):
                raise ErroInstagram(self._limpar(f"a Meta não conseguiu processar {oque} ({s}): {j.get('status') or 'sem detalhe'}"))
            if gasto + self.intervalo_s > self.espera_max_s:
                raise ErroInstagram(f"a Meta demorou demais para processar {oque} (mais de {int(self.espera_max_s // 60) or 1} min)")
            await self._esperar(self.intervalo_s)
            gasto += self.intervalo_s

    async def publicar(self, jpegs: list[bytes], legenda: str) -> dict:
        """Publica e devolve {"id", "permalink"}. Levanta ErroInstagram com o motivo em português."""
        if not self.token or not self.ig_user_id:
            raise ErroInstagram("faltam META_IG_TOKEN e META_IG_USER_ID no servidor")
        if not 1 <= len(jpegs) <= MAX_LAMINAS:
            raise ErroInstagram(f"o Instagram aceita de 1 a {MAX_LAMINAS} lâminas e este post tem {len(jpegs)}")
        fotos: list[str] = []
        midia = f"{self.ig_user_id}/media"
        async with httpx.AsyncClient(timeout=60, transport=self._transporte) as c:
            try:
                if len(jpegs) == 1:
                    foto = await self._hospedar(c, jpegs[0], 1)
                    fotos.append(foto)
                    url = await self._url_da_foto(c, foto, 1)
                    conteiner = str((await self._pedir(c, "POST", midia, "criar o post", data={"image_url": url, "caption": legenda}))["id"])
                else:
                    filhos = []
                    for n, jpeg in enumerate(jpegs, 1):
                        foto = await self._hospedar(c, jpeg, n)
                        fotos.append(foto)
                        url = await self._url_da_foto(c, foto, n)
                        filho = str((await self._pedir(c, "POST", midia, f"criar a lâmina {n}",
                                                       data={"image_url": url, "is_carousel_item": "true"}))["id"])
                        await self._aguardar(c, filho, f"a lâmina {n}")
                        filhos.append(filho)
                    conteiner = str((await self._pedir(c, "POST", midia, "montar o carrossel", data={
                        "media_type": "CAROUSEL", "children": ",".join(filhos), "caption": legenda}))["id"])
                await self._aguardar(c, conteiner, "o post")
                pub = await self._pedir(c, "POST", f"{self.ig_user_id}/media_publish", "pedido de publicação",
                                        data={"creation_id": conteiner}, publicacao=True)
                # Daqui em diante o post está no ar: nada mais pode virar "falhou".
                id_ = str(pub.get("id") or "")
                permalink = None
                try:
                    permalink = (await self._pedir(c, "GET", id_, "ler o link do post", params={"fields": "permalink"})).get("permalink")
                except Exception as exc:  # noqa: BLE001
                    logger.warning("[FEED] publicado, mas o link não veio: %s", self._limpar(str(exc)))
                return {"id": id_, "permalink": permalink}
            finally:
                for foto in fotos:
                    try:
                        _, token = await self._pagina_e_token(c)
                        await self._pedir(c, "DELETE", foto, "apagar a foto temporária", token=token)
                    except Exception as exc:  # noqa: BLE001 — foto não publicada que sobra não aparece em lugar nenhum
                        logger.warning("[FEED] não apaguei a foto temporária %s: %s", foto, self._limpar(str(exc)))


    async def medir(self, midia_id: str) -> dict[str, int]:
        """As métricas do post publicado, pelo nome da Meta (reach, shares, follows, profile_visits...). Só entram as
        que vieram com número: métrica ausente não vira zero."""
        if not (self.token and midia_id):
            raise ErroInstagram("faltam META_IG_TOKEN ou o id da mídia para ler as métricas")
        async with httpx.AsyncClient(transport=self._transporte, timeout=30) as c:
            for i, metricas in enumerate((METRICAS_FEED, METRICAS_BASE)):
                try:
                    j = await self._pedir(c, "GET", f"{midia_id}/insights", "ler as métricas", params={"metric": ",".join(metricas)})
                except ErroInstagram:
                    if i == 1:
                        raise
                    continue
                r: dict[str, int] = {}
                for item in j.get("data") or []:
                    if not isinstance(item, dict):
                        continue
                    valores = item.get("values") or []
                    v = valores[0].get("value") if valores and isinstance(valores[0], dict) else None
                    if v is None and isinstance(item.get("total_value"), dict):
                        v = item["total_value"].get("value")
                    if isinstance(v, (int, float)) and not isinstance(v, bool):
                        r[str(item.get("name"))] = int(v)
                return r
        return {}


def do_ambiente() -> Publicador:
    """Sem credencial, o publicador existe e recusa com o motivo: o Rafael fica sabendo no clique."""
    e = os.environ.get
    return Publicador(e("META_IG_TOKEN"), e("META_IG_USER_ID"), e("META_PAGINA_ID"))
