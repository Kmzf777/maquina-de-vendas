"""Automação do blog — decisões do Rafael de 10/12/2026:
- o robô ASSISTE cada vídeo (o Gemini recebe o vídeo inteiro: vê a imagem e ouve a fala), não só lê a legenda;
- separa curiosidade (ensina algo) de venda (produto na mão, afiliado, promoção);
- vídeo de curiosidade vira um post SÓ DELE, que explica o assunto e mostra o vídeo como referência (ex.: o Reel da
  válvula desgaseificadora); os guias de 3+ vídeos continuam;
- vídeo novo vira proposta na hora (na coleta do dia); o acervo antigo sai um por dia, e só se não há proposta parada;
- outro vídeo sobre o MESMO assunto de um post de vídeo publicado vira proposta de atualizar aquele post.
E as correções da finalização: a coleta não apaga mais a avaliação, esboço parado há mais de 3 dias não trava a
receita e o texto não pode copiar frases das páginas que o robô leu na pesquisa (Lei 9.610/98).
"""
from datetime import datetime, timedelta, timezone

from app.blog import janela
from app.blog.agente import MODELO_VIDEO, _cabecalho, _modelo, fontes_dos_videos
from app.blog.avaliacao import aplicar_leitura, categoria, herdar_avaliacao, para_assistir
from app.blog.coleta import mesclar_videos
from app.blog.fluxo import FluxoBlog
from app.blog.receitas import precisa_receita
from app.blog.regras import trechos_copiados
from app.blog.repo import RepoMemoria
from app.blog.selecao import propor_posts_de_video
from app.blog.tipos import Briefing, Guia, Proposta, Rascunho, Video
from app.blog.whatsapp import msg_aceito, msg_proposta, nome_do_post

AGORA = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)
VALVULA = "Esse buraquinho no pacote de café não é pra cheirar! Ele se chama válvula desgaseificadora."


def video(id_, **kw) -> Video:
    base = dict(id=f"instagram:{id_}", rede="instagram", id_rede=id_, url=f"https://www.instagram.com/reel/{id_}/",
                legenda=f"legenda {id_}", publicado_em=(AGORA - timedelta(days=1)).isoformat(), views=1000, curtidas=50,
                comentarios=5, saves=10, shares=5, tema="torra", tipo_conteudo="educativo", valor_blog=8,
                assunto=f"assunto{id_}", leitura=f"o que aparece em {id_}")
    base.update(kw)
    return Video(**base)


def guia(**kw) -> Guia:
    base = dict(id="g1", tema="torra", tipo="video", estado="publicado", videos=[], criado_em="2026-11-10T10:00:00+00:00",
                atualizado_em="2026-11-10T10:00:00+00:00", publicado_em="2026-11-15T10:00:00+00:00")
    base.update(kw)
    return Guia(**base)


# ── assistir o vídeo ──

def test_curiosidade_ou_venda():
    assert categoria(video("a", tipo_conteudo="educativo")) == "curiosidade"
    assert categoria(video("b", tipo_conteudo="dica")) == "curiosidade"
    for t in ("produto", "afiliado", "promocao"):
        assert categoria(video("c", tipo_conteudo=t)) == "venda"
    assert categoria(video("d", tipo_conteudo="humor")) == "outro"
    assert categoria(video("e", tipo_conteudo=None)) is None


def test_leitura_do_video_grava_tipo_assunto_o_que_aparece_e_a_fala():
    v = video("v", tipo_conteudo=None, valor_blog=None, assunto=None, leitura=None, legenda=VALVULA)
    d = {"tipo": "educativo", "valor": 9, "motivo": "explica a válvula", "assunto": "Para que serve a válvula do pacote de café",
         "leitura": "Mão aperta o pacote e a válvula solta o ar; close no furinho.",
         "fala": [{"ini": 0, "texto": "Esse buraquinho não é pra cheirar."}, {"ini": 4.5, "texto": "É a válvula desgaseificadora."}]}
    n = aplicar_leitura(v, d)
    assert (n.tipo_conteudo, n.valor_blog, n.avaliacao) == ("educativo", 9, "explica a válvula")
    assert n.assunto.startswith("Para que serve a válvula") and "furinho" in n.leitura
    assert n.transcricao == "Esse buraquinho não é pra cheirar. É a válvula desgaseificadora."
    assert n.segmentos[1] == {"ini": 4.5, "texto": "É a válvula desgaseificadora."}
    # Transcrição que já existe (Whisper) fica; tipo desconhecido vira "outro"; nota fica em 0-10.
    w = aplicar_leitura(v.copiar(transcricao="fala do whisper", segmentos=[{"ini": 0, "texto": "x"}]), {**d, "tipo": "meme", "valor": 42})
    assert w.transcricao == "fala do whisper" and (w.tipo_conteudo, w.valor_blog) == ("outro", 10)


