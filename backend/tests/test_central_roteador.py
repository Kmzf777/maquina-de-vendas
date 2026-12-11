"""Desvio do número do dono no webhook: botão de agente → fila dele; resto → central; nada vai para a ValerIA."""
import json
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.blog import central as blog
from app.blog.whatsapp import botao_id
from app.central import agente, janela, roteador
from app.webhook.parser import IncomingMessage
from tests.central_fakes import ADMIN, Redis


def msg(texto=None, tipo="text", payload=None, de=ADMIN, media=None):
    return IncomingMessage(from_number=de, remote_jid=de, message_id="wamid.x", timestamp="1", type=tipo, text=texto,
                           media_url=media, media_mime="audio/ogg; codecs=opus" if media else None,
                           metadata={"payload": payload, "title": "x"} if payload else None)


@pytest.fixture
def ligada(monkeypatch):
    monkeypatch.setenv("CENTRAL_ATIVO", "true")
    monkeypatch.setenv("BLOG_ATIVO", "true")
    monkeypatch.setenv("BLOG_ADMIN_PHONE", ADMIN)
    monkeypatch.delenv("CENTRAL_ADMIN_PHONE", raising=False)


async def fila(redis, nome):
    return [json.loads(x) for x in await redis.lrange(nome, 0, -1)]


async def test_botao_do_blog_vai_para_a_fila_do_blog(ligada):
    redis = Redis()
    assert await roteador.capturar(redis, msg("Publicar", "button", botao_id("publicar", "g1")))
    assert await fila(redis, blog.FILA) == [{"tipo": "botao", "op": "publicar", "guia": "g1", "texto": None}]
    assert await fila(redis, agente.FILA) == []


async def test_texto_e_audio_vao_para_a_central(ligada):
    redis = Redis()
    assert await roteador.capturar(redis, msg("como está o blog?"))
    assert await roteador.capturar(redis, msg(tipo="audio", media="MEDIA1"))
    assert await roteador.capturar(redis, msg(tipo="image", media="IMG1"))
    assert await fila(redis, agente.FILA) == [
        {"tipo": "texto", "texto": "como está o blog?"},
        {"tipo": "audio", "media": "MEDIA1", "mime": "audio/ogg; codecs=opus"},
        {"tipo": "outro", "msg_tipo": "image"},
    ]


async def test_botao_da_central_vira_texto(ligada):
    redis = Redis()
    assert await roteador.capturar(redis, msg("Pausar o blog", "button", "central:Pausar o blog"))
    assert await fila(redis, agente.FILA) == [{"tipo": "texto", "texto": "Pausar o blog"}]


async def test_resposta_curta_ao_pulso_so_renova(ligada):
    redis = Redis()
    await janela.marcar_pulso_pendente(redis)
    assert await roteador.capturar(redis, msg("👍"))
    assert await fila(redis, agente.FILA) == []
    assert await janela.pulso_pendente(redis) is False
    assert await janela.aberta(redis, datetime.now(timezone.utc) + timedelta(hours=23))
    # sem pulso pendente, o mesmo 👍 vai para a central
    assert await roteador.capturar(redis, msg("👍"))
    assert await fila(redis, agente.FILA) == [{"tipo": "texto", "texto": "👍"}]


async def test_pedido_de_verdade_com_pulso_pendente_vai_para_a_central(ligada):
    redis = Redis()
    await janela.marcar_pulso_pendente(redis)
    assert await roteador.capturar(redis, msg("ok, pausa o blog"))
    assert await fila(redis, agente.FILA) == [{"tipo": "texto", "texto": "ok, pausa o blog"}]


def test_resposta_curta():
    assert roteador.e_resposta_curta("👍") and roteador.e_resposta_curta("ok!") and roteador.e_resposta_curta("blz valeu")
    assert not roteador.e_resposta_curta("pausa o blog") and not roteador.e_resposta_curta("") and not roteador.e_resposta_curta("oi")


async def test_outro_numero_nunca_e_capturado(ligada):
    redis = Redis()
    assert not await roteador.capturar(redis, msg("oi", de="5534999990000"))
    assert not await roteador.capturar(redis, msg("x", "button", botao_id("publicar", "g1"), de="5534999990000"))


async def test_central_desligada_so_desvia_botao_de_agente(ligada, monkeypatch):
    monkeypatch.setenv("CENTRAL_ATIVO", "false")
    redis = Redis()
    assert await roteador.capturar(redis, msg("Publicar", "button", botao_id("publicar", "g1")))
    assert not await roteador.capturar(redis, msg("quero café"))  # segue para a ValerIA, como antes
    assert await janela.ultima_entrada(redis) is not None


async def test_erro_com_a_central_ligada_descarta_em_vez_de_virar_lead(ligada, monkeypatch):
    async def quebra(*a, **k): raise RuntimeError("redis fora")
    monkeypatch.setattr(roteador.janela, "registrar_entrada", quebra)
    assert await roteador.capturar(Redis(), msg("oi"))


PAYLOAD = {"entry": [{"changes": [{"value": {"messaging_product": "whatsapp", "metadata": {"phone_number_id": "PHONE_ID"},
    "messages": [{"from": ADMIN, "id": "wamid.c1", "type": "text", "text": {"body": "como está o blog?"}}]}}]}]}
CANAL = {"id": "ch", "is_active": True, "provider": "meta_cloud", "provider_config": {"phone_number_id": "PHONE_ID", "app_secret": ""}}


def test_webhook_texto_do_dono_nao_vira_lead(fake_redis, ligada):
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
