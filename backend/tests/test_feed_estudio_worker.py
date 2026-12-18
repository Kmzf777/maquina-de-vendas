"""Estúdio de feed na VPS: configuração pelo ambiente (app/feed/estudio/worker.py), o pedido que abre a sessão
(pedido.py) e a mudança de estado do trabalho compartilhada com a rota (app/feed/trabalhos.py)."""
import json

import pytest

from app.feed import trabalhos
from app.feed.estudio import worker
from app.feed.estudio.pedido import montar_pedido
from app.feed.estudio.servico import Estudio
from app.feed.repo import RepoMemoria
from app.feed.tipos import Post, Trabalho
from tests.central_fakes import Redis

LIGADO = {"FEED_ESTUDIO_ATIVO": "true", "FEED_API_URL": "http://canastra_api:8000", "AGENTE_FEED_TOKEN": "tok-do-backend"}


# ── configuração ──

def test_desligado_sem_a_variavel_ou_com_outro_valor():
    assert worker.ativo({}) is False and worker.ativo({"FEED_ESTUDIO_ATIVO": "1"}) is False
    assert worker.ativo({"FEED_ESTUDIO_ATIVO": " TRUE "}) is True


def test_config_padrao_usa_o_token_do_backend_e_os_tetos_de_20_minutos_e_400_chamadas():
    c = worker.ler_config(LIGADO)
    assert (c.url, c.token, c.workspace, c.modelo) == ("http://canastra_api:8000", "tok-do-backend", "/workspace", None)
    assert (c.teto_s, c.teto_voltas, c.intervalo_s) == (20 * 60, 400, 30)


def test_config_le_as_opcionais_e_ignora_valor_invalido():
    c = worker.ler_config({**LIGADO, "FEED_API_TOKEN": "tok-proprio", "FEED_ESTUDIO_MODELO": " claude-sonnet-4-5 ",
                           "FEED_ESTUDIO_TETO_MIN": "8", "FEED_ESTUDIO_TETO_VOLTAS": "120", "FEED_ESTUDIO_INTERVALO_S": "abc",
                           "FEED_ESTUDIO_WORKSPACE": "/srv/conteudo"})
    assert (c.token, c.modelo, c.teto_s, c.teto_voltas, c.intervalo_s, c.workspace) == ("tok-proprio", "claude-sonnet-4-5", 480, 120, 30, "/srv/conteudo")
    assert worker.ler_config({**LIGADO, "FEED_ESTUDIO_TETO_MIN": "-3"}).teto_s == 20 * 60


def test_config_incompleta_diz_o_que_falta_sem_mostrar_valores():
    with pytest.raises(worker.ConfigIncompleta) as e:
        worker.ler_config({"FEED_ESTUDIO_ATIVO": "true", "AGENTE_FEED_TOKEN": "tok-do-backend"})
    assert "FEED_API_URL" in str(e.value) and "tok-do-backend" not in str(e.value)
    with pytest.raises(worker.ConfigIncompleta) as e:
        worker.ler_config({"FEED_ESTUDIO_ATIVO": "true", "FEED_API_URL": "http://canastra_api:8000"})
    assert "AGENTE_FEED_TOKEN" in str(e.value)


def test_montar_liga_o_laco_com_o_token_como_segredo():
    estudio = worker.montar(Redis(), RepoMemoria(), LIGADO)
    assert isinstance(estudio, Estudio)
    assert estudio.segredos == ["tok-do-backend"] and estudio.workspace == "/workspace"
    assert estudio.teto_s == 1200 and estudio.teto_voltas == 400


# ── o pedido ──

def test_pedido_de_post_novo_manda_ler_o_manual_e_fecha_com_o_enviar():
    p = montar_pedido(Trabalho(id="c1", post=None, tipo="criar", texto="  post sobre a florada  "))
    assert "instagram/feed/ESTUDIO.md" in p and "<pedido>\npost sobre a florada\n</pedido>" in p
    assert "python instagram/feed/estudio.py enviar instagram/feed/posts/<id> --trabalho c1" in p
    assert "ERRO:" in p


def test_pedido_de_ajuste_localiza_o_post_e_mexe_so_no_que_foi_pedido():
    p = montar_pedido(Trabalho(id="a1", post="endereco-a1", tipo="ajuste", texto="selo menor"))
    assert "python instagram/feed/estudio.py localizar endereco-a1" in p
    assert "python instagram/feed/estudio.py enviar <pasta do post> --trabalho a1" in p
    assert "Mexa só no que foi pedido" in p


def test_pedido_avisa_que_na_vps_nao_ha_navegador_logado_nem_chatgpt():
    for t in (Trabalho(id="c1", post=None, tipo="criar", texto="x"), Trabalho(id="a1", post="p", tipo="ajuste", texto="x")):
        p = montar_pedido(t)
        assert "não existe navegador" in p and "ChatGPT" in p and "WebSearch" in p and "WebFetch" in p


# ── mudança de estado compartilhada com a rota ──

async def _base():
    repo, redis = RepoMemoria(), Redis()
    await repo.gravar_post(Post(id="endereco-a1", titulo="Este café tem endereço", estado="ajuste", versao=2))
    await repo.gravar_trabalho(Trabalho(id="t1", post="endereco-a1", tipo="ajuste", texto="número menor"))
    return repo, redis