def test_assiste_um_por_conteudo_inclusive_o_acervo_ja_avaliado_pela_legenda():
    ja_lido = video("a")
    so_legenda = video("b", leitura=None)  # avaliado antes, só pela legenda: também é assistido (uma vez)
    novo = video("c", tipo_conteudo=None, valor_blog=None, leitura=None, assunto=None, legenda=VALVULA)
    tk = video("c-tk", id="tiktok:c", rede="tiktok", url="https://www.tiktok.com/@x/video/1", tipo_conteudo=None,
               valor_blog=None, leitura=None, assunto=None, legenda=VALVULA, duracao_s=None)
    ids = {v.id for v in para_assistir([ja_lido, so_legenda, novo])}
    assert ids == {"instagram:b", "instagram:c"}
    # O mesmo vídeo no IG e no TikTok é assistido uma vez; o irmão herda leitura e assunto.
    lido = aplicar_leitura(novo, {"tipo": "dica", "valor": 8, "motivo": "m", "assunto": "Válvula", "leitura": "close", "fala": []})
    herdados = herdar_avaliacao([lido, tk])
    assert [(h.id, h.assunto, h.leitura, h.tipo_conteudo) for h in herdados] == [("tiktok:c", "Válvula", "close", "dica")]


# ── post de um vídeo só ──

def test_video_de_curiosidade_vira_post_so_dele():
    valvula = video("valv", legenda=VALVULA, assunto="Para que serve a válvula do pacote de café")
    venda = video("promo", tipo_conteudo="promocao", valor_blog=1)
    fraco = video("fraco", tipo_conteudo="dica", valor_blog=4)
    ps = propor_posts_de_video([valvula, venda, fraco], [], AGORA)
    assert len(ps) == 1
    p = ps[0]
    assert (p.tipo, p.videos, p.assunto, p.tema) == ("video", ["instagram:valv"], "Para que serve a válvula do pacote de café", "torra")


def test_videos_novos_todos_na_hora_acervo_um_por_dia():
    novos = [video(f"n{i}") for i in range(3)]
    velhos = [video(f"v{i}", publicado_em="2026-10-01T12:00:00+00:00", views=1000 * (i + 1)) for i in range(3)]
    ps = propor_posts_de_video([*novos, *velhos], [], AGORA)
    assert {p.videos[0] for p in ps} == {"instagram:n0", "instagram:n1", "instagram:n2", "instagram:v2"}  # acervo: o melhor
    # Com uma proposta de acervo parada (proposto), o acervo espera; vídeo novo não espera.
    parada = guia(id="p1", estado="proposto", videos=["instagram:v2"], publicado_em=None)
    ps2 = propor_posts_de_video([*novos, *velhos], [parada], AGORA)
    assert {p.videos[0] for p in ps2} == {"instagram:n0", "instagram:n1", "instagram:n2"}


def test_video_ja_proposto_nao_volta_e_o_irmao_em_outra_rede_tambem_nao():
    v = video("a", legenda=VALVULA)
    tk = video("a-tk", id="tiktok:a", rede="tiktok", url="https://www.tiktok.com/@x/video/2", legenda=VALVULA, duracao_s=None)
    recusado = guia(estado="descartado", videos=["instagram:a"], publicado_em=None)
    assert propor_posts_de_video([v, tk], [recusado], AGORA) == []
    ps = propor_posts_de_video([v, tk], [], AGORA)
    assert len(ps) == 1  # um conteúdo, um post


