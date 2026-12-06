"""Automação do blog: o fluxo de um guia, de proposta a publicado (com fakes)."""
from datetime import datetime, timezone

import pytest

from app.blog.fluxo import FluxoBlog
from app.blog.repo import RepoMemoria
from app.blog.tipos import Briefing, Proposta, Rascunho, Video

AGORA = datetime(2026, 12, 5, 15, 0, tzinfo=timezone.utc)
BRIEF = Briefing(palavra_chave="como fazer café coado", intencao="aprender", titulo="Como fazer café coado",
                 perguntas=["Qual a proporção?"], esboco="## Passo a passo")
OK = Rascunho(titulo="Como fazer café coado", handle="como-fazer-cafe-coado", title_tag="Como fazer café coado",
              description_tag="15 g para 250 ml.", resumo_html="<p>Resumo</p>", corpo_html="<p>Use 15 g. Altitude [VERIFICAR]</p><p class=\"cta\">Use o <a href=\"/products/x\">Clássico</a>.</p>",
              tags=["preparo"], produtos=["classico"], alt_imagem="Coado")


def video(id_, rede="instagram"):
    url = f"https://www.youtube.com/watch?v={id_}" if rede == "youtube" else f"https://www.instagram.com/reel/{id_}/"
    return Video(id=f"{rede}:{id_}", rede=rede, id_rede=id_, url=url, legenda="café coado", publicado_em="2026-11-01T12:00:00+00:00",
                 thumbnail_url=f"https://i.ytimg.com/vi/{id_}/maxresdefault.jpg" if rede == "youtube" else None,
                 views=1000, curtidas=10, comentarios=1, saves=5, shares=2, tema="cafe-coado")


class Fakes:
    def __init__(self, rascunhos=None, corpo_loja="<p>Use 15 g.</p>"):
        self.chamadas, self.criados, self.atualizados, self.ajustes, self.youtube = [], [], [], [], []
        self.rascunhos = list(rascunhos or [OK])
        self.corpo_loja = corpo_loja

    # shopify
    async def blog_id(self, handle="blog"): return "gid://shopify/Blog/1"
    async def produtos_por_handle(self, hs): return [{"handle": h, "id": f"gid://shopify/Product/{h}"} for h in hs]
    async def criar_artigo(self, inp): self.criados.append(inp); return {"id": "gid://shopify/Article/77", "handle": "como-fazer-cafe-coado"}
    async def atualizar_artigo(self, id_, inp): self.atualizados.append((id_, inp)); return {"id": id_, "handle": "como-fazer-cafe-coado"}
    async def ler_artigo(self, id_): return {"id": id_, "body": self.corpo_loja, "isPublished": False, "handle": "como-fazer-cafe-coado"}
    # youtube
    async def acrescentar_link(self, vid, url): self.youtube.append(f"{vid} {url}"); return "feito"
    # transcritor / pesquisador / redator
    async def transcrever(self, v): self.chamadas.append(f"transcrever {v.id}"); return f"fala de {v.id}", []
    async def pesquisar(self, g, vs): self.chamadas.append("pesquisar"); return "notas da pesquisa com https://fonte"
    async def briefing(self, g, vs): self.chamadas.append("briefing"); return BRIEF

    async def rascunho(self, g, vs, ajustes):
        self.chamadas.append("rascunho"); self.ajustes.append(list(ajustes))
        return self.rascunhos.pop(0) if len(self.rascunhos) > 1 else self.rascunhos[0]


def montar(f: Fakes, agora=AGORA, shopify=True):
    repo = RepoMemoria()
    fl = FluxoBlog(repo=repo, shopify=f if shopify else None, youtube=f, redator=f, transcritor=f, pesquisador=f,
                   loja="canastra-teste.myshopify.com", dominio="cafecanastra.com", autor="Rafael", agora=lambda: agora)
    return repo, fl


async def ate_revisao(repo, fl):
    await repo.gravar_videos([video("a"), video("b"), video("yt1", "youtube")])
    g = await fl.criar_guia(Proposta(tema="cafe-coado", tipo="novo", videos=["youtube:yt1", "instagram:a", "instagram:b"]))
    await fl.aceitar(g.id)
    await fl.avancar(g.id)
    await fl.aprovar_esboco(g.id)
    await fl.avancar(g.id)
    return g.id


async def test_transcreve_pesquisa_e_para_no_esboco():
    f = Fakes()
    repo, fl = montar(f)
    jaTinha = video("b"); jaTinha.transcricao = "já tinha"
    await repo.gravar_videos([video("a"), jaTinha])
    g = await fl.criar_guia(Proposta(tema="cafe-coado", tipo="novo", videos=["instagram:a", "instagram:b"]))
    assert g.estado == "proposto"
    await fl.aceitar(g.id)
    r = await fl.avancar(g.id)
    assert r.estado == "esboco"
    assert f.chamadas == ["transcrever instagram:a", "pesquisar", "briefing"]
    assert (await fl.guia(g.id)).pesquisa.startswith("notas")


async def test_rascunho_vai_oculto_para_a_loja_no_template_video():
    f = Fakes()
    repo, fl = montar(f)
    gid = await ate_revisao(repo, fl)
    g = await fl.guia(gid)
    assert g.estado == "revisao" and g.artigo_id == "gid://shopify/Article/77"
    assert g.admin_url.endswith("/store/canastra-teste/content/articles/77")
    assert g.artigo_url == "https://cafecanastra.com/blogs/blog/como-fazer-cafe-coado"
    inp = f.criados[0]
    assert inp["isPublished"] is False and inp["templateSuffix"] == "video"
    videos = next(m for m in inp["metafields"] if m["key"] == "videos")["value"]
    assert videos.startswith('["https://www.youtube.com/watch?v=yt1"')
    assert inp["image"]["url"] == "https://i.ytimg.com/vi/yt1/maxresdefault.jpg"
    assert "data-transparencia" not in inp["body"] and "IA" not in inp["body"]


