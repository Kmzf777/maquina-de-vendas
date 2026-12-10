"""Automação do blog — decisões do Rafael de 06/12/2026:
- sem programação fixa;
- cada vídeo é AVALIADO antes de servir para guia: vídeo de afiliado, só segurando o produto ou promoção não vira guia;
- trilha "em alta": notícias e tendências, só o que é do mundo do café;
- receita entra quando o blog passa 3 dias sem post publicado.
"""
from datetime import datetime, timedelta, timezone

from app.blog.avaliacao import MIN_VALOR, aplicar_avaliacoes, precisa_avaliar, serve_para_blog
from app.blog.em_alta import Candidato, filtrar_em_alta, precisa_em_alta
from app.blog.fluxo import FluxoBlog
from app.blog.receitas import RECEITAS_CLASSICAS, escolher_receita, precisa_receita
from app.blog.repo import RepoMemoria
from app.blog.selecao import propor_guias
from app.blog.shopify import entrada_artigo
from app.blog.tipos import Guia, Proposta, Rascunho, Video
from app.blog.whatsapp import msg_proposta

AGORA = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)


def video(id_, **kw) -> Video:
    base = dict(id=id_, rede="instagram", id_rede=id_, url=f"https://www.instagram.com/reel/{id_}/", legenda="café coado",
                publicado_em="2026-11-01T12:00:00+00:00", views=1000, curtidas=50, comentarios=5, saves=10, shares=5,
                tema="cafe-coado", tipo_conteudo="educativo", valor_blog=8)
    base.update(kw)
    return Video(**base)


def guia(**kw) -> Guia:
    base = dict(id="g1", tema="cafe-coado", tipo="novo", estado="publicado", videos=[], criado_em="2026-11-10T10:00:00+00:00",
                atualizado_em="2026-11-10T10:00:00+00:00", publicado_em="2026-11-15T10:00:00+00:00")
    base.update(kw)
    return Guia(**base)


# ── avaliação dos vídeos ──

def test_so_conteudo_de_valor_serve_para_guia():
    assert serve_para_blog(video("a"))
    assert serve_para_blog(video("b", tipo_conteudo="fazenda", valor_blog=MIN_VALOR))
    assert not serve_para_blog(video("c", tipo_conteudo="produto", valor_blog=9))      # só segurando o produto
    assert not serve_para_blog(video("d", tipo_conteudo="afiliado", valor_blog=9))
    assert not serve_para_blog(video("e", tipo_conteudo="promocao", valor_blog=9))
    assert not serve_para_blog(video("f", tipo_conteudo="dica", valor_blog=MIN_VALOR - 1))  # dica fraca
    assert not serve_para_blog(video("g", tipo_conteudo=None, valor_blog=None))          # ainda não avaliado


def test_selecao_ignora_video_sem_valor():
    bons = [video("a", views=5000), video("b", views=4000), video("c", views=3000)]
    afiliados = [video(f"x{i}", views=90000, tipo_conteudo="afiliado") for i in range(3)]
    p = propor_guias([*bons, *afiliados], [], AGORA)
    assert len(p) == 1 and set(p[0].videos) == {"a", "b", "c"}
    assert propor_guias([*bons[:2], *afiliados], [], AGORA) == []  # 2 bons + 3 afiliados não fecham um guia


def test_avalia_so_quem_ainda_nao_foi_avaliado():
    vs = [video("a"), video("b", tipo_conteudo=None, valor_blog=None)]
    assert [v.id for v in precisa_avaliar(vs)] == ["b"]
    novos = aplicar_avaliacoes(vs, {"b": {"tipo": "produto", "valor": 3, "motivo": "só mostra o pacote"}, "zzz": {"tipo": "dica", "valor": 9}})
    b = next(v for v in novos if v.id == "b")
    assert (b.tipo_conteudo, b.valor_blog, b.avaliacao) == ("produto", 3, "só mostra o pacote")
    assert [v.id for v in novos] == ["b"]  # só devolve o que mudou
    # Tipo fora da lista vira "outro" (não serve), valor fora de 0-10 é cortado.
    n = aplicar_avaliacoes([video("c", tipo_conteudo=None, valor_blog=None)], {"c": {"tipo": "meme", "valor": 42}})
    assert (n[0].tipo_conteudo, n[0].valor_blog) == ("outro", 10)


# ── em alta ──

def cand(assunto, **kw) -> Candidato:
    base = dict(assunto=assunto, resumo="r", categoria="safra-clima", relevancia=8, fontes=["https://g1.globo.com/x"], concorrente=False)
    base.update(kw)
    return Candidato(**base)