def test_mesmo_assunto_de_post_publicado_vira_atualizacao():
    pub = guia(id="valv-1", assunto="Para que serve a válvula do pacote de café", videos=["instagram:velho"])
    outro = video("novo", assunto="A válvula do pacote de café serve para quê")
    ps = propor_posts_de_video([video("velho", publicado_em="2026-11-01T12:00:00+00:00"), outro], [pub], AGORA)
    assert len(ps) == 1 and (ps[0].tipo, ps[0].guia_id, ps[0].videos) == ("atualizacao", "valv-1", ["instagram:novo"])
    # Post do mesmo assunto ainda a caminho: espera.
    andando = pub.copiar(estado="esboco", publicado_em=None)
    assert propor_posts_de_video([outro], [andando], AGORA) == []


def test_video_de_receita_vira_post_de_receita():
    r = video("rec", tipo_conteudo="receita", tema="receitas", assunto="Affogato com café coado")
    ps = propor_posts_de_video([r], [], AGORA)
    assert [(p.tipo, p.tema, p.videos, p.assunto) for p in ps] == [("receita", "receitas", ["instagram:rec"], "Affogato com café coado")]


def test_mensagens_do_post_de_video():
    g = guia(id="torra-1", tipo="video", estado="proposto", assunto="Para que serve a válvula do pacote de café",
             videos=["instagram:valv"], publicado_em=None)
    corpo, botoes = msg_proposta(g, [("https://www.instagram.com/reel/valv/", "instagram", 2350)])
    assert "🎬" in corpo and "válvula" in corpo and "https://www.instagram.com/reel/valv/" in corpo and "2350" in corpo
    assert [b[1] for b in botoes] == ["Fazer post", "Agora não"]
    assert nome_do_post(g) == "o post do vídeo “Para que serve a válvula do pacote de café”"
    assert "1 vídeos" not in msg_aceito(g) and "vídeo" in msg_aceito(g)


def test_prompt_do_post_de_video_explica_e_referencia_o_video():
    g = guia(id="torra-1", tipo="video", estado="pesquisando", assunto="Para que serve a válvula do pacote de café", publicado_em=None)
    assert _modelo(g) is MODELO_VIDEO
    assert "vídeo" in MODELO_VIDEO and 'class="cta"' in MODELO_VIDEO and "link" in MODELO_VIDEO
    assert "válvula" in _cabecalho(g) and "UM vídeo" in _cabecalho(g)
    v = video("valv", leitura="Close na válvula; a mão aperta o pacote e sai o ar.")
    assert "O que aparece no vídeo" in fontes_dos_videos([v]) and "aperta o pacote" in fontes_dos_videos([v])
    # Atualização de um post de vídeo segue o modelo do post de vídeo.
    assert _modelo(g.copiar(tipo="atualizacao")) is MODELO_VIDEO


class Fakes:
    def __init__(self, rascunhos=None, lidas=None):
        self.criados, self.chamadas, self.ajustes = [], [], []
        self.rascunhos = list(rascunhos or [])
        self.lidas = lidas or []

    async def blog_id(self, handle="blog"): return "gid://shopify/Blog/1"
    async def produtos_por_handle(self, hs): return []
    async def criar_artigo(self, inp): self.criados.append(inp); return {"id": "gid://shopify/Article/5", "handle": inp["handle"]}
    async def atualizar_artigo(self, i, inp): return {"id": i, "handle": "valvula"}
    async def ler_artigo(self, i): return {"id": i, "body": "<p>ok</p>", "isPublished": False, "handle": "valvula"}
    async def transcrever(self, v): self.chamadas.append("transcrever"); return "fala", []
    async def pesquisar(self, g, vs): self.chamadas.append(f"pesquisar {g.tipo} {g.assunto}"); return "notas"
    def textos_lidos(self, guia_id): return self.lidas

    async def briefing(self, g, vs):
        return Briefing(palavra_chave="válvula do pacote de café", intencao="saber", titulo="Válvula do pacote", perguntas=["?"], esboco="## O que é")

    async def rascunho(self, g, vs, aj):
        self.ajustes.append(list(aj))
        if self.rascunhos:
            return self.rascunhos.pop(0) if len(self.rascunhos) > 1 else self.rascunhos[0]
        return rascunho('<p>No <a href="https://www.instagram.com/reel/valv/">nosso vídeo</a> a gente aperta o pacote.</p>')


