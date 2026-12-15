"""O feed como agente da central: registro, ferramentas, botões e o que ele espera do Rafael."""
import json
from datetime import datetime, timezone

import pytest

from app.central import registro
from app.feed import central as feed
from app.feed.recebimento import receber_post
from app.feed.repo import RepoMemoria
from tests.central_fakes import Redis

AGORA = datetime(2026, 12, 15, 15, 0, tzinfo=timezone.utc)
META = {"id": "endereco-a1", "titulo": "Este café tem endereço", "tipo": "origem", "linha": "consumo", "legenda": "x", "laudo": {}}
ARQS = {"prancha.png": b"P", "01.png": b"1"}


@pytest.fixture
async def repo(monkeypatch):
    r = RepoMemoria()
    monkeypatch.setattr(feed, "_repo", lambda: r)
    p = await receber_post(r, META, ARQS, AGORA)
    p.estado = "revisao"
    await r.gravar_post(p)
    return r


def ferr(nome):
    return registro.ferramenta(nome, [feed.AGENTE])[1]


def test_o_feed_esta_registrado_e_passa_na_validacao(monkeypatch):
    assert "app.feed.central" in registro.MODULOS
    registro.validar([feed.AGENTE])
    assert feed.AGENTE.prefixo_botao == "feed:" and feed.AGENTE.fila == "feed:eventos"


def test_so_fica_ativo_com_feed_ativo_true(monkeypatch):
    monkeypatch.delenv("FEED_ATIVO", raising=False)
    assert feed.AGENTE.ativo() is False
    monkeypatch.setenv("FEED_ATIVO", "true")
    assert feed.AGENTE.ativo() is True


def test_botao_do_feed_vira_evento_da_fila_e_o_do_blog_nao():
    assert feed.AGENTE.evento_do_botao("feed:descartar:endereco-a1") == {"tipo": "botao", "op": "descartar", "post": "endereco-a1", "texto": None}
    assert feed.AGENTE.evento_do_botao("blog:publicar:x") is None


async def test_como_esta_o_feed_lista_o_post_e_o_estado(repo):
    t = await ferr("feed_em_andamento").executar(Redis())
    assert "Este café tem endereço" in t and "prévia esperando seu ok" in t and "endereco-a1" in t


async def test_ajustar_poe_o_pedido_na_fila_e_confirma_em_uma_linha(repo):
    redis = Redis()
    t = await ferr("feed_ajustar").executar(redis, post="endereco-a1", texto="número menor")
    assert "número menor" in t and "Este café tem endereço" in t
    assert json.loads(redis[feed.FILA][0]) == {"tipo": "ajuste", "op": None, "post": "endereco-a1", "texto": "número menor"}


async def test_publicar_e_descartar_pela_conversa_so_devolvem_o_botao(repo):
    assert ferr("feed_publicar").tipo == "sem_volta" and ferr("feed_descartar").tipo == "sem_volta"
    corpo, botoes = await ferr("feed_publicar").botao(Redis(), post="endereco-a1")
    assert "Este café tem endereço" in corpo and botoes == [("feed:publicar:endereco-a1", "Publicar")]


async def test_esperando_conta_a_previa_aberta_e_a_data_pedida(repo):
    redis = Redis()
    assert any("Este café tem endereço" in x for x in await feed.AGENTE.esperando(redis))
    await feed.marcar_esperando(redis, "data", "endereco-a1")
    assert any("data" in x for x in await feed.AGENTE.esperando(redis))