async def test_bloqueio_refaz_uma_vez_e_depois_erro():
    ruim = OK.copiar(corpo_html='<p>Fazenda em Medeiros</p><p class="cta"><a href="/products/x">Clássico</a></p>')
    f = Fakes(rascunhos=[ruim, ruim])
    repo, fl = montar(f)
    await repo.gravar_videos([video("a")])
    g = await fl.criar_guia(Proposta(tema="cafe-coado", tipo="novo", videos=["instagram:a"]))
    await fl.aceitar(g.id); await fl.avancar(g.id); await fl.aprovar_esboco(g.id)
    r = await fl.avancar(g.id)
    assert r.estado == "erro" and f.chamadas.count("rascunho") == 2
    assert "Medeiros" in " ".join(f.ajustes[1]) and f.criados == []


async def test_publicar_recusa_verificar_e_medeiros_na_loja():
    for corpo in ["<p>altitude [VERIFICAR]</p>", "<p>fazenda em Medeiros</p>"]:
        f = Fakes(corpo_loja=corpo)
        repo, fl = montar(f)
        gid = await ate_revisao(repo, fl)
        r = await fl.publicar(gid)
        assert r.ok is False and (await fl.guia(gid)).estado == "revisao"
        assert not any(inp == {"isPublished": True} for _, inp in f.atualizados)


async def test_publicar_e_link_no_youtube_uma_vez():
    f = Fakes()
    repo, fl = montar(f)
    gid = await ate_revisao(repo, fl)
    r = await fl.publicar(gid)
    assert r.ok
    assert f.atualizados[-1] == ("gid://shopify/Article/77", {"isPublished": True})
    g = await fl.guia(gid)
    assert g.estado == "publicado" and g.youtube_ok == ["youtube:yt1"]
    assert f.youtube == ["yt1 https://cafecanastra.com/blogs/blog/como-fazer-cafe-coado"]
    assert (await fl.publicar(gid)).ok is False and len(f.youtube) == 1


async def test_agendar_e_verificar_agendados():
    f = Fakes()
    repo, fl = montar(f)
    gid = await ate_revisao(repo, fl)
    quando = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)
    assert (await fl.agendar(gid, quando)).ok
    assert f.atualizados[-1] == ("gid://shopify/Article/77", {"isPublished": True, "publishDate": quando.isoformat()})
    assert await fl.verificar_agendados() == [] and f.youtube == []
    depois = FluxoBlog(repo=repo, shopify=f, youtube=f, redator=f, transcritor=f, pesquisador=f, loja="canastra-teste.myshopify.com",
                       dominio="cafecanastra.com", autor="Rafael", agora=lambda: datetime(2026, 12, 10, 12, 5, tzinfo=timezone.utc))
    assert await depois.verificar_agendados() == [gid]
    assert (await depois.guia(gid)).estado == "publicado" and len(f.youtube) == 1
    assert (await fl.agendar(gid, datetime(2026, 12, 1, tzinfo=timezone.utc))).ok is False


async def test_ajustar_refaz_e_atualiza_o_mesmo_artigo():
    f = Fakes()
    repo, fl = montar(f)
    gid = await ate_revisao(repo, fl)
    await fl.ajustar(gid, "troque o título")
    assert (await fl.guia(gid)).estado == "redigindo"
    await fl.avancar(gid)
    assert "troque o título" in f.ajustes[-1]
    id_, inp = f.atualizados[-1]
    assert id_ == "gid://shopify/Article/77" and inp["isPublished"] is False and len(f.criados) == 1


async def test_descartar_e_sem_shopify():
    f = Fakes()
    repo, fl = montar(f)
    gid = await ate_revisao(repo, fl)
    assert (await fl.descartar(gid)).ok
    assert (await fl.publicar(gid)).ok is False
    f2 = Fakes()
    repo2, fl2 = montar(f2, shopify=False)
    await repo2.gravar_videos([video("a")])
    g = await fl2.criar_guia(Proposta(tema="cafe-coado", tipo="novo", videos=["instagram:a"]))
    await fl2.aceitar(g.id); await fl2.avancar(g.id); await fl2.aprovar_esboco(g.id)
    r = await fl2.avancar(g.id)
    assert r.estado == "erro" and "SHOPIFY" in r.erro


async def test_id_curto_e_unico():
    repo, fl = montar(Fakes())
    a = await fl.criar_guia(Proposta(tema="cafe-coado", tipo="novo", videos=[]))
    b = await fl.criar_guia(Proposta(tema="cafe-coado", tipo="novo", videos=[]))
    assert a.id != b.id and len(f"blog:descartar:{a.id}") <= 256 and len(a.id) <= 40


async def test_endereco_ocupado_na_loja_ganha_sufixo():
    # 1º teste real (06/12/2026): "articleCreate: article.handle Handle has already been taken".
    from app.blog.shopify import ErroShopify

    class Ocupado(Fakes):
        def __init__(self):
            super().__init__()
            self.tentativas = []

        async def criar_artigo(self, inp):
            self.tentativas.append(inp["handle"])
            if len(self.tentativas) < 3:
                raise ErroShopify("articleCreate: article.handle Handle has already been taken")
            return await super().criar_artigo(inp)

    f = Ocupado()
    repo, fl = montar(f)
    gid = await ate_revisao(repo, fl)
    assert f.tentativas == ["como-fazer-cafe-coado", "como-fazer-cafe-coado-2", "como-fazer-cafe-coado-3"]
    g = await fl.guia(gid)
    assert g.estado == "revisao" and g.rascunho.handle == "como-fazer-cafe-coado-3"
