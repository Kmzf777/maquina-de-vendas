"""Janela de 24 h na central: pulso único para todos os agentes, template, pendentes e migração das chaves do blog."""
import json
from datetime import datetime, timedelta, timezone

from app.central import janela
from tests.central_fakes import ADMIN, Provider, Redis

AGORA = datetime(2026, 12, 11, 15, 0, tzinfo=timezone.utc)


def mensageiro(redis, p):
    return janela.Mensageiro(redis, p, ADMIN, "modelo_util", agora=lambda: AGORA)


async def test_pulso_fala_da_central_e_marca_pendente():
    redis, p = Redis(), Provider()
    await janela.registrar_entrada(redis, AGORA - timedelta(hours=21))
    assert await mensageiro(redis, p).pulso_se_preciso() is True
    assert p.enviados[-1][2].startswith("🤖 Central:")
    assert await janela.pulso_pendente(redis) is True
    assert await mensageiro(redis, p).pulso_se_preciso() is False  # um por janela


async def test_template_marca_pulso_pendente_e_guarda_a_mensagem():
    redis, p = Redis(), Provider()
    assert await mensageiro(redis, p).texto("guardada") is False
    assert p.enviados == [("template", ADMIN, "modelo_util")]
    assert await janela.pulso_pendente(redis) is True
    await janela.limpar_pulso_pendente(redis)
    assert await janela.pulso_pendente(redis) is False
    await janela.registrar_entrada(redis, AGORA)
    assert await mensageiro(redis, p).despejar_pendentes() == 1


async def test_prefixado_poe_o_nome_do_agente_e_respeita_1024():
    redis, p = Redis(), Provider()
    await janela.registrar_entrada(redis, AGORA)
    m = janela.Prefixado(mensageiro(redis, p), "📝 Blog")
    await m.texto("oi")
    await m.botoes("x" * 1100, [("blog:publicar:g", "Publicar")])
    assert p.enviados[0][2] == "📝 Blog: oi"
    assert p.enviados[1][2].startswith("📝 Blog: x") and len(p.enviados[1][2]) == 1024


async def test_migra_as_chaves_do_blog_uma_vez():
    redis = Redis()
    await redis.set("blog:janela:ultima_entrada", AGORA.isoformat())
    await redis.set("blog:janela:pulso_em", AGORA.isoformat())
    await redis.rpush("blog:pendentes", json.dumps({"k": "texto", "corpo": "a"}), json.dumps({"k": "texto", "corpo": "b"}))
    assert await janela.migrar_chaves_do_blog(redis) == 4
    assert await janela.ultima_entrada(redis) == AGORA
    assert len(await redis.lrange(janela.CHAVE_PENDENTES, 0, -1)) == 2
    assert await redis.get("blog:janela:ultima_entrada") is None and await redis.lrange("blog:pendentes", 0, -1) == []
    assert await janela.migrar_chaves_do_blog(redis) == 0


def test_blog_janela_e_a_mesma_da_central():
    from app.blog import janela as antiga
    assert antiga.Mensageiro is janela.Mensageiro and antiga.registrar_entrada is janela.registrar_entrada
