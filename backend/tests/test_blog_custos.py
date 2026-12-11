"""Custos do robô do blog (pedido do Rafael, 06/12/2026): quanto custa cada post e o mês.

Preços oficiais lidos em 06/12/2026 (aistudio.google.com/docs/pricing): Gemini 3.8 Flash US$ 0,75 / 1M tokens de entrada
e US$ 3,75 / 1M de saída (thinking incluso) até 31/12/2026, o dobro a partir de 01/01/2027; busca no Google: 5.000
grátis por mês, depois US$ 14 por 1.000. WhatsApp: mensagem de serviço dentro da janela é grátis até 1.000/mês por
número; o modelo de utilidade custa o que estiver em BLOG_PRECO_TEMPLATE_BRL (a tabela do Brasil é da Meta).
"""
from datetime import datetime, timezone

from app.blog.custos import Medidor, custo_buscas, custo_tokens, texto_custo_guia, texto_resumo_mes
from app.blog.repo import RepoMemoria
from app.blog.tipos import Guia, Rascunho
from app.blog.whatsapp import msg_revisao

DEZ = datetime(2026, 12, 6, 12, tzinfo=timezone.utc)
JAN = datetime(2027, 1, 6, 12, tzinfo=timezone.utc)


def test_preco_dos_tokens_muda_em_janeiro():
    assert round(custo_tokens("gemini-3.8-flash", 1_000_000, 1_000_000, DEZ), 4) == 4.50
    assert round(custo_tokens("gemini-3.8-flash", 1_000_000, 1_000_000, JAN), 4) == 9.00
    assert round(custo_tokens("gemini-3.8-flash", 10_000, 2_000, DEZ), 6) == round(0.0075 + 0.0075, 6)
    assert custo_tokens("modelo-desconhecido", 1000, 1000, DEZ) is None  # sem preço conhecido: não inventa


def test_buscas_gratis_ate_5000_no_mes():
    assert custo_buscas(ja_no_mes=0, novas=10) == 0
    assert custo_buscas(ja_no_mes=4995, novas=10) == round(5 * 14 / 1000, 6)
    assert custo_buscas(ja_no_mes=6000, novas=1000) == 14


async def test_medidor_soma_por_guia_e_por_mes(monkeypatch):
    monkeypatch.setenv("BLOG_PRECO_TEMPLATE_BRL", "0.05")
    repo = RepoMemoria()
    m = Medidor(repo, agora=lambda: DEZ)
    await m.tokens("g1", "gemini-3.8-flash", 100_000, 20_000)       # US$ 0,075 + 0,075
    await m.buscas("g1", 3)                                         # grátis
    await m.whatsapp("g1", "mensagem")                              # serviço: grátis
    await m.whatsapp(None, "template")                              # R$ 0,05
    await m.tokens(None, "gemini-3.8-flash", 1_000_000, 0)          # avaliação dos vídeos: US$ 0,75, fora de guia
    g = await m.resumo_guia("g1")
    assert round(g["usd"], 4) == 0.15 and g["brl_extra"] == 0 and g["buscas"] == 3 and g["mensagens"] == 1
    mes = await m.resumo_mes("2026-12")
    assert round(mes["usd"], 4) == 0.9 and round(mes["brl_extra"], 2) == 0.05
    assert mes["templates"] == 1 and mes["tokens_entrada"] == 1_100_000


def test_textos_para_o_whatsapp():
    t = texto_custo_guia({"usd": 0.15, "brl_extra": 0.0, "buscas": 3, "mensagens": 4}, cotacao=5.0)
    assert "R$ 0,75" in t and "US$ 0,15" in t
    r = texto_resumo_mes("2026-12", {"usd": 2.0, "brl_extra": 0.5, "buscas": 40, "mensagens": 30, "templates": 2,
                                     "tokens_entrada": 1_000_000, "tokens_saida": 200_000}, publicados=3, cotacao=5.0)
    assert "dezembro" in r.lower() and "R$ 10,50" in r and "3 posts" in r and "R$ 3,50" in r  # custo médio por post


def test_revisao_mostra_o_custo_do_post():
    r = Rascunho(titulo="T", handle="t", title_tag="t", description_tag="d", resumo_html="", corpo_html="<p>x</p>", tags=[], produtos=[], alt_imagem="")
    g = Guia(id="1", tema="cafe-coado", tipo="novo", estado="revisao", videos=[], criado_em="", atualizado_em="", rascunho=r,
             admin_url="https://a", artigo_url="https://b")
    corpo, _ = msg_revisao(g, custo="Custo deste post: R$ 0,75")
    assert "Custo deste post: R$ 0,75" in corpo


# ── central (11/12/2026): o custo da central fica na mesma tabela, com item central_* ──

async def test_item_da_central_e_filtro_por_mes():
    from datetime import datetime, timezone
    from app.blog.custos import Medidor
    from app.blog.repo import RepoMemoria
    repo = RepoMemoria()
    m = Medidor(repo, agora=lambda: datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc))
    await m.tokens(None, "gemini-3.8-flash", 1_000_000, 0)
    await m.tokens(None, "gemini-3.8-flash", 1_000_000, 0, item="central_gemini")
    assert round((await m.resumo_mes("2026-12"))["usd"], 2) == 1.50
    assert round((await m.resumo_mes("2026-12", central=True))["usd"], 2) == 0.75
    assert round((await m.resumo_mes("2026-12", central=False))["usd"], 2) == 0.75


def test_preco_do_modelo_de_transcricao():
    from datetime import datetime, timezone
    from app.blog.custos import custo_tokens
    assert custo_tokens("gemini-2.5-flash-lite", 1_000_000, 0, datetime(2026, 12, 11, tzinfo=timezone.utc)) is not None


async def test_cotacao_cai_na_referencia_sem_cambio(monkeypatch):
    import app.blog.custos as custos
    monkeypatch.setenv("BLOG_COTACAO_REFERENCIA", "5.5")
    monkeypatch.setattr("app.fx.service.get_usd_brl", lambda: (_ for _ in ()).throw(RuntimeError("sem rede")))
    assert await custos.cotacao() == 5.5