def _avisos(redis):
    return [json.loads(x) for x in dict.get(redis, "feed:eventos", [])]


async def test_mudar_estado_grava_e_poe_o_aviso_na_fila_do_robo():
    repo, redis = await _base()
    t = await trabalhos.mudar_estado(repo, redis, "t1", "em_andamento")
    assert t.estado == "em_andamento" and (await repo.trabalhos())[0].estado == "em_andamento"
    assert len(_avisos(redis)) == 1 and _avisos(redis)[0]["tipo"] == "aviso" and "começou a ajustar" in _avisos(redis)[0]["texto"]
    await trabalhos.mudar_estado(repo, redis, "t1", "em_andamento")      # repetido: não avisa de novo
    assert len(_avisos(redis)) == 1
    await trabalhos.mudar_estado(repo, redis, "t1", "erro", "o render falhou")
    assert (await repo.posts())[0].estado == "revisao" and (await repo.trabalhos())[0].erro == "o render falhou"
    assert "o render falhou" in _avisos(redis)[-1]["texto"]


async def test_mudar_estado_calado_grava_sem_avisar():
    repo, redis = await _base()
    await trabalhos.mudar_estado(repo, redis, "t1", "em_andamento", com_aviso=False)
    assert (await repo.trabalhos())[0].estado == "em_andamento" and _avisos(redis) == []


async def test_mudar_estado_recusa_com_o_codigo_do_contrato():
    repo, redis = await _base()
    await repo.gravar_trabalho(Trabalho(id="t2", post=None, tipo="criar", texto="y", estado="feito"))
    for tid, estado, mensagem, status in [("nao-existe", "em_andamento", "", 404), ("t1", "feito", "", 422),
                                          ("t1", "erro", "  ", 422), ("t2", "em_andamento", "", 409)]:
        with pytest.raises(trabalhos.ErroTrabalho) as e:
            await trabalhos.mudar_estado(repo, redis, tid, estado, mensagem)
        assert e.value.status == status and e.value.codigo and e.value.mensagem
    assert _avisos(redis) == []


# ── o motor da sessão (FEED_ESTUDIO_MOTOR) ──

def test_motor_padrao_e_o_gemini_e_o_claude_e_opcao():
    assert worker.ler_config(LIGADO).motor == "gemini"
    assert worker.ler_config({**LIGADO, "FEED_ESTUDIO_MOTOR": " Claude "}).motor == "claude"
    with pytest.raises(worker.ConfigIncompleta) as e:
        worker.ler_config({**LIGADO, "FEED_ESTUDIO_MOTOR": "gpt"})
    assert "FEED_ESTUDIO_MOTOR" in str(e.value) and "gemini" in str(e.value) and "claude" in str(e.value)


def test_teto_de_gasto_por_trabalho_tem_padrao_e_pode_ser_mudado():
    assert worker.ler_config(LIGADO).teto_usd == 1.5
    assert worker.ler_config({**LIGADO, "FEED_ESTUDIO_TETO_USD": "0.4"}).teto_usd == 0.4


def test_montar_com_o_gemini_diz_o_nome_do_motor_ao_laco_e_nao_precisa_do_claude():
    estudio = worker.montar(Redis(), RepoMemoria(), {**LIGADO, "GEMINI_API_KEY": "chave-g"})
    assert estudio.nome_motor == "Gemini" and "chave-g" in estudio.segredos and "tok-do-backend" in estudio.segredos
    estudio = worker.montar(Redis(), RepoMemoria(), {**LIGADO, "FEED_ESTUDIO_MOTOR": "claude"})
    assert estudio.nome_motor == "Claude (assinatura)"        # sem ANTHROPIC_API_KEY, roda pelo login da assinatura


def test_a_chave_da_anthropic_so_chega_a_sessao_quando_o_motor_e_o_claude():
    env = {**LIGADO, "ANTHROPIC_API_KEY": "sk-ant-123", "GEMINI_API_KEY": "chave-g"}
    c = worker.ler_config({**env, "FEED_ESTUDIO_MOTOR": "claude"})
    assert worker.extras_da_sessao(c, env) == {"FEED_API_URL": "http://canastra_api:8000", "FEED_API_TOKEN": "tok-do-backend",
                                               "ANTHROPIC_API_KEY": "sk-ant-123"}
    assert worker.extras_da_sessao(worker.ler_config(env), env) == {"FEED_API_URL": "http://canastra_api:8000", "FEED_API_TOKEN": "tok-do-backend"}
    sem = {**LIGADO, "FEED_ESTUDIO_MOTOR": "claude"}
    assert "ANTHROPIC_API_KEY" not in worker.extras_da_sessao(worker.ler_config(sem), sem)     # sem a chave vale o login do CLI


def test_credito_da_anthropic_esgotado_pede_pausa_de_limite():
    from app.feed.estudio.sessao import motivo_de_pausa
    assert motivo_de_pausa("API Error: 400 Your credit balance is too low to access the Anthropic API") == "limite"
