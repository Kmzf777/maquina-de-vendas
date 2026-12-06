"""Cliente mínimo do Admin GraphQL da Shopify para o blog.

Token (doc oficial conferida em 05/12/2026): app do Dev Dashboard instalado na loja; token pelo client credentials
grant — POST https://{loja}/admin/oauth/access_token, form-urlencoded, grant_type/client_id/client_secret. Vale 24 h
(expires_in ≈ 86399); pedimos outro quando vence e ninguém grava token. App e loja na mesma organização do Dev
Dashboard, senão `shop_not_permitted`.
https://shopify.dev/docs/apps/build/authentication-authorization/access-tokens/client-credentials-grant

Escopos: write_content (artigos e blogs) e read_products (achar o produto pelo handle).
Contrato com o tema (fechado pelo hub): template article.video (templateSuffix "video"), metafields custom.videos
(list.url), custom.produtos_relacionados (list.product_reference), custom.autor (single_line_text_field), blog de
handle "blog". SEO em global.title_tag / global.description_tag.
"""
from __future__ import annotations

import json
import time
from typing import Callable

import httpx

from app.blog.tipos import Rascunho

VERSAO_API = "2026-10"
TEMPLATE_SUFFIX = "video"
BLOG_HANDLE = "blog"

METAFIELDS = {
    "videos": ("custom", "videos", "list.url"),
    "produtos": ("custom", "produtos_relacionados", "list.product_reference"),
    "autor": ("custom", "autor", "single_line_text_field"),
    "title_tag": ("global", "title_tag", "single_line_text_field"),
    "description_tag": ("global", "description_tag", "single_line_text_field"),
}


def _mf(nome: str, valor: str) -> dict:
    ns, key, tipo = METAFIELDS[nome]
    return {"namespace": ns, "key": key, "type": tipo, "value": valor}


def entrada_artigo(*, blog_id: str | None, rascunho: Rascunho, corpo: str, autor: str, videos: list[str],
                   produtos_ids: list[str], imagem: dict | None = None, publicado: bool = False) -> dict:
    """O input de articleCreate/articleUpdate de um guia. Puro."""
    # Sem vídeo (em alta, receita clássica): template padrão de artigo e sem o metafield de vídeos.
    mfs = [_mf("videos", json.dumps(videos))] if videos else []
    if produtos_ids:  # lista vazia quebraria a validação do metafield
        mfs.append(_mf("produtos", json.dumps(produtos_ids)))
    mfs += [_mf("autor", autor), _mf("title_tag", rascunho.title_tag), _mf("description_tag", rascunho.description_tag)]
    e: dict = {
        "title": rascunho.titulo, "handle": rascunho.handle, "author": {"name": autor}, "body": corpo,
        "summary": rascunho.resumo_html, "tags": rascunho.tags, "isPublished": publicado,
        "templateSuffix": TEMPLATE_SUFFIX if videos else "", "metafields": mfs,
    }
    if blog_id:
        e["blogId"] = blog_id
    if imagem:
        e["image"] = imagem
    return e


def id_numerico(gid: str) -> str:
    return gid.rsplit("/", 1)[-1]


def _nome_loja(loja: str) -> str:
    return loja.replace("https://", "").replace("http://", "").removesuffix("/").removesuffix(".myshopify.com")


def url_admin_artigo(loja: str, gid: str) -> str:
    return f"https://admin.shopify.com/store/{_nome_loja(loja)}/content/articles/{id_numerico(gid)}"


def url_publica_artigo(dominio: str, handle: str, blog: str = BLOG_HANDLE) -> str:
    d = dominio.replace("https://", "").replace("http://", "").rstrip("/")
    return f"https://{d}/blogs/{blog}/{handle}"


class ErroShopify(Exception):
    pass


