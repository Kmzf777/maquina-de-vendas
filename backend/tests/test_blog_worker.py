"""Automação do blog: o robô (worker) — eventos do Rafael, seleção diária e data do agendamento."""
import json
from datetime import datetime, timedelta, timezone

from app.blog import central as blog_central, janela
from app.blog.fluxo import FluxoBlog
from app.blog.repo import RepoMemoria
from app.blog.tipos import Proposta, Video
from app.blog.worker import BRT, Robo, ler_data
from tests.test_blog_fluxo import Fakes, ate_revisao
from tests.test_blog_whatsapp import Provider

AGORA = datetime(2026, 12, 5, 12, 0, tzinfo=BRT)


class Redis(dict):
    """O FakeRedis do conftest não tem lpop; este cobre o que o robô usa."""

    async def get(self, k): return super().get(k)
    async def set(self, k, v, ex=None, **_): self[k] = v
    async def delete(self, *ks): [self.pop(k, None) for k in ks]
    async def rpush(self, k, *vs): self.setdefault(k, []).extend(vs)
    async def lrange(self, k, a, b): return list(super().get(k, []))
    async def lpop(self, k):
        lst = super().get(k) or []
        return lst.pop(0) if lst else None


def montar(agora=AGORA):
    f = Fakes()
    repo = RepoMemoria()
    fluxo = FluxoBlog(repo=repo, shopify=f, youtube=f, redator=f, transcritor=f, pesquisador=f, loja="canastra-teste.myshopify.com",
                      dominio="cafecanastra.com", autor="Rafael", agora=lambda: agora)
    redis, p = Redis(), Provider()
    m = janela.Mensageiro(redis, p, "553498861441", "modelo_util", agora=lambda: agora)
    robo = Robo(redis=redis, fluxo=fluxo, mensageiro=m, repo=repo, fontes=[], agora=lambda: agora)
    return robo, repo, fluxo, redis, p


def test_ler_data():
    assert ler_data("10/12 09:00", AGORA) == datetime(2026, 12, 10, 9, 0, tzinfo=BRT)
    assert ler_data("10/01 9h30", AGORA) == datetime(2027, 1, 10, 9, 30, tzinfo=BRT)
    assert ler_data("amanhã", AGORA) is None
    assert ler_data("31/02 10:00", AGORA) is None


async def test_selecao_diaria_manda_proposta_uma_vez_e_so_depois_das_7h(monkeypatch):
    cedo, repo, *_ = montar(datetime(2026, 12, 5, 6, 0, tzinfo=BRT))
    vids = [Video(id=f"instagram:{i}", rede="instagram", id_rede=i, url=f"https://www.instagram.com/reel/{i}/", tema="cafe-coado",
                  views=1000 * n, curtidas=10, saves=5, shares=2, comentarios=1, tipo_conteudo="dica", valor_blog=8, publicado_em="2026-11-01T12:00:00+00:00") for n, i in enumerate("abc", 1)]
    await repo.gravar_videos(vids)
    await janela.registrar_entrada(cedo.redis, datetime(2026, 12, 5, 5, 0, tzinfo=BRT))
    await cedo.selecao_diaria()
    assert await repo.guias() == []

    robo, repo, _, redis, p = montar()
    await repo.gravar_videos(vids)
    await janela.registrar_entrada(redis, AGORA - timedelta(hours=1))
    await robo.selecao_diaria()
    await robo.selecao_diaria()
    # Desde 10/12/2026: o vídeo de curiosidade mais forte do acervo vira post só dele, e o tema com 3+ vira guia.
    assert sorted(g.tipo for g in await repo.guias()) == ["novo", "video"]
    assert [e[0] for e in p.enviados] == ["botoes", "botoes"] and any("Proposta de guia" in e[2] for e in p.enviados)


