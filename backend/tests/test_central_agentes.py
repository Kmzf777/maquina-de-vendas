"""O blog e a central como agentes: ferramentas, esperando, pausa e botões."""
import json
from datetime import datetime, timezone

import pytest

from app.blog import central as blog
from app.blog.repo import RepoMemoria
from app.blog.tipos import Guia
from app.blog.whatsapp import botao_id
from app.central import agente as central
from app.central import registro
from tests.central_fakes import Redis

G = Guia(id="cafe-coado-k3x9", tema="cafe-coado", tipo="novo", estado="revisao", videos=["instagram:a"],
         criado_em="2026-12-05T10:00:00+00:00", atualizado_em="2026-12-05T10:00:00+00:00")
P = Guia(id="moka-a1", tema="cafe-coado", tipo="video", estado="esbocando", videos=["instagram:b"], assunto="Moka",
         criado_em="2026-12-05T10:00:00+00:00", atualizado_em="2026-12-05T10:00:00+00:00")


@pytest.fixture
def repo(monkeypatch):
    r = RepoMemoria()
    monkeypatch.setattr(blog, "_repo", lambda: r)
    return r


def ferr(nome):
    return registro.ferramenta(nome, [blog.AGENTE, central.AGENTE])[1]


def test_contrato_valido_e_ativo_pelo_env(monkeypatch):
    registro.validar([central.AGENTE, blog.AGENTE])
    monkeypatch.setenv("BLOG_ATIVO", "false")
    assert blog.AGENTE.ativo() is False
    monkeypatch.setenv("BLOG_ATIVO", "true")
    assert blog.AGENTE.ativo() is True
    monkeypatch.setenv("CENTRAL_ATIVO", "true")
    assert central.AGENTE.ativo() is True


def test_botao_do_blog_vira_evento_da_fila():
    assert blog.AGENTE.evento_do_botao(botao_id("publicar", G.id)) == {"tipo": "botao", "op": "publicar", "guia": G.id, "texto": None}
    assert blog.AGENTE.evento_do_botao("blog:inventado:x") is None
    assert central.AGENTE.evento_do_botao("central:Pausar o blog") == {"tipo": "texto", "texto": "Pausar o blog"}


async def test_em_andamento_e_esperando_ok(repo):
    await repo.gravar_guia(G)
    await repo.gravar_guia(P)
    redis = Redis()
    andamento = await ferr("blog_em_andamento").executar(redis)
    assert G.id in andamento and "Moka" in andamento
    ok = await ferr("blog_esperando_ok").executar(redis)
    assert G.id in ok and "Moka" not in ok


async def test_pausar_retomar_e_esperando(repo):
    await repo.gravar_guia(G)
    redis = Redis()
    assert "Pausei" in await ferr("blog_pausar").executar(redis)
    assert await blog.pausado(redis) is True
    await blog.marcar_esperando(redis, "ajuste", G.id)
    esp = await blog.AGENTE.esperando(redis)
    assert any(G.id in e for e in esp) and any("pausado" in e for e in esp)
    assert "Retomei" in await ferr("blog_retomar").executar(redis)
    assert await blog.pausado(redis) is False


async def test_ajustar_e_agendar_poem_evento_na_fila_do_blog(repo):
    redis = Redis()
    await ferr("blog_ajustar").executar(redis, guia=G.id, texto="troque o título")
    await ferr("blog_agendar").executar(redis, guia=G.id, data="12/12 09:00")
    eventos = [json.loads(x) for x in await redis.lrange(blog.FILA, 0, -1)]
    assert eventos == [{"tipo": "ajuste", "op": None, "guia": G.id, "texto": "troque o título"},
                       {"tipo": "data", "op": None, "guia": G.id, "texto": "12/12 09:00"}]


async def test_publicar_e_descartar_so_devolvem_botao(repo):
    await repo.gravar_guia(G)
    redis = Redis()
    corpo, botoes = await ferr("blog_publicar").botao(redis, guia=G.id)
    assert botoes == [(botao_id("publicar", G.id), "Publicar agora")] and "Confirma" in corpo
    corpo, botoes = await ferr("blog_descartar").botao(redis, guia=G.id)
    assert botoes == [(botao_id("descartar", G.id), "Descartar")]
    assert await redis.lrange(blog.FILA, 0, -1) == []  # nada executado


async def test_custos_do_blog_e_da_central(repo, monkeypatch):
    from app.blog.custos import Medidor
    m = Medidor(repo, agora=lambda: datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc))
    await m.tokens(None, "gemini-3.8-flash", 1_000_000, 0)
    await m.tokens(None, "gemini-3.8-flash", 1_000_000, 0, item="central_gemini")
    async def cot(): return 5.0
    monkeypatch.setattr("app.blog.custos.cotacao", cot)
    monkeypatch.setattr(central, "_repo", lambda: repo)
    t_blog = await ferr("blog_custo_do_mes").executar(Redis(), mes="2026-12")
    assert "R$ 3,75" in t_blog  # só o do blog: US$ 0,75 × 5
    t_central = await ferr("central_custo_do_mes").executar(Redis(), mes="2026-12")
    assert "R$ 3,75" in t_central and "R$ 7,50" in t_central  # central e total