class ClienteShopify:
    MARGEM_S = 600  # troca o token 10 min antes de vencer

    def __init__(self, loja: str, client_id: str, client_secret: str, *, agora: Callable[[], float] = time.time,
                 transporte: httpx.AsyncBaseTransport | None = None):
        self.host = loja.replace("https://", "").replace("http://", "").rstrip("/")
        self.client_id = client_id
        self._segredo = client_secret
        self._agora = agora
        self._transporte = transporte
        self._token: tuple[str, float] | None = None

    def _limpar(self, t: str) -> str:
        for s in (self._segredo, self._token[0] if self._token else ""):
            if s and len(s) >= 8:
                t = t.replace(s, "***")
        return t

    def _cliente(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=60, transport=self._transporte)

    async def _pegar_token(self) -> str:
        if self._token and self._agora() < self._token[1] - self.MARGEM_S:
            return self._token[0]
        async with self._cliente() as c:
            r = await c.post(f"https://{self.host}/admin/oauth/access_token", data={
                "grant_type": "client_credentials", "client_id": self.client_id, "client_secret": self._segredo})
        try:
            j = r.json()
        except ValueError:
            j = {}
        if r.status_code >= 400 or not j.get("access_token"):
            erro = j.get("error", "")
            dica = (" — o app e a loja precisam estar na mesma organização do Dev Dashboard" if erro == "shop_not_permitted"
                    else " — confira SHOPIFY_CLIENT_ID e SHOPIFY_CLIENT_SECRET" if erro == "invalid_client" else "")
            raise ErroShopify(self._limpar(f"token da Shopify recusado (HTTP {r.status_code}): {erro} {j.get('error_description', '')}".strip() + dica))
        self._token = (j["access_token"], self._agora() + float(j.get("expires_in") or 86399))
        return self._token[0]

    async def graphql(self, query: str, variables: dict | None = None) -> dict:
        token = await self._pegar_token()
        async with self._cliente() as c:
            r = await c.post(f"https://{self.host}/admin/api/{VERSAO_API}/graphql.json",
                             json={"query": query, "variables": variables or {}},
                             headers={"X-Shopify-Access-Token": token})
        try:
            j = r.json()
        except ValueError:
            j = {}
        if r.status_code >= 400 or j.get("errors"):
            erros = j.get("errors")
            msg = "; ".join(e.get("message", "") for e in erros) if isinstance(erros, list) else str(erros or f"HTTP {r.status_code}")
            raise ErroShopify(self._limpar(f"Shopify: {msg}"))
        return j.get("data") or {}

    def _checar(self, user_errors: list | None, onde: str) -> None:
        if user_errors:
            texto = "; ".join(f"{'.'.join(e.get('field') or [])} {e.get('message', '')}".strip() for e in user_errors)
            raise ErroShopify(self._limpar(f"{onde}: {texto}"))

    async def blog_id(self, handle: str = BLOG_HANDLE) -> str:
        d = await self.graphql("query($q: String!) { blogs(first: 5, query: $q) { nodes { id handle } } }", {"q": f"handle:{handle}"})
        b = next((x for x in d["blogs"]["nodes"] if x["handle"] == handle), None)
        if not b:
            raise ErroShopify(f'a loja não tem o blog de handle "{handle}" (/blogs/{handle})')
        return b["id"]

    async def produtos_por_handle(self, handles: list[str]) -> list[dict]:
        if not handles:
            return []
        d = await self.graphql("query($q: String!, $n: Int!) { products(first: $n, query: $q) { nodes { id handle } } }",
                               {"q": " OR ".join(f"handle:{h}" for h in handles), "n": min(len(handles), 50)})
        nos = {x["handle"]: x["id"] for x in d["products"]["nodes"]}
        return [{"handle": h, "id": nos[h]} for h in handles if h in nos]

    async def criar_artigo(self, entrada: dict) -> dict:
        d = await self.graphql("mutation($article: ArticleCreateInput!) { articleCreate(article: $article) { article { id handle } userErrors { field message } } }",
                               {"article": entrada})
        self._checar(d["articleCreate"]["userErrors"], "articleCreate")
        return d["articleCreate"]["article"]

    async def atualizar_artigo(self, id_: str, entrada: dict) -> dict:
        d = await self.graphql("mutation($id: ID!, $article: ArticleUpdateInput!) { articleUpdate(id: $id, article: $article) { article { id handle } userErrors { field message } } }",
                               {"id": id_, "article": entrada})
        self._checar(d["articleUpdate"]["userErrors"], "articleUpdate")
        return d["articleUpdate"]["article"]

    async def ler_artigo(self, id_: str) -> dict:
        d = await self.graphql("query($id: ID!) { article(id: $id) { id body isPublished handle } }", {"id": id_})
        if not d.get("article"):
            raise ErroShopify(f"o artigo {id_} não existe mais na loja (apagado no admin?)")
        return d["article"]
