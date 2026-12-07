"""Automação do blog: o mesmo vídeo postado em redes diferentes é UM conteúdo só.

Caso real (coleta de 06/12/2026): "Fruta verde não é café ruim. É café cedo…" saiu como Reel do Instagram e como
TikTok, e os dois entraram em propostas diferentes. Agora viram um grupo: contam uma vez na seleção (com as métricas
somadas), são avaliados e transcritos uma vez e aparecem uma vez no guia.
"""
from datetime import datetime, timezone

from app.blog.fluxo import FluxoBlog
from app.blog.grupos import agrupar, grupos, mesmo_conteudo, representante
from app.blog.receitas import escolher_receita
from app.blog.repo import RepoMemoria
from app.blog.selecao import propor_guias
from app.blog.tipos import Guia, Proposta, Video
from app.blog.worker import Robo
from tests.test_blog_fluxo import Fakes

AGORA = datetime(2026, 12, 6, 15, 0, tzinfo=timezone.utc)

FRUTA_IG = ("Fruta verde não é café ruim. É café cedo 🍒☕\n\nNa Canastra a gente espera o grão amadurecer no pé "
            "antes de colher, porque é ali que nasce a doçura da xícara.\n\n#cafeespecial #cafecanastra #colheita @cafecanastra")
FRUTA_TT = ("Fruta verde não é café ruim. É café cedo! Na Canastra a gente espera o grão amadurecer no pé antes de colher, "
            "porque é ali que nasce a doçura da xícara #cafe #fyp #cafeespecial")
TORRA = "Torra clara ou escura? A diferença está no tempo e na temperatura, e muda tudo no sabor da sua xícara. #torra"
MOAGEM = "Moagem fina demais deixa o coado amargo: o segredo é ajustar a moagem ao método de preparo que você usa. #moagem"
AGUA = "A água certa para o café fica entre 92 e 96 graus: fervendo, ela queima o pó e deixa o café amargo. #agua"


def v(id_rede, rede="instagram", legenda="", dia=1, dur=None, views=1000, tema="colheita", titulo=None, **kw):
    urls = {"youtube": f"https://www.youtube.com/watch?v={id_rede}", "tiktok": f"https://www.tiktok.com/@cafecanastraoficial/video/{id_rede}"}
    return Video(id=f"{rede}:{id_rede}", rede=rede, id_rede=id_rede, url=urls.get(rede, f"https://www.instagram.com/reel/{id_rede}/"),
                 titulo=titulo, legenda=legenda, publicado_em=f"2026-11-{dia:02d}T12:00:00+00:00", duracao_s=dur, views=views,
                 curtidas=10, comentarios=1, saves=5, shares=2, tema=tema, tipo_conteudo=kw.pop("tipo", "educativo"),
                 valor_blog=kw.pop("valor", 8), **kw)


# ── quem é o mesmo conteúdo ──

def test_caso_real_reel_e_tiktok_com_a_mesma_legenda_viram_um_grupo():
    ig, tt = v("ig1", legenda=FRUTA_IG, dia=3), v("tt1", "tiktok", FRUTA_TT, dia=4, dur=31.0)
    assert mesmo_conteudo(ig, tt)
    g = agrupar([ig, tt])
    assert g["instagram:ig1"] == g["tiktok:tt1"]
    assert [sorted(x.id for x in gr) for gr in grupos([ig, tt])] == [["instagram:ig1", "tiktok:tt1"]]


def test_youtube_com_titulo_curto_e_descricao_longa_entra_no_grupo():
    tt = v("tt1", "tiktok", FRUTA_TT, dia=4, dur=31.0)
    yt = v("yt1", "youtube", "Fruta verde não é café ruim. É café cedo. Na Canastra a gente espera o grão amadurecer no pé antes "
                             "de colher, porque é ali que nasce a doçura da xícara.\n\nConheça nossos cafés: https://cafecanastra.com\n"
                             "Inscreva-se no canal para mais vídeos da fazenda.", dia=5, dur=30.0, titulo="Fruta verde não é café ruim #shorts")
    assert mesmo_conteudo(tt, yt)


