"""O feed como agente da central: registro, ferramentas, botões e o que ele espera do Rafael."""
import json
from datetime import datetime, timedelta, timezone

import pytest

from app.central import registro
from app.feed import central as feed
from app.feed.recebimento import receber_post
from app.feed.repo import RepoMemoria
from app.feed.tipos import Trabalho
from tests.central_fakes import Redis

AGORA = datetime(2026, 12, 15, 15, 0, tzinfo=timezone.utc)
META = {"id": "endereco-a1", "titulo": "Este café tem endereço", "tipo": "origem", "linha": "consumo", "legenda": "x", "laudo": {}}
ARQS = {"prancha.png": b"P", "01.png": b"1", "01.jpg": b"J"}


@pytest.fixture
async def repo(monkeypatch):
    r = RepoMemoria()
    monkeypatch.setattr(feed, "_repo", lambda: r)
    monkeypatch.setattr(feed, "_agora", lambda: AGORA)
    monkeypatch.delenv("FEED_PUBLICAR", raising=False)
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


async def test_pedir_post_novo_cria_trabalho_criar_sem_post_e_confirma_em_uma_linha(repo):
    pedido = "faz um carrossel desse https://www.instagram.com/p/ABC123/ mas com o nosso café"
    t = await ferr("feed_criar").executar(Redis(), pedido=pedido)
    assert ferr("feed_criar").tipo == "reversivel"
    assert "estúdio" in t and "prévia" in t and "\n" not in t
    ts = await repo.trabalhos()
    assert [(x.tipo, x.post, x.texto, x.estado, x.criado_em) for x in ts] == [("criar", None, pedido, "pendente", AGORA.isoformat())]


async def test_pedido_de_post_novo_vazio_nao_cria_trabalho(repo):
    t = await ferr("feed_criar").executar(Redis(), pedido="  ")
    assert await repo.trabalhos() == [] and "?" in t


def test_as_descricoes_separam_post_novo_de_ajuste_em_post_que_existe():
    criar, ajustar = ferr("feed_criar").descricao.lower(), ferr("feed_ajustar").descricao.lower()
    assert "novo" in criar and "link" in criar and "feed_ajustar" in criar
    assert "já existe" in ajustar and "feed_criar" in ajustar
    assert ferr("feed_criar").parametros["required"] == ["pedido"]


async def test_como_esta_o_feed_mostra_tambem_a_fila_do_estudio_com_o_tempo_de_espera(repo):
    await repo.gravar_trabalho(Trabalho(id="t1", post="endereco-a1", tipo="ajuste", texto="número menor",
                                        criado_em=(AGORA - timedelta(minutes=12)).isoformat()))
    await repo.gravar_trabalho(Trabalho(id="t2", post=None, tipo="criar", texto="post sobre a florada", estado="em_andamento",
                                        criado_em=(AGORA - timedelta(hours=3)).isoformat()))
    await repo.gravar_trabalho(Trabalho(id="t3", post=None, tipo="criar", texto="post antigo", estado="feito", criado_em=AGORA.isoformat()))
    await repo.gravar_trabalho(Trabalho(id="t4", post=None, tipo="criar", texto="post que falhou", estado="erro", criado_em=AGORA.isoformat()))
    t = await ferr("feed_em_andamento").executar(Redis())
    assert "fila do estúdio" in t.lower()
    assert "número menor" in t and "há 12 min" in t and "Este café tem endereço" in t
    assert "post sobre a florada" in t and "há 3 h" in t and "o estúdio já começou" in t
    assert "post antigo" not in t and "post que falhou" not in t


async def test_como_esta_o_feed_com_so_um_pedido_na_fila_nao_diz_que_esta_vazio(monkeypatch):
    r = RepoMemoria()
    monkeypatch.setattr(feed, "_repo", lambda: r)
    monkeypatch.setattr(feed, "_agora", lambda: AGORA)
    assert "Nenhum" in await ferr("feed_em_andamento").executar(Redis())
    await r.gravar_trabalho(Trabalho(id="t2", post=None, tipo="criar", texto="post sobre a florada", criado_em=AGORA.isoformat()))
    t = await ferr("feed_em_andamento").executar(Redis())
    assert "post sobre a florada" in t and "Nenhum" not in t


async def test_post_publicado_sai_da_lista_e_o_agendado_mostra_a_data(repo):
    p = (await repo.posts())[0]
    p.estado, p.agendado_para = "agendado", "2026-12-18T19:00:00-03:00"
    await repo.gravar_post(p)
    t = await ferr("feed_em_andamento").executar(Redis())
    assert "18/12 às 19:00" in t
    p.estado, p.permalink = "publicado", "https://www.instagram.com/p/XYZ/"
    await repo.gravar_post(p)
    assert "Nenhum" in await ferr("feed_em_andamento").executar(Redis())
    assert await feed.AGENTE.esperando(Redis()) == []


async def test_esperando_esquece_a_data_de_post_que_ja_foi_publicado(repo):
    redis = Redis()
    await feed.marcar_esperando(redis, "data", "endereco-a1")
    p = (await repo.posts())[0]
    p.estado = "publicado"
    await repo.gravar_post(p)
    assert await feed.AGENTE.esperando(redis) == []


async def test_botao_da_conversa_diz_publicar_no_instagram_so_com_a_publicacao_ligada(repo, monkeypatch):
    corpo, _ = await ferr("feed_publicar").botao(Redis(), post="endereco-a1")
    assert "Instagram" not in corpo
    monkeypatch.setenv("FEED_PUBLICAR", "true")
    corpo, botoes = await ferr("feed_publicar").botao(Redis(), post="endereco-a1")
    assert "Instagram" in corpo and "Este café tem endereço" in corpo and botoes == [("feed:publicar:endereco-a1", "Publicar")]