def test_filtro_do_mundo_do_cafe():
    cs = [
        cand("Geada atinge lavouras do Sul de Minas"),
        cand("Café faz bem ao coração, diz estudo", categoria="saude"),        # alegação de saúde: fora
        cand("Eleição municipal", categoria="outro", relevancia=9),             # não é café: fora
        cand("Nova cafeteria em SP", categoria="cafeterias-tendencias", relevancia=5),  # pouco relevante
        cand("Preço da saca bate recorde", categoria="mercado", fontes=[]),     # sem fonte: fora
        cand("Geada atinge lavouras do Sul de Minas"),                          # repetido
    ]
    f = filtrar_em_alta(cs, ja_cobertos=["Semana Internacional do Café"])
    assert [c.assunto for c in f] == ["Geada atinge lavouras do Sul de Minas"]
    assert filtrar_em_alta([cand("Semana Internacional do Café abre em BH", categoria="eventos-concursos")],
                           ja_cobertos=["semana internacional do café"]) == []


def test_em_alta_no_maximo_uma_proposta_por_semana():
    assert precisa_em_alta([], AGORA)
    recente = guia(id="e1", tema="em-alta", tipo="em_alta", estado="descartado", criado_em="2026-12-03T10:00:00+00:00")
    assert not precisa_em_alta([recente], AGORA)
    antigo = recente.copiar(criado_em="2026-11-20T10:00:00+00:00")
    assert precisa_em_alta([antigo], AGORA)


# ── receitas ──

def test_receita_quando_o_blog_passa_3_dias_sem_post():
    pub = lambda dias: guia(publicado_em=(AGORA - timedelta(days=dias)).isoformat())  # noqa: E731
    assert not precisa_receita([pub(2)], AGORA)
    assert precisa_receita([pub(4)], AGORA)
    assert precisa_receita([], AGORA)  # blog vazio também
    # Algo já a caminho (esboço, revisão, agendado) segura a receita.
    assert not precisa_receita([pub(5), guia(id="g2", estado="revisao", publicado_em=None, atualizado_em=(AGORA - timedelta(days=1)).isoformat())], AGORA)
    assert not precisa_receita([pub(5), guia(id="g3", estado="agendado", publicado_em=None)], AGORA)
    # Uma receita proposta há menos de 3 dias (mesmo descartada) não repete.
    r = guia(id="r1", tema="receitas", tipo="receita", estado="descartado", publicado_em=None, criado_em=(AGORA - timedelta(days=1)).isoformat())
    assert not precisa_receita([pub(5), r], AGORA)


def test_receita_de_video_primeiro_depois_classica():
    vr = video("rv", tema="receitas", tipo_conteudo="receita", legenda="Affogato com o Canastra Clássico")
    p = escolher_receita([vr, video("a")], [])
    assert p.tipo == "receita" and p.videos == ["rv"] and "Affogato" in p.assunto
    usada = guia(id="r1", tema="receitas", tipo="receita", videos=["rv"], assunto="Affogato")
    p2 = escolher_receita([vr], [usada])
    assert p2.videos == [] and p2.assunto in RECEITAS_CLASSICAS
    feitas = [guia(id=f"r{i}", tema="receitas", tipo="receita", assunto=a) for i, a in enumerate(RECEITAS_CLASSICAS)]
    assert escolher_receita([], feitas) is None  # acabou o cardápio


# ── fluxo e mensagens das trilhas novas ──

class Fakes:
    def __init__(self):
        self.criados, self.chamadas = [], []

    async def blog_id(self, handle="blog"): return "gid://shopify/Blog/1"
    async def produtos_por_handle(self, hs): return []
    async def criar_artigo(self, inp): self.criados.append(inp); return {"id": "gid://shopify/Article/9", "handle": "geada"}
    async def atualizar_artigo(self, i, inp): return {"id": i, "handle": "geada"}
    async def ler_artigo(self, i): return {"id": i, "body": "<p>ok</p>", "isPublished": False, "handle": "geada"}
    async def transcrever(self, v): self.chamadas.append("transcrever"); return "", []
    async def pesquisar(self, g, vs): self.chamadas.append(f"pesquisar {g.tipo} {g.assunto}"); return "notas"
    async def briefing(self, g, vs):
        from app.blog.tipos import Briefing
        return Briefing(palavra_chave="geada café", intencao="saber", titulo="Geada no café", perguntas=["?"], esboco="## O que houve")
    async def rascunho(self, g, vs, aj):
        return Rascunho(titulo="Geada no café", handle="geada", title_tag="Geada no café", description_tag="d",
                        resumo_html="<p>r</p>", corpo_html='<p>Segundo o g1, a geada atingiu lavouras.</p><p class="cta">Prove o <a href="/products/x">Clássico</a>.</p>', tags=["em-alta"], produtos=[], alt_imagem="")