def test_nao_agrupa_legenda_diferente_data_longe_duracao_diferente_ou_mesma_rede():
    ig = v("ig1", legenda=FRUTA_IG, dia=3)
    assert not mesmo_conteudo(ig, v("tt1", "tiktok", TORRA, dia=3))                    # outro assunto
    assert not mesmo_conteudo(ig, v("tt2", "tiktok", FRUTA_TT, dia=25))                # repostado 3 semanas depois
    tt = v("tt3", "tiktok", FRUTA_TT, dia=4, dur=31.0)
    assert not mesmo_conteudo(tt, v("yt1", "youtube", FRUTA_TT, dia=4, dur=95.0))      # mesma legenda, outro vídeo
    assert not mesmo_conteudo(ig, v("ig2", legenda=FRUTA_IG, dia=4))                   # mesma rede: são dois posts
    assert not mesmo_conteudo(v("a", legenda="café coado #cafe"), v("b", "tiktok", "café coado"))  # legenda curta demais


def test_uma_rede_por_grupo_e_representante_youtube_senao_mais_views():
    ig = v("ig1", legenda=FRUTA_IG, dia=3, views=5000)
    tt = v("tt1", "tiktok", FRUTA_TT, dia=4, views=9000)
    tt_repost = v("tt9", "tiktok", FRUTA_TT, dia=5, views=100)  # o 2º TikTok não cabe no grupo que já tem TikTok
    gs = grupos([ig, tt, tt_repost])
    assert sorted(len(g) for g in gs) == [1, 2]
    par = next(g for g in gs if len(g) == 2)
    assert representante(par).id == "tiktok:tt1"
    yt = v("yt1", "youtube", FRUTA_TT, dia=4, views=10)
    assert representante([ig, tt, yt]).id == "youtube:yt1"


# ── seleção ──

def test_tema_com_2_conteudos_em_2_redes_nao_vira_proposta_de_3():
    vs = [v("ig1", legenda=FRUTA_IG, dia=3), v("tt1", "tiktok", FRUTA_TT, dia=4),
          v("ig2", legenda=TORRA, dia=10), v("tt2", "tiktok", TORRA + " #fyp", dia=10)]
    assert propor_guias(vs, [], AGORA) == []


def test_grupo_conta_uma_vez_com_metricas_somadas_e_um_video_por_grupo():
    vs = [v("ig1", legenda=FRUTA_IG, dia=3, views=3000), v("tt1", "tiktok", FRUTA_TT, dia=4, views=4000),
          v("ig2", legenda=TORRA, dia=10, views=5000), v("ig3", legenda=MOAGEM, dia=15, views=6000)]
    ps = propor_guias(vs, [], AGORA)
    assert len(ps) == 1
    assert len(ps[0].videos) == 3
    assert ps[0].videos[0] == "tiktok:tt1"  # 3000+4000 somados passam os 6000 do vídeo sozinho; o TikTok tem mais views
    assert "instagram:ig1" not in ps[0].videos


def test_irmao_novo_de_video_ja_usado_nao_vira_atualizacao():
    pub = Guia(id="g1", tema="colheita", tipo="novo", estado="publicado", videos=["instagram:ig1", "instagram:ig2", "instagram:ig3"],
               criado_em="2026-11-02T00:00:00+00:00", atualizado_em="2026-11-02T00:00:00+00:00", publicado_em="2026-11-02T00:00:00+00:00")
    vs = [v("ig1", legenda=FRUTA_IG, dia=1), v("tt1", "tiktok", FRUTA_TT, dia=3)]  # o TikTok saiu depois do guia
    assert propor_guias(vs, [pub], AGORA) == []
    vs.append(v("ig4", legenda=AGUA, dia=5))
    assert [p.videos for p in propor_guias(vs, [pub], AGORA)] == [["instagram:ig4"]]


def test_receita_irmao_de_video_usado_conta_como_usado():
    ig = v("ig1", legenda=FRUTA_IG, dia=3, tipo="receita")
    tt = v("tt1", "tiktok", FRUTA_TT, dia=4, tipo="receita", views=9000)
    usado = Guia(id="r1", tema="receitas", tipo="receita", estado="publicado", videos=["instagram:ig1"],
                 criado_em="2026-11-05T00:00:00+00:00", atualizado_em="2026-11-05T00:00:00+00:00")
    p = escolher_receita([ig, tt], [usado])
    assert p is not None and p.videos == []  # vai para a receita clássica, não repete o mesmo vídeo


# ── fluxo: transcreve uma vez, um vídeo por grupo no guia ──

