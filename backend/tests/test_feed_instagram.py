"""Agente de feed: publicação no Instagram pela Content Publishing API. A Meta aqui é falsa (httpx.MockTransport); sem rede."""
from urllib.parse import parse_qs

import httpx
import pytest

from app.feed.instagram import ErroInstagram, Publicador

TOKEN = "EAAG-token-do-sistema-0123456789"
TOKEN_PAGINA = "EAAG-token-da-pagina-9876543210"
IG, PAGINA = "17841400000000000", "100200300"
LINK = "https://www.instagram.com/p/XYZ/"
V = "/v25.0"


class Meta:
    """Uma Graph API mínima: guarda cada chamada e responde como a Meta responde no caminho feliz."""

    def __init__(self):
        self.chamadas: list[tuple[str, str, dict]] = []
        self.status: dict[str, list[str]] = {}      # contêiner -> fila de status_code (vazia = FINISHED)
        self.falhas: dict[tuple[str, str], object] = {}   # (método, sufixo do caminho) -> httpx.Response ou Exception
        self.n_foto = self.n_cont = 0

    def __call__(self, req: httpx.Request) -> httpx.Response:
        caminho = req.url.path.removeprefix(V + "/")
        tipo = req.headers.get("content-type", "")
        corpo = {k: v[0] for k, v in parse_qs(req.content.decode()).items()} if "urlencoded" in tipo else {}
        if "multipart" in tipo:
            corpo = {"_multipart": req.content}
        self.chamadas.append((req.method, caminho, {**dict(req.url.params), **corpo}))
        for (metodo, fim), resposta in self.falhas.items():
            if req.method == metodo and caminho.endswith(fim):
                if isinstance(resposta, Exception):
                    raise resposta
                return resposta
        if req.method == "GET" and caminho == PAGINA:
            return httpx.Response(200, json={"access_token": TOKEN_PAGINA, "id": PAGINA})
        if req.method == "GET" and caminho == "me/accounts":
            return httpx.Response(200, json={"data": [
                {"id": "999", "access_token": "outro-token-qualquer", "instagram_business_account": {"id": "1"}},
                {"id": PAGINA, "access_token": TOKEN_PAGINA, "instagram_business_account": {"id": IG}}]})
        if req.method == "POST" and caminho == f"{PAGINA}/photos":
            self.n_foto += 1
            return httpx.Response(200, json={"id": f"foto{self.n_foto}"})
        if req.method == "GET" and caminho.startswith("foto"):
            return httpx.Response(200, json={"images": [{"width": 320, "source": f"https://cdn.meta/{caminho}-p.jpg"},
                                                        {"width": 1080, "source": f"https://cdn.meta/{caminho}.jpg"}]})
        if req.method == "DELETE" and caminho.startswith("foto"):
            return httpx.Response(200, json={"success": True})
        if req.method == "POST" and caminho == f"{IG}/media":
            self.n_cont += 1
            return httpx.Response(200, json={"id": f"cont{self.n_cont}"})
        if req.method == "GET" and caminho.startswith("cont"):
            fila = self.status.get(caminho) or []
            return httpx.Response(200, json={"status_code": fila.pop(0) if fila else "FINISHED", "status": "detalhe da Meta"})
        if req.method == "POST" and caminho == f"{IG}/media_publish":
            return httpx.Response(200, json={"id": "midia1"})
        if req.method == "GET" and caminho == "midia1":
            return httpx.Response(200, json={"permalink": LINK})
        return httpx.Response(404, json={"error": {"message": f"caminho inesperado no teste: {req.method} {caminho}"}})

    def de(self, metodo, fim):
        return [c for c in self.chamadas if c[0] == metodo and c[1].endswith(fim)]


def montar(meta=None, pagina=PAGINA, **kw):
    meta = meta or Meta()
    esperas = []

    async def esperar(s):
        esperas.append(s)

    pub = Publicador(TOKEN, IG, pagina, transporte=httpx.MockTransport(meta), esperar=esperar, **kw)
    return pub, meta, esperas


