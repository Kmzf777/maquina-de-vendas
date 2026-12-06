"""Automação do blog no WhatsApp: botões, desvio do número do Rafael e janela de 24 h."""
import json
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.blog import janela, roteador
from app.blog.tipos import Briefing, Guia, Rascunho
from app.blog.whatsapp import botao_id, ler_botao, msg_esboco, msg_proposta, msg_revisao
from app.webhook.parser import IncomingMessage

ADMIN = "553498861441"
AGORA = datetime(2026, 12, 5, 15, 0, tzinfo=timezone.utc)

G = Guia(id="cafe-coado-k3x9", tema="cafe-coado", tipo="novo", estado="revisao",
         videos=["youtube:yt1", "instagram:a", "instagram:b"], criado_em="2026-12-05T10:00:00+00:00",
         atualizado_em="2026-12-05T10:00:00+00:00",
         briefing=Briefing(palavra_chave="como fazer café coado", intencao="aprender", titulo="Como fazer café coado",
                           perguntas=["Qual a proporção?"], esboco="## Passo a passo\n## Erros comuns"),
         rascunho=Rascunho(titulo="Como fazer café coado", handle="como-fazer-cafe-coado", title_tag="Como fazer café coado",
                           description_tag="d", resumo_html="", corpo_html="<p>[VERIFICAR] [VERIFICAR]</p>", tags=[], produtos=[], alt_imagem=""),
         artigo_id="gid://shopify/Article/77", artigo_url="https://cafecanastra.com/blogs/blog/como-fazer-cafe-coado",
         admin_url="https://admin.shopify.com/store/canastra-teste/content/articles/77")


# ── botões e mensagens ──

def test_id_do_botao_vai_e_volta():
    for op in ["fazer", "nao", "esboco", "publicar", "agendar", "descartar", "denovo"]:
        assert ler_botao(botao_id(op, G.id)) == (op, G.id)
    assert ler_botao("blog:inventado:x") is None
    assert ler_botao("lp:qualquer") is None


def test_mensagens_cabem_nos_limites_da_meta():
    for corpo, botoes in [msg_proposta(G, [("https://www.instagram.com/reel/a/", "instagram", 900)]), msg_esboco(G), msg_revisao(G, 2)]:
        assert len(corpo) <= 1024
        assert 1 <= len(botoes) <= 3
        assert all(len(t) <= 20 for _, t in botoes)


def test_proposta_esboco_e_revisao():
    corpo, botoes = msg_proposta(G, [("https://www.instagram.com/reel/a/", "instagram", 900)])
    assert "https://www.instagram.com/reel/a/" in corpo
    assert [b for b, _ in botoes] == [botao_id("fazer", G.id), botao_id("nao", G.id)]
    corpo, botoes = msg_esboco(G)
    assert "## Passo a passo" in corpo and "escreva" in corpo.lower()
    assert [b for b, _ in botoes] == [botao_id("esboco", G.id), botao_id("descartar", G.id)]
    corpo, botoes = msg_revisao(G, 2)
    assert G.admin_url in corpo and "2 trechos [VERIFICAR]" in corpo
    assert "Guia completo: https://cafecanastra.com/blogs/blog/como-fazer-cafe-coado" in corpo
    assert [b for b, _ in botoes] == [botao_id("publicar", G.id), botao_id("agendar", G.id), botao_id("descartar", G.id)]


# ── desvio (2A): do número do Rafael, só o que é do blog ──

def msg(texto=None, tipo="text", payload=None, de=ADMIN):
    return IncomingMessage(from_number=de, remote_jid=de, message_id="wamid.x", timestamp="1", type=tipo, text=texto,
                           metadata={"payload": payload, "title": "x"} if payload else None)


@pytest.fixture
def ligado(monkeypatch):
    monkeypatch.setenv("BLOG_ATIVO", "true")
    monkeypatch.setenv("BLOG_ADMIN_PHONE", ADMIN)


async def eventos(redis):
    return [json.loads(x) for x in await redis.lrange(roteador.FILA, 0, -1)]


