"""Automação do blog: regras do texto, temas e seleção (portados do central-claude, mesmos casos)."""
from datetime import datetime, timezone

from app.blog.regras import (
    LIMITE_DESCRIPTION, LIMITE_TITLE, contar_verificar, montar_corpo,
    problemas_do_texto, validar_rascunho,
)
from app.blog.selecao import propor_guias, videos_bons
from app.blog.temas import TEMAS, classificar_tema, tema_por_id
from app.blog.tipos import Guia, Rascunho, Video

AGORA = datetime(2026, 12, 5, 15, 0, tzinfo=timezone.utc)

BASE = Rascunho(
    titulo="Como fazer café coado: medida, temperatura e passo a passo",
    handle="como-fazer-cafe-coado",
    title_tag="Como fazer café coado: medida e passo a passo",
    description_tag="Receita Canastra para coado: 15 g para 250 ml, água entre 92 e 96 °C e quatro despejos.",
    resumo_html="<p>15 g de café para 250 ml de água.</p>",
    corpo_html="<h2>Passo a passo</h2><p>Use 15 g de café moído médio.</p>"
               '<p class="cta">Para o seu coado, use o <a href="/products/canastra-classico-moido-250g">Canastra Clássico moído</a>.</p>',
    tags=["preparo"], produtos=["canastra-classico-moido-250g"], alt_imagem="Café sendo coado",
)


def tipos(html):
    return [p.tipo for p in problemas_do_texto(html)]


# ── regras ──

def test_bloqueia_medeiros_em_qualquer_grafia():
    assert "medeiros" in tipos("<p>Fazenda em MEDEIROS/MG</p>")
    assert "medeiros" in tipos("<p>na Estrada Pratinha-Medeiros</p>")


def test_bloqueia_alegacao_de_saude():
    for t in ["O café emagrece", "é rico em antioxidantes", "previne o diabetes", "faz bem para a saúde", "reduz o risco de câncer"]:
        assert "saude" in tipos(f"<p>{t}</p>"), t


def test_saude_sem_falso_positivo_de_lavoura():
    # Casos reais do 1º guia de teste (05/12/2026): falavam da planta e da colheita, não de saúde.
    assert problemas_do_texto("<p>dias frescos, o que desacelera o metabolismo da planta</p>") == []
    assert problemas_do_texto("<p>colher no momento exato previne a entrada de grãos verdes</p>") == []
    assert "saude" in tipos("<p>o café acelera o metabolismo</p>")
    assert "saude" in tipos("<p>previne doenças do coração</p>")


def test_bloqueia_preco_custo_origem_e_html():
    assert "preco" in tipos("<p>Sai por R$ 39,90</p>")
    assert "preco" in tipos("<p>custa 40 reais</p>")
    assert "custo" in tipos("<p>CMV de 14,16</p>")
    assert "origem" in tipos("<p>Indicação Geográfica Canastra</p>")
    for h in ['<script>x()</script>', '<iframe src="x"></iframe>', '<p onclick="x()">a</p>', '<a href="javascript:x()">a</a>']:
        assert "html" in tipos(h), h


def test_selo_de_origem_so_barra_junto_da_canastra():
    # Decisão do Rafael (06/12/2026): IG/DO de outras regiões pode; encostado na marca, não.
    assert problemas_do_texto("<p>O Cerrado Mineiro tem Indicação Geográfica e Denominação de Origem no INPI.</p>"
                              "<p>Nossa fazenda fica em Pratinha/MG.</p>") == []
    assert problemas_do_texto("<p>O consumidor valoriza a IG e a DO na hora de escolher.</p>") == []
    for t in ["<p>Nosso café tem Denominação de Origem.</p>",
              "<p>A fazenda em Pratinha, com Indicação Geográfica reconhecida.</p>",
              "<p>Café Canastra com selo de origem da Serra da Canastra.</p>",
              "<p>Somos DO Canastra.</p>"]:
        assert "origem" in tipos(t), t


def test_chamada_para_acao_obrigatoria_no_fim():
    # Decisão do Rafael (06/12/2026): todo post termina com um parágrafo curto de chamada, com produto e link.
    assert validar_rascunho(BASE)[0] == []
    sem = BASE.copiar(corpo_html="<h2>Passo a passo</h2><p>Use 15 g.</p>")
    assert any("chamada" in b for b in validar_rascunho(sem)[0])
    sem_link = BASE.copiar(corpo_html='<p>Texto.</p><p class="cta">Prove o nosso café.</p>')
    assert any("chamada" in b for b in validar_rascunho(sem_link)[0])


def test_texto_limpo_com_pratinha_e_serra_como_lugar():
    assert problemas_do_texto("<p>Nossa fazenda fica em Pratinha/MG, na região da Serra da Canastra.</p>") == []


def test_conta_verificar():
    assert contar_verificar("<p>a [VERIFICAR] b [verificar: altitude]</p><p>[VERIFICAR]</p>") == 3


def test_validar_rascunho():
    assert validar_rascunho(BASE)[0] == []
    bloq, _ = validar_rascunho(BASE.copiar(title_tag="x" * (LIMITE_TITLE + 1), description_tag="y" * (LIMITE_DESCRIPTION + 1)))
    assert any("title_tag" in b for b in bloq) and any("description_tag" in b for b in bloq)
    assert any("handle" in b for b in validar_rascunho(BASE.copiar(handle="Como Fazer"))[0])
    assert any("preço" in b for b in validar_rascunho(BASE.copiar(resumo_html="<p>R$ 10</p>"))[0])
    bloq, avisos = validar_rascunho(BASE.copiar(corpo_html="<p>altitude [VERIFICAR]</p>" + BASE.corpo_html))
    assert bloq == [] and "1 trecho" in avisos[0]