def montar_fluxo(f):
    repo = RepoMemoria()
    return repo, FluxoBlog(repo=repo, shopify=f, youtube=f, redator=f, transcritor=f, pesquisador=f,
                           loja="canastra-teste.myshopify.com", dominio="cafecanastra.com", autor="Rafael", agora=lambda: AGORA)


async def test_guia_antigo_com_dois_irmaos_transcreve_uma_vez_e_mostra_um_video():
    f = Fakes()
    repo, fl = montar_fluxo(f)
    ig, tt = v("ig1", legenda=FRUTA_IG, dia=3, views=5000), v("tt1", "tiktok", FRUTA_TT, dia=4, views=9000)
    await repo.gravar_videos([ig, tt, v("ig2", legenda=TORRA, dia=10)])
    g = await fl.criar_guia(Proposta(tema="colheita", tipo="novo", videos=["instagram:ig1", "tiktok:tt1", "instagram:ig2"]))
    await fl.aceitar(g.id)
    await fl.avancar(g.id)
    assert [c for c in f.chamadas if c.startswith("transcrever")] == ["transcrever tiktok:tt1", "transcrever instagram:ig2"]
    todos = {x.id: x for x in await repo.videos()}
    assert todos["instagram:ig1"].transcricao == "fala de tiktok:tt1"  # o irmão herda a fala
    assert [x.id for x in await fl._videos_do(await fl.guia(g.id))] == ["tiktok:tt1", "instagram:ig2"]
    await fl.aprovar_esboco(g.id)
    await fl.avancar(g.id)
    videos = next(m["value"] for m in f.criados[0]["metafields"] if m["key"] == "videos")
    assert "tt1" in videos and "ig1" not in videos


async def test_fala_ja_transcrita_num_irmao_e_reaproveitada():
    f = Fakes()
    repo, fl = montar_fluxo(f)
    ig = v("ig1", legenda=FRUTA_IG, dia=3, transcricao="fala do reel", segmentos=[{"ini": 0, "texto": "fala do reel"}])
    yt = v("yt1", "youtube", FRUTA_TT, dia=4)
    await repo.gravar_videos([ig, yt])
    g = await fl.criar_guia(Proposta(tema="colheita", tipo="novo", videos=["youtube:yt1"]))
    await fl.aceitar(g.id)
    await fl.avancar(g.id)
    assert not [c for c in f.chamadas if c.startswith("transcrever")]
    assert {x.id: x for x in await repo.videos()}["youtube:yt1"].transcricao == "fala do reel"


# ── avaliação: uma por grupo, copiada para os irmãos ──

class Agente:
    def __init__(self):
        self.lotes = []

    async def avaliar_videos(self, vs):
        self.lotes.append([x.id for x in vs])
        return {x.id: {"tipo": "educativo", "valor": 8, "motivo": "ensina"} for x in vs}


async def test_avalia_um_por_grupo_e_copia_para_os_irmaos():
    repo, fl = montar_fluxo(Fakes())
    ag = Agente()
    robo = Robo(redis=None, fluxo=fl, mensageiro=None, repo=repo, fontes=[], agora=lambda: AGORA, agente=ag)
    pend = dict(tipo_conteudo=None, valor_blog=None)
    ja = v("ig5", legenda=MOAGEM, dia=15, tipo="dica", valor=7, avaliacao="ajusta a moagem")
    await repo.gravar_videos([
        v("ig1", legenda=FRUTA_IG, dia=3, views=5000).copiar(**pend), v("tt1", "tiktok", FRUTA_TT, dia=4, views=9000).copiar(**pend),
        v("ig2", legenda=TORRA, dia=10).copiar(**pend),
        ja, v("tt5", "tiktok", MOAGEM, dia=15).copiar(**pend),  # irmão de um já avaliado: herda sem chamar o Gemini
    ])
    await robo.avaliar_novos()
    assert ag.lotes == [["tiktok:tt1", "instagram:ig2"]]
    todos = {x.id: x for x in await repo.videos()}
    assert todos["instagram:ig1"].tipo_conteudo == "educativo" and todos["instagram:ig1"].valor_blog == 8
    assert (todos["tiktok:tt5"].tipo_conteudo, todos["tiktok:tt5"].valor_blog, todos["tiktok:tt5"].avaliacao) == ("dica", 7, "ajusta a moagem")