async def test_botao_do_blog_vai_para_a_fila(fake_redis, ligado):
    assert await roteador.capturar(fake_redis, msg("Publicar", "button", botao_id("publicar", G.id)))
    assert await eventos(fake_redis) == [{"tipo": "botao", "op": "publicar", "guia": G.id, "texto": None}]


async def test_texto_depois_da_previa_vira_ajuste_uma_vez(fake_redis, ligado):
    await roteador.aguardar(fake_redis, "ajuste", G.id)
    assert await roteador.capturar(fake_redis, msg("troque o título"))
    assert await eventos(fake_redis) == [{"tipo": "ajuste", "op": None, "guia": G.id, "texto": "troque o título"}]
    # O próximo texto, sem prévia pendente, segue para a ValerIA.
    assert not await roteador.capturar(fake_redis, msg("quero comprar café"))


async def test_resposta_ao_pulso_e_capturada(fake_redis, ligado):
    await roteador.aguardar(fake_redis, "pulso", None)
    assert await roteador.capturar(fake_redis, msg("👍"))
    assert (await eventos(fake_redis))[0]["tipo"] == "pulso"


async def test_outro_numero_e_desligado_nao_capturam(fake_redis, ligado, monkeypatch):
    await roteador.aguardar(fake_redis, "ajuste", G.id)
    assert not await roteador.capturar(fake_redis, msg("oi", de="5534999990000"))
    assert not await roteador.capturar(fake_redis, msg("x", "button", botao_id("publicar", G.id), de="5534999990000"))
    monkeypatch.setenv("BLOG_ATIVO", "false")
    assert not await roteador.capturar(fake_redis, msg("x", "button", botao_id("publicar", G.id)))


async def test_qualquer_mensagem_do_rafael_renova_a_janela(fake_redis, ligado):
    assert not await janela.aberta(fake_redis, AGORA)
    await roteador.capturar(fake_redis, msg("oi, Valéria"))  # vai para a ValerIA, mas abre a janela
    assert await janela.aberta(fake_redis, datetime.now(timezone.utc) + timedelta(hours=23))
    assert not await janela.aberta(fake_redis, datetime.now(timezone.utc) + timedelta(hours=24, minutes=1))


# ── janela de 24 h ──

class Provider:
    def __init__(self):
        self.enviados = []

    async def send_text(self, to, body): self.enviados.append(("texto", to, body)); return {"messages": [{}]}
    async def send_interactive_buttons(self, to, body, buttons, image_url=None): self.enviados.append(("botoes", to, body)); return {"messages": [{}]}
    async def send_image_bytes(self, to, image_bytes, mimetype="image/png", caption=None): self.enviados.append(("imagem", to, caption)); return {"messages": [{}]}
    async def send_template(self, to, template_name, components=None, language_code="pt_BR"):
        self.componentes = components
        self.enviados.append(("template", to, template_name)); return {"messages": [{}]}


async def test_janela_fechada_manda_template_e_guarda_a_mensagem(fake_redis):
    p = Provider()
    m = janela.Mensageiro(fake_redis, p, ADMIN, "modelo_util", agora=lambda: AGORA)
    enviado = await m.botoes("corpo", [("blog:publicar:x", "Publicar")])
    assert enviado is False
    assert p.enviados == [("template", ADMIN, "modelo_util")]
    # Segunda mensagem com a janela ainda fechada: não repete o template.
    await m.texto("outra")
    assert [e[0] for e in p.enviados] == ["template"]
    # O Rafael responde: a janela abre e as pendentes saem na ordem.
    await janela.registrar_entrada(fake_redis, AGORA)
    assert await m.despejar_pendentes() == 2
    assert [e[0] for e in p.enviados] == ["template", "botoes", "texto"]


async def test_template_com_nome_no_parametro(fake_redis):
    p = Provider()
    m = janela.Mensageiro(fake_redis, p, ADMIN, "followjoao_conversa_solicitacao", parametros=["Rafael"], agora=lambda: AGORA)
    await m.texto("x")
    assert p.componentes == [{"type": "body", "parameters": [{"type": "text", "text": "Rafael"}]}]