def test_blog_nunca_diz_que_foi_feito_por_ia():
    # Decisão do Rafael (05/12/2026): é proibido pôr no blog que o texto foi feito por IA.
    videos = [("https://www.youtube.com/watch?v=abc", "youtube")]
    c = montar_corpo(BASE.corpo_html, "Rafael", videos, "2026-12-05")
    assert c == BASE.corpo_html
    antigo = BASE.corpo_html + "\n<p data-transparencia><em>Este guia foi escrito com ajuda de IA.</em></p>"
    assert montar_corpo(antigo, "Rafael", videos, "2026-12-05") == BASE.corpo_html
    for t in ["escrito com ajuda de IA", "organizado com apoio de IA", "texto gerado por inteligência artificial",
              "feito com o ChatGPT", "o Gemini escreveu", "conteúdo gerado automaticamente"]:
        assert "ia" in tipos(f"<p>{t}</p>"), t
    for t in ["via Pratinha", "a dia de colheita", "media de 14 °C", "Bahia", "IAC 125"]:
        assert "ia" not in tipos(f"<p>{t}</p>"), t


# ── temas ──

def test_temas_tem_pilar_e_palavra_chave():
    assert len({t.id for t in TEMAS}) == len(TEMAS)
    assert tema_por_id("cafe-coado").pilar == "preparo"


def test_classifica():
    assert classificar_tema("Como passar um café coado perfeito no filtro de papel") == "cafe-coado"
    assert classificar_tema("Você sabe usar o drip coffee? Abre e encaixa na xícara") == "drip-coffee"
    assert classificar_tema("A colheita começou na fazenda em Pratinha") == "colheita-fazenda"
    assert classificar_tema("bom dia!") is None


# ── seleção ──

def video(id_, **kw) -> Video:
    base = dict(id=id_, rede="instagram", id_rede=id_, url=f"https://www.instagram.com/reel/{id_}/", legenda="",
                publicado_em="2026-11-01T12:00:00+00:00", views=1000, curtidas=50, comentarios=5, saves=10, shares=5,
                tema="cafe-coado", tipo_conteudo="educativo", valor_blog=8)
    base.update(kw)
    return Video(**base)


def guia(**kw) -> Guia:
    base = dict(id="g1", tema="cafe-coado", tipo="novo", estado="publicado", videos=[], criado_em="2026-11-10T10:00:00+00:00",
                atualizado_em="2026-11-10T10:00:00+00:00", publicado_em="2026-11-15T10:00:00+00:00")
    base.update(kw)
    return Guia(**base)


TRES = [video("a", views=5000), video("b", views=4000), video("c", views=3000),
        video("z", views=10, curtidas=0, saves=0, shares=0, comentarios=0)]


def test_bons_relativos_a_rede():
    vs = [video("a", views=5000), video("b", views=100, saves=40, shares=20),
          video("d", views=200, curtidas=1, saves=0, shares=0, comentarios=0), video("c", views=1000, curtidas=1, saves=0, shares=0, comentarios=0)]
    bons = videos_bons(vs)
    assert "a" in bons and "b" in bons and "d" not in bons
    assert videos_bons([video("t1", rede="tiktok", views=None), video("t2", rede="tiktok", views=None)]) == {"t1", "t2"}


def test_propoe_guia_novo_com_3_bons():
    p = propor_guias(TRES, [], AGORA)
    assert len(p) == 1 and p[0].tipo == "novo" and len(p[0].videos) == 3 and "z" not in p[0].videos
    assert propor_guias(TRES[:2], [], AGORA) == []


def test_maximo_5_videos_melhores_primeiro():
    muitos = [video(f"v{i}", views=1000 * (i + 1)) for i in range(8)]
    p = propor_guias(muitos, [], AGORA)
    assert len(p[0].videos) == 5 and p[0].videos[0] == "v7"


def test_tema_com_guia_nao_ganha_outro_e_video_novo_vira_atualizacao():
    assert propor_guias(TRES, [guia(estado="revisao")], AGORA) == []
    assert propor_guias(TRES, [guia(videos=["a", "b", "c"])], AGORA) == []
    novo = video("n", views=9000, publicado_em="2026-12-01T12:00:00+00:00")
    p = propor_guias([*TRES, novo], [guia(videos=["a", "b", "c"])], AGORA)
    assert len(p) == 1 and p[0].tipo == "atualizacao" and p[0].guia_id == "g1" and p[0].videos == ["n"]


def test_quarentena_do_descarte_e_teto_mensal():
    assert propor_guias(TRES, [guia(estado="descartado", atualizado_em="2026-11-20T10:00:00+00:00")], AGORA) == []
    assert len(propor_guias(TRES, [guia(estado="descartado", atualizado_em="2026-08-01T10:00:00+00:00")], AGORA)) == 1
    do_mes = [guia(id=f"t{i}", tema=f"outro-{i}", estado="revisao", criado_em="2026-12-02T10:00:00+00:00") for i in range(4)]
    assert propor_guias(TRES, do_mes, AGORA) == []
    assert len(propor_guias(TRES, do_mes[:3], AGORA)) == 1