def rascunho(corpo: str) -> Rascunho:
    return Rascunho(titulo="Válvula do pacote", handle="valvula", title_tag="Válvula do pacote de café", description_tag="d",
                    resumo_html="<p>r</p>", corpo_html=corpo + '<p class="cta">Prove o <a href="/products/classico">Clássico</a>.</p>',
                    tags=[], produtos=[], alt_imagem="")


def montar(f: Fakes):
    repo = RepoMemoria()
    fl = FluxoBlog(repo=repo, shopify=f, youtube=None, redator=f, transcritor=f, pesquisador=f, loja="x.myshopify.com",
                   dominio="cafecanastra.com", autor="Rafael", agora=lambda: AGORA)
    return repo, fl


async def test_post_de_video_usa_a_fala_que_o_gemini_ouviu_e_mostra_o_video():
    f = Fakes()
    repo, fl = montar(f)
    await repo.gravar_videos([video("valv", transcricao="Esse buraquinho não é pra cheirar.", segmentos=[{"ini": 0, "texto": "x"}])])
    g = await fl.criar_guia(Proposta(tema="torra", tipo="video", videos=["instagram:valv"], assunto="Para que serve a válvula do pacote de café"))
    await fl.aceitar(g.id)
    await fl.avancar(g.id)
    await fl.aprovar_esboco(g.id)
    r = await fl.avancar(g.id)
    assert r.estado == "revisao"
    assert "transcrever" not in f.chamadas and f.chamadas[0] == "pesquisar video Para que serve a válvula do pacote de café"
    inp = f.criados[0]
    assert inp["templateSuffix"] == "video" and inp["isPublished"] is False
    vids = next(m for m in inp["metafields"] if m["key"] == "videos")
    assert "instagram.com/reel/valv" in vids["value"]


# ── finalização ──

def test_coleta_nao_apaga_a_avaliacao_nem_a_leitura():
    velho = video("a", tipo_conteudo="educativo", valor_blog=9, avaliacao="explica", assunto="Válvula", leitura="close")
    novo_da_api = Video(id="instagram:a", rede="instagram", id_rede="a", url="https://www.instagram.com/reel/a/", legenda="x", views=5000)
    m = mesclar_videos([velho], [novo_da_api])[0]
    assert (m.tipo_conteudo, m.valor_blog, m.avaliacao, m.assunto, m.leitura) == ("educativo", 9, "explica", "Válvula", "close")
    assert m.views == 5000  # métrica nova vale


def test_esboco_parado_ha_mais_de_3_dias_nao_trava_a_receita():
    pub = guia(id="p", tipo="novo", publicado_em=(AGORA - timedelta(days=4)).isoformat())
    parado = guia(id="e", tipo="em_alta", estado="esboco", publicado_em=None, atualizado_em=(AGORA - timedelta(days=4)).isoformat())
    recente = parado.copiar(atualizado_em=(AGORA - timedelta(days=1)).isoformat())
    assert precisa_receita([pub, parado], AGORA)
    assert not precisa_receita([pub, recente], AGORA)
    # Etapa automática (o robô trabalhando) e agendado seguram sempre.
    assert not precisa_receita([pub, parado.copiar(estado="redigindo")], AGORA)
    assert not precisa_receita([pub, parado.copiar(estado="agendado")], AGORA)


FONTE = ("A válvula desgaseificadora é um dispositivo unidirecional instalado nas embalagens de café torrado que permite a "
         "saída do dióxido de carbono liberado após a torra sem permitir a entrada de oxigênio do ambiente externo.")


def test_detecta_frase_copiada_da_pagina_lida():
    copiado = "<p>Na prática, " + FONTE[:150] + " e por isso o pacote estufa.</p>"
    achados = trechos_copiados(copiado, [("https://exemplo.org/valvula", FONTE)])
    assert achados and "exemplo.org/valvula" in achados[0]
    proprio = "<p>A válvula deixa o gás da torra sair e não deixa o ar entrar. Por isso o café não perde o sabor tão rápido.</p>"
    assert trechos_copiados(proprio, [("https://exemplo.org/valvula", FONTE)]) == []
    # Citação curta entre aspas, com fonte, pode (citação é permitida pela lei).
    citacao = '<p>Como diz a Embrapa, "a válvula permite a saída do dióxido de carbono".</p>'
    assert trechos_copiados(citacao, [("https://exemplo.org/valvula", FONTE)]) == []