async def test_pulso_so_quando_a_janela_esta_perto_de_fechar(fake_redis):
    p = Provider()
    m = janela.Mensageiro(fake_redis, p, ADMIN, "modelo_util", agora=lambda: AGORA)
    await janela.registrar_entrada(fake_redis, AGORA - timedelta(hours=2))
    assert await m.pulso_se_preciso() is False
    await janela.registrar_entrada(fake_redis, AGORA - timedelta(hours=21))
    assert await m.pulso_se_preciso() is True
    assert p.enviados[-1][0] == "texto" and await roteador.aguardando(fake_redis) == {"tipo": "pulso", "guia": None}
    assert await m.pulso_se_preciso() is False  # um pulso por janela


# ── integração com o webhook da Meta ──

PAYLOAD = {"entry": [{"changes": [{"value": {"messaging_product": "whatsapp", "metadata": {"phone_number_id": "PHONE_ID"},
    "messages": [{"from": ADMIN, "id": "wamid.blog1", "type": "interactive",
                  "interactive": {"type": "button_reply", "button_reply": {"id": botao_id("publicar", G.id), "title": "Publicar"}}}]}}]}]}
CANAL = {"id": "ch", "is_active": True, "provider": "meta_cloud", "provider_config": {"phone_number_id": "PHONE_ID", "app_secret": ""}}


def test_webhook_desvia_o_botao_do_blog_antes_do_lead(fake_redis, ligado):
    from app.webhook.meta_router import router
    app = FastAPI(); app.include_router(router); app.state.redis = fake_redis
    with (
        patch("app.webhook.meta_router.get_channel_by_provider_config", return_value=CANAL),
        patch("app.webhook.meta_router.get_dev_route", new_callable=AsyncMock, return_value=None),
        patch("app.webhook.meta_router.is_dev_number", new_callable=AsyncMock, return_value=False),
        patch("app.webhook.meta_router.push_to_buffer", new_callable=AsyncMock) as push,
        patch("app.webhook.meta_router._register_lead") as registra,
        patch("app.webhook.meta_router.log_inbound"),
    ):
        r = TestClient(app).post("/webhook/meta", content=json.dumps(PAYLOAD))
    assert r.status_code == 200
    push.assert_not_called()
    registra.assert_not_called()


# ── 1º teste real (06/12/2026): mensagens sem o nome do post confundiram, e a resposta ao modelo foi para a ValerIA ──

async def test_resposta_ao_modelo_da_janela_vai_para_o_robo(fake_redis, ligado):
    p = Provider()
    m = janela.Mensageiro(fake_redis, p, ADMIN, "modelo_util", agora=lambda: AGORA)
    await m.texto("prévia guardada")  # janela fechada: sai o modelo
    assert await roteador.aguardando(fake_redis) == {"tipo": "pulso", "guia": None}
    assert await roteador.capturar(fake_redis, msg("👍"))  # a resposta não vai para a ValerIA


def test_toda_mensagem_diz_qual_post():
    from app.blog.whatsapp import msg_aceito, nome_do_post
    em = G.copiar(tipo="em_alta", tema="em-alta", assunto="Alta do cold brew caseiro", videos=[])
    rc = G.copiar(tipo="receita", tema="receitas", assunto="Affogato", videos=[])
    assert nome_do_post(G) == "o guia “Colheita na fazenda em Pratinha”" or "guia" in nome_do_post(G)
    assert "post em alta" in nome_do_post(em) and "Alta do cold brew caseiro" in nome_do_post(em)
    assert "receita" in nome_do_post(rc) and "Affogato" in nome_do_post(rc)
    assert "transcrever" in msg_aceito(G) and "transcrever" not in msg_aceito(em)
    assert "Alta do cold brew caseiro" in msg_aceito(em)
    corpo, _ = msg_esboco(em.copiar(estado="esboco"))
    assert "post em alta" in corpo