async def test_em_alta_sem_video_passa_pelo_fluxo_e_vai_no_template_padrao():
    f = Fakes()
    repo = RepoMemoria()
    fl = FluxoBlog(repo=repo, shopify=f, youtube=None, redator=f, transcritor=f, pesquisador=f, loja="x.myshopify.com",
                   dominio="cafecanastra.com", autor="Rafael", agora=lambda: AGORA)
    g = await fl.criar_guia(Proposta(tema="em-alta", tipo="em_alta", videos=[], assunto="Geada atinge lavouras do Sul de Minas",
                                     fontes=["https://g1.globo.com/x"]))
    assert g.assunto.startswith("Geada") and g.fontes == ["https://g1.globo.com/x"]
    await fl.aceitar(g.id)
    await fl.avancar(g.id)
    await fl.aprovar_esboco(g.id)
    r = await fl.avancar(g.id)
    assert r.estado == "revisao"
    assert "transcrever" not in f.chamadas and f.chamadas[0] == "pesquisar em_alta Geada atinge lavouras do Sul de Minas"
    inp = f.criados[0]
    assert inp["templateSuffix"] == "" and not any(m["key"] == "videos" for m in inp["metafields"])
    assert inp["isPublished"] is False


def test_entrada_sem_video_usa_template_padrao():
    r = Rascunho(titulo="t", handle="h", title_tag="t", description_tag="d", resumo_html="", corpo_html="<p>c</p>", tags=[], produtos=[], alt_imagem="")
    e = entrada_artigo(blog_id=None, rascunho=r, corpo="c", autor="Rafael", videos=[], produtos_ids=[])
    assert e["templateSuffix"] == "" and not any(m["key"] == "videos" for m in e["metafields"])


def test_mensagens_das_trilhas():
    e = guia(id="e1", tema="em-alta", tipo="em_alta", estado="proposto", assunto="Geada atinge lavouras", fontes=["https://g1.globo.com/x"])
    corpo, botoes = msg_proposta(e, [])
    assert "Em alta" in corpo and "Geada atinge lavouras" in corpo and "https://g1.globo.com/x" in corpo
    assert len(botoes) == 2
    r = guia(id="r1", tema="receitas", tipo="receita", estado="proposto", assunto="Affogato")
    corpo, _ = msg_proposta(r, [])
    assert "Receita" in corpo and "Affogato" in corpo and "3 dias" in corpo


# ── links das fontes ──

import httpx  # noqa: E402
import respx  # noqa: E402

from app.blog.agente import resolver_links  # noqa: E402


@respx.mock
async def test_link_de_redirecionamento_do_google_vira_o_endereco_real():
    tmp = "https://vertexaisearch.cloud.google.com/grounding-api-redirect/ABC"
    respx.get(tmp).mock(return_value=httpx.Response(302, headers={"Location": "https://www.noticiasagricolas.com.br/cafe/123"}))
    respx.get("https://www.noticiasagricolas.com.br/cafe/123").mock(return_value=httpx.Response(200))
    respx.get("https://vertexaisearch.cloud.google.com/grounding-api-redirect/MORTO").mock(return_value=httpx.Response(404))
    r = await resolver_links([tmp, "https://jornal.usp.br/x", "https://vertexaisearch.cloud.google.com/grounding-api-redirect/MORTO"])
    # O redirecionamento vira o site; link normal fica; redirecionamento que não resolve sai (link morto no blog, nunca).
    assert r == ["https://www.noticiasagricolas.com.br/cafe/123", "https://jornal.usp.br/x"]


# ── em alta: concorrente fora, agro e famosos dentro (Rafael, 06/12/2026) ──

def test_em_alta_barra_noticia_de_concorrente():
    c = cand("Microlote paulista supera 91 pontos no Concurso Estadual de SP", categoria="eventos-concursos", concorrente=True)
    assert filtrar_em_alta([c], []) == []
    assert filtrar_em_alta([c.__class__(**{**c.__dict__, "concorrente": False})], []) != []


def test_em_alta_aceita_agro_e_famosos_ligados_ao_cafe():
    agro = cand("Guerra no Oriente Médio encarece fertilizante e pressiona o café", categoria="macro-agro")
    famoso = cand("Cantor posta foto tomando café coado no sítio", categoria="cultura-pop")
    assert [c.assunto for c in filtrar_em_alta([agro, famoso], [])] == [agro.assunto, famoso.assunto]