async def test_carrossel_sobe_as_fotos_cria_os_conteineres_publica_e_apaga_as_fotos():
    pub, meta, _ = montar()
    r = await pub.publicar([b"JPEG-1", b"JPEG-2", b"JPEG-3"], "Vira o pacote.\n\n#cafe")
    assert r == {"id": "midia1", "permalink": LINK}
    fotos = meta.de("POST", "/photos")
    assert len(fotos) == 3 and all(b"JPEG-" in f[2]["_multipart"] for f in fotos)
    assert b'name="published"' in fotos[0][2]["_multipart"] and b"false" in fotos[0][2]["_multipart"]
    midias = [c[2] for c in meta.de("POST", f"{IG}/media")]
    assert [m.get("image_url") for m in midias[:3]] == ["https://cdn.meta/foto1.jpg", "https://cdn.meta/foto2.jpg", "https://cdn.meta/foto3.jpg"]
    assert all(m["is_carousel_item"] == "true" and "caption" not in m for m in midias[:3])
    assert midias[3]["media_type"] == "CAROUSEL" and midias[3]["children"] == "cont1,cont2,cont3"
    assert midias[3]["caption"] == "Vira o pacote.\n\n#cafe"
    assert [c[2]["creation_id"] for c in meta.de("POST", "/media_publish")] == ["cont4"]
    assert sorted(c[1] for c in meta.chamadas if c[0] == "DELETE") == ["foto1", "foto2", "foto3"]
    # a ordem importa: só publica depois de todos os contêineres prontos, e só apaga as fotos no fim
    ordem = [f"{c[0]} {c[1]}" for c in meta.chamadas]
    assert ordem.index(f"POST {IG}/media_publish") > ordem.index("GET cont4")
    assert ordem.index("DELETE foto1") > ordem.index(f"POST {IG}/media_publish")


async def test_imagem_unica_vai_num_conteiner_so_com_a_legenda():
    pub, meta, _ = montar()
    r = await pub.publicar([b"JPEG-1"], "Legenda")
    assert r["permalink"] == LINK
    midias = [c[2] for c in meta.de("POST", f"{IG}/media")]
    assert len(midias) == 1 and midias[0]["image_url"] == "https://cdn.meta/foto1.jpg" and midias[0]["caption"] == "Legenda"
    assert "is_carousel_item" not in midias[0] and "media_type" not in midias[0]
    assert [c[2]["creation_id"] for c in meta.de("POST", "/media_publish")] == ["cont1"]
    assert [c[1] for c in meta.chamadas if c[0] == "DELETE"] == ["foto1"]


async def test_a_foto_sobe_com_o_token_da_pagina_e_o_resto_com_o_do_sistema():
    pub, meta, _ = montar()
    await pub.publicar([b"JPEG-1"], "Legenda")
    assert TOKEN_PAGINA.encode() in meta.de("POST", "/photos")[0][2]["_multipart"]
    assert meta.de("POST", f"{IG}/media")[0][2]["access_token"] == TOKEN
    assert meta.de("DELETE", "foto1")[0][2]["access_token"] == TOKEN_PAGINA


async def test_sem_pagina_configurada_descobre_a_que_esta_ligada_ao_instagram():
    pub, meta, _ = montar(pagina=None)
    await pub.publicar([b"JPEG-1"], "Legenda")
    assert meta.de("GET", "me/accounts") and len(meta.de("POST", f"{PAGINA}/photos")) == 1


async def test_espera_o_conteiner_ficar_pronto_antes_de_publicar():
    meta = Meta()
    meta.status["cont1"] = ["IN_PROGRESS", "IN_PROGRESS"]
    pub, meta, esperas = montar(meta, intervalo_s=2)
    await pub.publicar([b"JPEG-1"], "Legenda")
    assert esperas == [2, 2] and len(meta.de("GET", "cont1")) == 3