async def test_botao_fazer_e_avanco_ate_o_esboco():
    robo, repo, fluxo, redis, p = montar()
    await janela.registrar_entrada(redis, AGORA)
    await repo.gravar_videos([Video(id="instagram:a", rede="instagram", id_rede="a", url="https://www.instagram.com/reel/a/", tema="cafe-coado")])
    g = await fluxo.criar_guia(Proposta("cafe-coado", "novo", ["instagram:a"]))
    await redis.rpush(blog_central.FILA, json.dumps({"tipo": "botao", "op": "fazer", "guia": g.id, "texto": None}))
    await robo.volta()
    assert (await fluxo.guia(g.id)).estado == "esboco"
    assert p.enviados[-1][0] == "botoes" and "Esboço para aprovar" in p.enviados[-1][2]
    assert await blog_central.esperando_marcado(redis) == {"tipo": "ajuste", "guia": g.id}


async def test_texto_de_ajuste_limpa_o_esperando():
    robo, repo, fluxo, redis, p = montar()
    await janela.registrar_entrada(redis, AGORA)
    gid = await ate_revisao(repo, fluxo)
    await blog_central.marcar_esperando(redis, "ajuste", gid)
    await robo.tratar({"tipo": "ajuste", "guia": gid, "texto": "troque o título"})
    assert (await fluxo.guia(gid)).estado == "redigindo"
    assert await blog_central.esperando_marcado(redis) is None


async def test_agendar_pede_data_e_agenda():
    robo, repo, fluxo, redis, p = montar()
    await janela.registrar_entrada(redis, AGORA)
    gid = await ate_revisao(repo, fluxo)
    await robo.tratar({"tipo": "botao", "op": "agendar", "guia": gid})
    assert await blog_central.esperando_marcado(redis) == {"tipo": "data", "guia": gid}
    await robo.tratar({"tipo": "data", "guia": gid, "texto": "amanhã cedo"})
    assert "Não entendi a data" in p.enviados[-1][2]
    await robo.tratar({"tipo": "data", "guia": gid, "texto": "10/12 09:00"})
    assert (await fluxo.guia(gid)).estado == "agendado"


async def test_publicar_recusado_explica_e_continua_esperando_ajuste():
    robo, repo, fluxo, redis, p = montar()
    await janela.registrar_entrada(redis, AGORA)
    gid = await ate_revisao(repo, fluxo)
    fluxo.shopify.corpo_loja = "<p>[VERIFICAR]</p>"
    await robo.tratar({"tipo": "botao", "op": "publicar", "guia": gid})
    assert "⚠️" in p.enviados[-1][2] and "VERIFICAR" in p.enviados[-1][2]
    assert await blog_central.esperando_marcado(redis) == {"tipo": "ajuste", "guia": gid}


async def test_pausado_nao_coleta_nem_avanca_mas_trata_cliques():
    robo, repo, fluxo, redis, p = montar()
    await janela.registrar_entrada(redis, AGORA)
    await repo.gravar_videos([Video(id="instagram:a", rede="instagram", id_rede="a", url="https://www.instagram.com/reel/a/", tema="cafe-coado")])
    g = await fluxo.criar_guia(Proposta("cafe-coado", "novo", ["instagram:a"]))
    await redis.set(blog_central.CHAVE_PAUSADO, "1")
    await redis.rpush(blog_central.FILA, json.dumps({"tipo": "botao", "op": "fazer", "guia": g.id, "texto": None}))
    await robo.volta()
    assert (await fluxo.guia(g.id)).estado == "transcrevendo"  # aceitou o clique, mas não avançou
    assert await redis.get(robo_selecao_chave()) is None  # não fez a coleta do dia


def robo_selecao_chave():
    from app.blog.worker import CHAVE_SELECAO
    return CHAVE_SELECAO


async def test_volta_do_blog_nao_manda_pulso():
    robo, repo, fluxo, redis, p = montar()
    await janela.registrar_entrada(redis, AGORA - timedelta(hours=21))
    await robo.volta()
    assert all(janela.TEXTO_PULSO not in str(e) for e in p.enviados)
