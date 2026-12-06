"""Automação do blog: cliente da Shopify (client credentials, articleCreate no contrato com o tema)."""
import json

import httpx
import pytest
import respx

from app.blog.shopify import METAFIELDS, ClienteShopify, ErroShopify, entrada_artigo, url_admin_artigo
from app.blog.tipos import Rascunho

SEGREDO = "shpss_segredo_que_nao_pode_vazar"
TOKEN = "shpat_token_que_nao_pode_vazar"
LOJA = "canastra-teste.myshopify.com"
R = Rascunho(titulo="Como fazer café coado", handle="como-fazer-cafe-coado", title_tag="Como fazer café coado",
             description_tag="15 g para 250 ml.", resumo_html="<p>Resumo</p>", corpo_html="<p>Corpo</p>",
             tags=["preparo"], produtos=["classico"], alt_imagem="Coado")


def test_entrada_artigo_contrato():
    e = entrada_artigo(blog_id="gid://shopify/Blog/1", rascunho=R, corpo="<p>Final</p>", autor="Rafael",
                       videos=["https://www.youtube.com/watch?v=abc", "https://www.instagram.com/reel/XYZ/"],
                       produtos_ids=["gid://shopify/Product/9"], imagem={"url": "https://i.ytimg.com/x.jpg", "altText": "Coado"})
    assert e["isPublished"] is False and e["templateSuffix"] == "video" and e["blogId"] == "gid://shopify/Blog/1"
    assert e["author"] == {"name": "Rafael"} and e["body"] == "<p>Final</p>" and e["image"]["url"].endswith("x.jpg")
    mf = {f"{m['namespace']}.{m['key']}": m for m in e["metafields"]}
    assert mf["custom.videos"] == {"namespace": "custom", "key": "videos", "type": "list.url",
                                   "value": json.dumps(["https://www.youtube.com/watch?v=abc", "https://www.instagram.com/reel/XYZ/"])}
    assert mf["custom.produtos_relacionados"]["type"] == "list.product_reference"
    assert mf["custom.produtos_relacionados"]["value"] == '["gid://shopify/Product/9"]'
    assert mf["custom.autor"]["value"] == "Rafael"
    assert mf["global.title_tag"]["value"] == R.title_tag and mf["global.description_tag"]["value"] == R.description_tag
    assert METAFIELDS["videos"] == ("custom", "videos", "list.url")
    sem = entrada_artigo(blog_id="b", rascunho=R, corpo="c", autor="Rafael", videos=["https://x.y/z"], produtos_ids=[])
    assert not any(m["key"] == "produtos_relacionados" for m in sem["metafields"])


def test_url_admin():
    assert url_admin_artigo(LOJA, "gid://shopify/Article/77") == "https://admin.shopify.com/store/canastra-teste/content/articles/77"


@respx.mock
async def test_token_client_credentials_e_reuso():
    agora = [1_000_000.0]
    tok = respx.post(f"https://{LOJA}/admin/oauth/access_token").mock(
        return_value=httpx.Response(200, json={"access_token": TOKEN, "expires_in": 86399}))
    gql = respx.post(url__regex=rf"https://{LOJA}/admin/api/\d{{4}}-\d{{2}}/graphql\.json").mock(
        return_value=httpx.Response(200, json={"data": {"blogs": {"nodes": [{"id": "gid://shopify/Blog/1", "handle": "blog"}]}}}))
    c = ClienteShopify(LOJA, "cid", SEGREDO, agora=lambda: agora[0])
    assert await c.blog_id() == "gid://shopify/Blog/1"
    corpo = dict(x.split("=") for x in tok.calls[0].request.content.decode().split("&"))
    assert corpo["grant_type"] == "client_credentials" and corpo["client_id"] == "cid"
    assert gql.calls[0].request.headers["X-Shopify-Access-Token"] == TOKEN
    await c.blog_id()
    assert tok.call_count == 1
    agora[0] += 86_000
    await c.blog_id()
    assert tok.call_count == 2


@respx.mock
async def test_erros_sem_vazar_segredo():
    respx.post(f"https://{LOJA}/admin/oauth/access_token").mock(
        return_value=httpx.Response(400, json={"error": "shop_not_permitted", "error_description": f"nope {SEGREDO}"}))
    c = ClienteShopify(LOJA, "cid", SEGREDO)
    with pytest.raises(ErroShopify) as e:
        await c.blog_id()
    assert "mesma organização" in str(e.value) and SEGREDO not in str(e.value)


@respx.mock
async def test_user_errors_viram_erro():
    respx.post(f"https://{LOJA}/admin/oauth/access_token").mock(return_value=httpx.Response(200, json={"access_token": TOKEN, "expires_in": 86399}))
    respx.post(url__regex=r".*/graphql\.json").mock(return_value=httpx.Response(200, json={"data": {"articleCreate": {
        "article": None, "userErrors": [{"field": ["handle"], "message": f"Handle já usado {TOKEN}"}]}}}))
    c = ClienteShopify(LOJA, "cid", SEGREDO)
    with pytest.raises(ErroShopify) as e:
        await c.criar_artigo({"title": "t"})
    assert "Handle já usado" in str(e.value) and TOKEN not in str(e.value)