async def test_texto_que_copia_a_fonte_e_refeito_e_se_insistir_para():
    copiado = rascunho("<p>" + FONTE + "</p>")
    f = Fakes(rascunhos=[copiado, rascunho("<p>A válvula deixa o gás sair e segura o ar fora.</p>")], lidas=[("https://exemplo.org/valvula", FONTE)])
    repo, fl = montar(f)
    await repo.gravar_videos([video("valv", transcricao="fala")])
    g = await fl.criar_guia(Proposta(tema="torra", tipo="video", videos=["instagram:valv"], assunto="Válvula"))
    await fl.aceitar(g.id)
    await fl.avancar(g.id)
    await fl.aprovar_esboco(g.id)
    r = await fl.avancar(g.id)
    assert r.estado == "revisao" and len(f.ajustes) == 2 and "copia" in f.ajustes[1][-1]

    f2 = Fakes(rascunhos=[copiado], lidas=[("https://exemplo.org/valvula", FONTE)])
    repo2, fl2 = montar(f2)
    await repo2.gravar_videos([video("valv", transcricao="fala")])
    g2 = await fl2.criar_guia(Proposta(tema="torra", tipo="video", videos=["instagram:valv"], assunto="Válvula"))
    await fl2.aceitar(g2.id)
    await fl2.avancar(g2.id)
    await fl2.aprovar_esboco(g2.id)
    r2 = await fl2.avancar(g2.id)
    assert r2.estado == "erro" and "copia" in r2.erro


# ── o robô ──

class AgenteFake:
    def __init__(self):
        self.assistidos = []

    async def assistir(self, v):
        self.assistidos.append(v.id)
        return {"tipo": "educativo", "valor": 9, "motivo": "explica", "assunto": "Para que serve a válvula do pacote de café",
                "leitura": "close na válvula", "fala": [{"ini": 0, "texto": "Esse buraquinho não é pra cheirar."}]}

    async def avaliar_videos(self, lote):
        raise AssertionError("com o vídeo assistido, a legenda sozinha não é avaliada")

    async def buscar_em_alta(self):
        return []


async def test_robo_assiste_o_video_novo_e_manda_a_proposta_do_post_no_mesmo_dia():
    from tests.test_blog_whatsapp import Provider
    from tests.test_blog_worker import Redis
    from app.blog.worker import BRT, Robo

    agora = datetime(2026, 12, 10, 8, 0, tzinfo=BRT)
    f = Fakes()
    repo = RepoMemoria()
    fl = FluxoBlog(repo=repo, shopify=f, youtube=None, redator=f, transcritor=f, pesquisador=f, loja="x.myshopify.com",
                   dominio="cafecanastra.com", autor="Rafael", agora=lambda: agora)
    redis, p = Redis(), Provider()
    m = janela.Mensageiro(redis, p, "553498861441", "modelo_util", agora=lambda: agora)
    ag = AgenteFake()

    async def coleta():
        return [Video(id="instagram:valv", rede="instagram", id_rede="valv", url="https://www.instagram.com/reel/valv/", legenda=VALVULA,
                      publicado_em=(agora - timedelta(days=1)).isoformat(), views=2350, saves=40, shares=12, curtidas=200, comentarios=9)]

    robo = Robo(redis=redis, fluxo=fl, mensageiro=m, repo=repo, fontes=[("instagram", coleta)], agora=lambda: agora, agente=ag)
    await janela.registrar_entrada(redis, agora - timedelta(hours=1))
    await robo.selecao_diaria()
    assert ag.assistidos == ["instagram:valv"]
    v = (await repo.videos())[0]
    assert v.assunto.startswith("Para que serve") and v.transcricao == "Esse buraquinho não é pra cheirar."
    gs = await repo.guias()
    assert [(g.tipo, g.videos) for g in gs] == [("video", ["instagram:valv"])]
    assert any("🎬" in e[2] for e in p.enviados if e[0] == "botoes")
