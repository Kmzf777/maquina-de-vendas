"""Agente de feed: o robô (prévia no WhatsApp, cliques e pedidos do Rafael). Nada vai ao Instagram nesta fatia."""
import json
from datetime import datetime, timedelta, timezone

from app.central import janela
from app.feed import central as feed_central
from app.feed.recebimento import receber_post
from app.feed.repo import RepoMemoria
from app.feed.worker import Robo
from tests.central_fakes import ADMIN, Provider, Redis

BRT = timezone(timedelta(hours=-3))
AGORA = datetime(2026, 12, 15, 12, 0, tzinfo=BRT)
META = {"id": "endereco-a1", "titulo": "Este café tem endereço", "tipo": "origem", "linha": "consumo",
        "legenda": "Vira o pacote.", "laudo": {"reprovadas": [], "verificar": 0}}
ARQS = {"prancha.png": b"PRANCHA", "01.png": b"UM", "02.png": b"DOIS"}


async def montar(com_post=True):
    redis, p, repo = Redis(), Provider(), RepoMemoria()
    await janela.registrar_entrada(redis, AGORA - timedelta(hours=1))
    m = janela.Prefixado(janela.Mensageiro(redis, p, ADMIN, "modelo_util", agora=lambda: AGORA), feed_central.AGENTE.rotulo)
    robo = Robo(redis=redis, mensageiro=m, repo=repo, agora=lambda: AGORA)
    if com_post:
        await receber_post(repo, META, ARQS, AGORA)
    return robo, repo, redis, p


async def evento(redis, **e):
    await redis.rpush(feed_central.FILA, json.dumps(e))


async def post(repo):
    return (await repo.posts())[0]


async def test_post_recebido_vira_previa_com_prancha_capa_e_botoes_uma_vez_so():
    robo, repo, _, p = await montar()
    await robo.volta()
    await robo.volta()
    assert [x[0] for x in p.enviados] == ["imagem", "imagem", "botoes"]
    assert "Este café tem endereço" in p.enviados[0][2]
    corpo, botoes = p.enviados[2][2], p.enviados[2][3]
    assert corpo.startswith("🖼️ Feed: ") and "Este café tem endereço" in corpo
    assert [t for _, t in botoes] == ["Publicar", "Agendar", "Descartar"]
    assert (await post(repo)).estado == "revisao"


async def test_publicar_so_registra_a_aprovacao_e_avisa_que_nada_foi_postado():
    robo, repo, redis, p = await montar()
    await robo.volta()
    await evento(redis, tipo="botao", op="publicar", post="endereco-a1", texto=None)
    await robo.volta()
    assert (await post(repo)).estado == "aprovado"
    ultimo = p.enviados[-1]
    assert ultimo[0] == "texto" and "ainda não está ligada" in ultimo[2] and "Este café tem endereço" in ultimo[2]


async def test_descartar_tira_o_post_do_que_esta_esperando():
    robo, repo, redis, p = await montar()
    await robo.volta()
    await evento(redis, tipo="botao", op="descartar", post="endereco-a1", texto=None)
    await robo.volta()
    assert (await post(repo)).estado == "descartado"
    assert "Descartado" in p.enviados[-1][2]


async def test_ajuste_vira_trabalho_pendente_para_o_estudio():
    robo, repo, redis, p = await montar()
    await robo.volta()
    antes = len(p.enviados)
    await evento(redis, tipo="ajuste", op=None, post="endereco-a1", texto="lâmina 2 com o número menor")
    await robo.volta()
    ts = await repo.trabalhos()
    assert [(t.post, t.tipo, t.texto, t.estado) for t in ts] == [("endereco-a1", "ajuste", "lâmina 2 com o número menor", "pendente")]
    assert (await post(repo)).estado == "ajuste"
    assert len(p.enviados) == antes  # quem confirma o pedido ao Rafael é a central, não o robô


async def test_agendar_pergunta_a_data_e_a_data_so_registra():
    robo, repo, redis, p = await montar()
    await robo.volta()
    await evento(redis, tipo="botao", op="agendar", post="endereco-a1", texto=None)
    await robo.volta()
    assert "DD/MM" in p.enviados[-1][2]
    assert (await feed_central.esperando_marcado(redis)) == {"tipo": "data", "post": "endereco-a1"}
    await evento(redis, tipo="data", op=None, post="endereco-a1", texto="18/12 19:00")
    await robo.volta()
    x = await post(repo)
    assert x.estado == "agendado" and x.agendado_para.startswith("2026-12-18T19:00")
    assert "18/12" in p.enviados[-1][2] and "ainda não está ligada" in p.enviados[-1][2]
    assert await feed_central.esperando_marcado(redis) is None


async def test_data_que_nao_da_para_ler_pede_de_novo_e_nao_muda_o_post():
    robo, repo, redis, p = await montar()
    await robo.volta()
    await evento(redis, tipo="data", op=None, post="endereco-a1", texto="semana que vem")
    await robo.volta()
    assert (await post(repo)).estado == "revisao"
    assert "DD/MM" in p.enviados[-1][2]


async def test_clique_em_post_ja_decidido_ou_que_nao_existe_so_avisa():
    robo, repo, redis, p = await montar()
    await robo.volta()
    await evento(redis, tipo="botao", op="descartar", post="endereco-a1", texto=None)
    await evento(redis, tipo="botao", op="publicar", post="endereco-a1", texto=None)
    await evento(redis, tipo="botao", op="publicar", post="nao-existe", texto=None)
    await robo.volta()
    assert (await post(repo)).estado == "descartado"
    assert "já foi descartado" in p.enviados[-2][2]
    assert "não encontrei" in p.enviados[-1][2].lower()


async def test_arquivo_que_sumiu_vira_erro_avisado_uma_vez():
    robo, repo, _, p = await montar()
    repo.arquivos.clear()
    await robo.volta()
    await robo.volta()
    assert (await post(repo)).estado == "erro"
    assert [x[0] for x in p.enviados] == ["texto"]