async def test_conteiner_que_nunca_fica_pronto_desiste_sem_publicar_e_apaga_a_foto():
    meta = Meta()
    meta.status["cont1"] = ["IN_PROGRESS"] * 50
    pub, meta, esperas = montar(meta, intervalo_s=5, espera_max_s=20)
    with pytest.raises(ErroInstagram) as e:
        await pub.publicar([b"JPEG-1"], "Legenda")
    assert "demorou" in str(e.value) and e.value.incerto is False
    assert meta.de("POST", "/media_publish") == [] and meta.de("DELETE", "foto1")
    assert sum(esperas) <= 20


async def test_conteiner_com_erro_nao_publica_explica_e_apaga_as_fotos():
    meta = Meta()
    meta.status["cont2"] = ["ERROR"]
    pub, meta, _ = montar(meta)
    with pytest.raises(ErroInstagram) as e:
        await pub.publicar([b"JPEG-1", b"JPEG-2"], "Legenda")
    assert "lâmina 2" in str(e.value) and e.value.incerto is False
    assert meta.de("POST", "/media_publish") == []
    assert sorted(c[1] for c in meta.chamadas if c[0] == "DELETE") == ["foto1", "foto2"]


async def test_recusa_da_meta_vira_erro_claro_e_o_token_nunca_aparece():
    meta = Meta()
    meta.falhas[("POST", f"{IG}/media")] = httpx.Response(400, json={"error": {
        "message": f"Invalid OAuth access token {TOKEN} for https://graph.facebook.com/x?access_token={TOKEN_PAGINA}", "code": 190}})
    pub, meta, _ = montar(meta)
    with pytest.raises(ErroInstagram) as e:
        await pub.publicar([b"JPEG-1"], "Legenda")
    assert "Meta recusou" in str(e.value) and "Invalid OAuth" in str(e.value)
    assert TOKEN not in str(e.value) and TOKEN_PAGINA not in str(e.value)
    assert e.value.incerto is False and meta.de("DELETE", "foto1")


async def test_queda_de_rede_antes_de_publicar_e_falha_certa():
    meta = Meta()
    meta.falhas[("POST", "/photos")] = httpx.ConnectError(f"falhou em https://graph.facebook.com/?access_token={TOKEN}")
    pub, meta, _ = montar(meta)
    with pytest.raises(ErroInstagram) as e:
        await pub.publicar([b"JPEG-1"], "Legenda")
    assert e.value.incerto is False and TOKEN not in str(e.value)


async def test_queda_de_rede_no_pedido_de_publicacao_fica_marcada_como_incerta():
    meta = Meta()
    meta.falhas[("POST", "/media_publish")] = httpx.ReadTimeout("sem resposta")
    pub, meta, _ = montar(meta)
    with pytest.raises(ErroInstagram) as e:
        await pub.publicar([b"JPEG-1"], "Legenda")
    assert e.value.incerto is True
    assert len(meta.de("POST", "/media_publish")) == 1      # POST de publicação nunca é repetido
    assert meta.de("DELETE", "foto1")


async def test_erro_5xx_no_pedido_de_publicacao_tambem_e_incerto_e_recusa_4xx_nao():
    for resposta, incerto in ((httpx.Response(502, text="Bad Gateway"), True),
                              (httpx.Response(400, json={"error": {"message": "Application request limit reached"}}), False)):
        meta = Meta()
        meta.falhas[("POST", "/media_publish")] = resposta
        pub, meta, _ = montar(meta)
        with pytest.raises(ErroInstagram) as e:
            await pub.publicar([b"JPEG-1"], "Legenda")
        assert e.value.incerto is incerto


async def test_publicado_sem_conseguir_ler_o_link_ainda_conta_como_publicado():
    meta = Meta()
    meta.falhas[("GET", "midia1")] = httpx.Response(500, json={"error": {"message": "erro interno"}})
    pub, meta, _ = montar(meta)
    assert await pub.publicar([b"JPEG-1"], "Legenda") == {"id": "midia1", "permalink": None}


async def test_falha_ao_apagar_a_foto_temporaria_nao_derruba_a_publicacao():
    meta = Meta()
    meta.falhas[("DELETE", "foto1")] = httpx.Response(500, json={"error": {"message": "erro interno"}})
    pub, meta, _ = montar(meta)
    assert (await pub.publicar([b"JPEG-1"], "Legenda"))["permalink"] == LINK