# ── estilo: texto com cara de gente, sem vício de IA ──

def test_vicios_de_texto_de_ia_sao_barrados():
    from app.blog.regras import problemas_do_texto
    for t in ["No mundo do café, tudo começa na lavoura.", "Vale ressaltar que a torra importa.", "É importante destacar o processo.",
              "Mergulhe nessa jornada de sabores.", "Desvende os segredos do café.", "Neste artigo, vamos falar de moagem.",
              "Em suma, o café coado é simples.", "Uma experiência sensorial única.", "O café não é apenas uma bebida, é um ritual."]:
        assert "estilo" in [p.tipo for p in problemas_do_texto(f"<p>{t}</p>")], t
    for t in ["A gente colhe em junho, quando o fruto está maduro.", "Moa na hora: faz diferença.", "Fica bom com leite também."]:
        assert "estilo" not in [p.tipo for p in problemas_do_texto(f"<p>{t}</p>")], t


def test_prompts_pedem_tom_de_gente():
    from app.blog import agente
    for modelo in (agente.MODELO_EM_ALTA, agente.MODELO_RECEITA):
        assert "Em resumo" not in modelo  # em alta e receita sem cara de revista
    assert "conversa" in agente.TOM.lower() and "no mundo do café" in agente.TOM.lower()


# ── ajustes de 06/12/2026 depois de ler os exemplos ──

def test_nunca_dar_palco_a_concorrente():
    from app.blog.regras import problemas_do_texto
    for h in ['<li><a href="https://cafeorfeu.com.br/blogs/news/cold-brew">Café Orfeu</a></li>',
              '<li><a href="https://reidocafe.com.br/x">fonte</a></li>',
              '<p>Segundo o Rei do Café, a moagem é grossa.</p>',
              '<li>Unique Cafés (https://uniquecafes.com.br/como-fazer-cold-brew/)</li>',
              '<p>Como faz a Rua do Café.</p>', '<p>No blog da Moka Clube…</p>', '<p>O Café Pilão é…</p>']:
        assert "concorrente" in [p.tipo for p in problemas_do_texto(h)], h
    for h in ['<li><a href="https://jornal.usp.br/x">USP</a></li>', '<p>Segundo a Conab e a Embrapa Café…</p>',
              '<p>A SCA e a BSCA classificam…</p>', '<p>Na nossa fazenda em Pratinha…</p>']:
        assert "concorrente" not in [p.tipo for p in problemas_do_texto(h)], h


def test_mais_vicios_de_ia():
    from app.blog.regras import problemas_do_texto
    for t in ["A verdade nua e crua é que…", "O resultado não é apenas força ou amargor.", "Café de verdade precisa de espécie nobre.",
              "Um sabor inigualável.", "Uma explosão de sabores."]:
        assert "estilo" in [p.tipo for p in problemas_do_texto(f"<p>{t}</p>")], t


def test_mensagem_dos_botoes_diz_o_tipo_certo():
    from app.blog.tipos import Rascunho
    r = Rascunho(titulo="T", handle="t", title_tag="t", description_tag="d", resumo_html="", corpo_html="<p>x</p>", tags=[], produtos=[], alt_imagem="")
    base = dict(estado="revisao", criado_em="", atualizado_em="", rascunho=r, admin_url="https://a", artigo_url="https://b", videos=[])
    from app.blog.tipos import Guia
    assert "Guia salvo" in msg_revisao_texto(Guia(id="1", tema="cafe-coado", tipo="novo", **base))
    assert "Post salvo" in msg_revisao_texto(Guia(id="2", tema="em-alta", tipo="em_alta", **base))
    assert "Receita salva" in msg_revisao_texto(Guia(id="3", tema="receitas", tipo="receita", **base))


def msg_revisao_texto(g):
    from app.blog.whatsapp import msg_revisao
    return msg_revisao(g)[0]


def test_proposta_mostra_no_maximo_duas_fontes():
    e = guia(id="e1", tema="em-alta", tipo="em_alta", estado="proposto", assunto="Geada",
             fontes=["https://a.com/1", "https://b.com/2", "https://c.com/3"])
    corpo, _ = msg_proposta(e, [])
    assert "https://a.com/1" in corpo and "https://b.com/2" in corpo and "https://c.com/3" not in corpo


def test_prompt_de_extracao_pede_fonte_do_proprio_assunto():
    from app.blog.em_alta import PROMPT_EXTRAIR
    assert "só as fontes que tratam desse assunto" in PROMPT_EXTRAIR