@pytest.mark.parametrize("jpegs", [[], [b"x"] * 11])
async def test_quantidade_de_laminas_fora_do_limite_nem_chama_a_meta(jpegs):
    pub, meta, _ = montar()
    with pytest.raises(ErroInstagram):
        await pub.publicar(jpegs, "Legenda")
    assert meta.chamadas == []


async def test_sem_credencial_explica_quais_variaveis_faltam_sem_chamar_a_meta():
    meta = Meta()
    pub = Publicador("", "", None, transporte=httpx.MockTransport(meta))
    with pytest.raises(ErroInstagram) as e:
        await pub.publicar([b"JPEG-1"], "Legenda")
    assert "META_IG_TOKEN" in str(e.value) and meta.chamadas == []


def test_do_ambiente_usa_os_nomes_de_variavel_que_o_backend_ja_usa(monkeypatch):
    from app.feed import instagram
    monkeypatch.setenv("META_IG_TOKEN", TOKEN)
    monkeypatch.setenv("META_IG_USER_ID", IG)
    monkeypatch.setenv("META_PAGINA_ID", PAGINA)
    pub = instagram.do_ambiente()
    assert (pub.token, pub.ig_user_id, pub.pagina_id) == (TOKEN, IG, PAGINA)


# ── medição do post publicado (resultado de 48 h) ──

def _insights(**valores):
    return httpx.Response(200, json={"data": [{"name": k, "values": [{"value": v}]} for k, v in valores.items()]})


async def test_medir_le_as_metricas_de_feed_do_post():
    pub, meta, _ = montar()
    meta.falhas[("GET", "midia1/insights")] = _insights(reach=910, views=1500, likes=40, comments=6, saved=12, shares=9,
                                                       follows=7, profile_visits=33, profile_activity=4)
    r = await pub.medir("midia1")
    assert r == {"reach": 910, "views": 1500, "likes": 40, "comments": 6, "saved": 12, "shares": 9, "follows": 7,
                 "profile_visits": 33, "profile_activity": 4}
    pedido = meta.de("GET", "midia1/insights")[0][2]
    assert "follows" in pedido["metric"] and "profile_visits" in pedido["metric"] and pedido["access_token"] == TOKEN


async def test_medir_aceita_total_value_e_ignora_metrica_sem_numero():
    pub, meta, _ = montar()
    meta.falhas[("GET", "midia1/insights")] = httpx.Response(200, json={"data": [
        {"name": "reach", "total_value": {"value": 300}}, {"name": "shares", "values": [{"value": 2}]}, {"name": "follows", "values": []}]})
    assert await pub.medir("midia1") == {"reach": 300, "shares": 2}


async def test_medir_cai_para_as_metricas_basicas_quando_a_meta_recusa_as_de_feed():
    pub, meta, _ = montar()
    respostas = [httpx.Response(400, json={"error": {"message": "does not support the follows metric for this media product type"}}),
                 _insights(reach=500, shares=3)]

    class Fila:
        def __bool__(self): return True
    original = meta.__call__

    def chamar(req):
        if req.url.path.endswith("midia1/insights"):
            meta.chamadas.append((req.method, "midia1/insights", dict(req.url.params)))
            return respostas.pop(0)
        return original(req)

    pub2 = Publicador(TOKEN, IG, PAGINA, transporte=httpx.MockTransport(chamar))
    assert await pub2.medir("midia1") == {"reach": 500, "shares": 3}
    segundo = meta.de("GET", "midia1/insights")[1][2]
    assert "follows" not in segundo["metric"] and "reach" in segundo["metric"]


async def test_medir_que_falha_levanta_erro_sem_o_token():
    pub, meta, _ = montar()
    meta.falhas[("GET", "midia1/insights")] = httpx.Response(400, json={"error": {"message": f"token {TOKEN} sem permissão"}})
    with pytest.raises(ErroInstagram) as e:
        await pub.medir("midia1")
    assert TOKEN not in str(e.value)
