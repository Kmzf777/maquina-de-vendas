"""Agente de feed: o robô (prévia no WhatsApp, cliques e pedidos do Rafael, publicação e agendamento).

Sem publicador (FEED_PUBLICAR desligado) nada vai ao Instagram: publicar e agendar só registram a decisão."""
import json
from datetime import datetime, timedelta, timezone

import pytest

from app.central import janela
from app.feed import central as feed_central
from app.feed.recebimento import receber_post
from app.feed.repo import RepoMemoria
from app.feed.instagram import ErroInstagram
from app.feed.worker import Robo, ler_data
from tests.central_fakes import ADMIN, Provider, Redis

BRT = timezone(timedelta(hours=-3))
AGORA = datetime(2026, 12, 15, 12, 0, tzinfo=BRT)
META = {"id": "endereco-a1", "titulo": "Este café tem endereço", "tipo": "origem", "linha": "consumo",
        "legenda": "Vira o pacote.", "laudo": {"reprovadas": [], "verificar": 0}}
ARQS = {"prancha.png": b"PRANCHA", "01.png": b"UM", "02.png": b"DOIS", "01.jpg": b"UM-J", "02.jpg": b"DOIS-J"}
LINK = "https://www.instagram.com/p/XYZ/"


class Publicador:
    """O cliente da Meta falso: guarda o que recebeu e devolve o link ou levanta o erro pedido."""

    def __init__(self, erro=None, permalink=LINK):
        self.erro, self.permalink, self.chamadas = erro, permalink, []

    async def publicar(self, jpegs, legenda):
        self.chamadas.append((list(jpegs), legenda))
        if self.erro:
            raise self.erro
        return {"id": "17900000000000001", "permalink": self.permalink}


class Relogio:
    def __init__(self, t=AGORA): self.t = t
    def __call__(self): return self.t


async def montar(com_post=True, publicador=None, relogio=None, meta=META, arqs=ARQS):
    redis, p, repo = Redis(), Provider(), RepoMemoria()
    agora = relogio or (lambda: AGORA)
    await janela.registrar_entrada(redis, AGORA - timedelta(hours=1))
    m = janela.Prefixado(janela.Mensageiro(redis, p, ADMIN, "modelo_util", agora=agora), feed_central.AGENTE.rotulo)
    robo = Robo(redis=redis, mensageiro=m, repo=repo, agora=agora, publicador=publicador)
    if com_post:
        await receber_post(repo, meta, arqs, AGORA)
    return robo, repo, redis, p


async def clicar(robo, redis, op="publicar"):
    await evento(redis, tipo="botao", op=op, post="endereco-a1", texto=None)
    await robo.volta()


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


# ── fatia 2: avisos do estúdio ──

async def test_aviso_do_estudio_chega_ao_rafael_com_o_rotulo_do_feed():
    robo, repo, redis, p = await montar(com_post=False)
    await evento(redis, tipo="aviso", texto="🛠️ O estúdio começou a ajustar o post “Este café tem endereço”.")
    await robo.volta()
    assert p.enviados == [("texto", ADMIN, "🖼️ Feed: 🛠️ O estúdio começou a ajustar o post “Este café tem endereço”.")]


# ── fatia 3: publicação ──

async def test_publicar_ligado_posta_os_jpegs_com_a_legenda_e_manda_o_link():
    pub = Publicador()
    robo, repo, redis, p = await montar(publicador=pub)
    await robo.volta()
    await clicar(robo, redis)
    assert pub.chamadas == [([b"UM-J", b"DOIS-J"], "Vira o pacote.")]
    x = await post(repo)
    assert (x.estado, x.permalink, x.publicado_em, x.erro) == ("publicado", LINK, AGORA.isoformat(), None)
    ultimo = p.enviados[-1]
    assert ultimo[0] == "texto" and LINK in ultimo[2] and "Este café tem endereço" in ultimo[2] and "Publicado" in ultimo[2]
    assert "—" not in ultimo[2]


async def test_dois_cliques_seguidos_publicam_uma_vez_so():
    pub = Publicador()
    robo, repo, redis, p = await montar(publicador=pub)
    await robo.volta()
    await evento(redis, tipo="botao", op="publicar", post="endereco-a1", texto=None)
    await evento(redis, tipo="botao", op="publicar", post="endereco-a1", texto=None)
    await robo.volta()
    await clicar(robo, redis)
    assert len(pub.chamadas) == 1
    assert "já foi publicado" in p.enviados[-1][2] and LINK in p.enviados[-1][2]


async def test_o_post_fica_como_publicando_enquanto_a_meta_trabalha():
    visto = []

    class Lento(Publicador):
        async def publicar(self, jpegs, legenda):
            visto.append((await post(repo)).estado)
            return await super().publicar(jpegs, legenda)

    robo, repo, redis, p = await montar(publicador=Lento())
    await robo.volta()
    await clicar(robo, redis)
    assert visto == ["publicando"]


@pytest.mark.parametrize("meta,arqs,trecho", [
    ({**META, "laudo": {"reprovadas": ["02"], "verificar": 0}}, ARQS, "lâmina 02"),
    ({**META, "laudo": {"reprovadas": [], "verificar": 2}}, ARQS, "[VERIFICAR]"),
    ({**META, "legenda": "   "}, ARQS, "legenda está vazia"),
    ({**META, "legenda": "O café tem 84 pontos [VERIFICAR]."}, ARQS, "[VERIFICAR]"),
])
async def test_portoes_recusam_e_explicam_sem_chamar_a_meta(meta, arqs, trecho):
    pub = Publicador()
    robo, repo, redis, p = await montar(publicador=pub, meta=meta, arqs=arqs)
    await robo.volta()
    await clicar(robo, redis)
    assert pub.chamadas == []
    assert (await post(repo)).estado == "revisao"
    assert trecho in p.enviados[-1][2] and "Este café tem endereço" in p.enviados[-1][2]


async def test_post_da_versao_antiga_do_estudio_sem_jpeg_nao_e_publicado():
    pub = Publicador()
    robo, repo, redis, p = await montar(publicador=pub)
    await robo.volta()
    x = await post(repo)
    x.laminas_jpg = []
    await repo.gravar_post(x)
    await clicar(robo, redis)
    assert pub.chamadas == [] and (await post(repo)).estado == "revisao"
    assert "JPEG" in p.enviados[-1][2]


async def test_falha_da_meta_volta_para_revisao_guarda_o_erro_e_avisa_o_motivo():
    pub = Publicador(erro=ErroInstagram("a Meta recusou a lâmina 2: formato de imagem não aceito"))
    robo, repo, redis, p = await montar(publicador=pub)
    await robo.volta()
    await clicar(robo, redis)
    x = await post(repo)
    assert x.estado == "revisao" and "formato de imagem" in x.erro and x.permalink is None
    msg = p.enviados[-1][2]
    assert "formato de imagem não aceito" in msg and "Este café tem endereço" in msg and "nada foi postado" in msg.lower()
    # depois de arrumado, um novo clique tenta de novo
    pub.erro = None
    await clicar(robo, redis)
    assert (await post(repo)).estado == "publicado" and (await post(repo)).erro is None


async def test_falha_sem_saber_se_saiu_para_com_erro_e_nunca_publica_de_novo_sozinho():
    pub = Publicador(erro=ErroInstagram("a Meta não respondeu ao pedido de publicação", incerto=True))
    robo, repo, redis, p = await montar(publicador=pub)
    await robo.volta()
    await clicar(robo, redis)
    assert (await post(repo)).estado == "erro"
    assert "confira o perfil" in p.enviados[-1][2].lower() and "Este café tem endereço" in p.enviados[-1][2]
    pub.erro = None
    await clicar(robo, redis)
    assert len(pub.chamadas) == 1 and (await post(repo)).estado == "erro"


async def test_falha_ao_ler_o_jpeg_guardado_volta_para_revisao_sem_chamar_a_meta():
    pub = Publicador()
    robo, repo, redis, p = await montar(publicador=pub)
    await robo.volta()
    del repo.arquivos["endereco-a1/v1/02.jpg"]
    await clicar(robo, redis)
    assert pub.chamadas == [] and (await post(repo)).estado == "revisao"
    assert "Este café tem endereço" in p.enviados[-1][2]


async def test_post_encontrado_como_publicando_ao_subir_vira_erro_com_aviso_e_nao_e_republicado():
    pub = Publicador()
    robo, repo, redis, p = await montar(publicador=pub)
    x = await post(repo)
    x.estado = "publicando"
    await repo.gravar_post(x)
    await robo.volta()
    await robo.volta()
    assert pub.chamadas == [] and (await post(repo)).estado == "erro"
    avisos = [e for e in p.enviados if e[0] == "texto"]
    assert len(avisos) == 1 and "confira o perfil" in avisos[0][2].lower() and "Este café tem endereço" in avisos[0][2]
    await clicar(robo, redis)
    assert pub.chamadas == []


async def test_clique_em_post_que_esta_publicando_so_avisa():
    pub = Publicador()
    robo, repo, redis, p = await montar(publicador=pub)
    await robo.volta()          # primeira volta: recupera interrompidos e manda a prévia
    x = await post(repo)
    x.estado = "publicando"
    await repo.gravar_post(x)
    await clicar(robo, redis)
    assert pub.chamadas == [] and (await post(repo)).estado == "publicando"
    assert "já está sendo publicado" in p.enviados[-1][2]


# ── fatia 3: agendamento ──

async def test_agendado_e_publicado_sozinho_quando_a_hora_chega():
    pub, relogio = Publicador(), Relogio()
    robo, repo, redis, p = await montar(publicador=pub, relogio=relogio)
    await robo.volta()
    await evento(redis, tipo="data", op=None, post="endereco-a1", texto="15/12 19:00")
    await robo.volta()
    x = await post(repo)
    assert x.estado == "agendado" and x.agendado_para.startswith("2026-12-15T19:00")
    assert "15/12 às 19:00" in p.enviados[-1][2] and "ainda não está ligada" not in p.enviados[-1][2]
    relogio.t = AGORA + timedelta(hours=6, minutes=59)
    await robo.volta()
    assert pub.chamadas == [] and (await post(repo)).estado == "agendado"
    relogio.t = AGORA + timedelta(hours=7, minutes=1)
    await robo.volta()
    await robo.volta()
    assert len(pub.chamadas) == 1
    x = await post(repo)
    assert (x.estado, x.permalink) == ("publicado", LINK)
    assert LINK in p.enviados[-1][2]


async def test_agendado_vencido_com_a_publicacao_desligada_so_fica_registrado():
    relogio = Relogio()
    robo, repo, redis, p = await montar(relogio=relogio)
    await robo.volta()
    await evento(redis, tipo="data", op=None, post="endereco-a1", texto="15/12 19:00")
    await robo.volta()
    antes = len(p.enviados)
    relogio.t = AGORA + timedelta(hours=8)
    await robo.volta()
    assert (await post(repo)).estado == "agendado" and len(p.enviados) == antes


async def test_agendamento_no_passado_e_recusado_na_hora():
    for pub in (None, Publicador()):
        robo, repo, redis, p = await montar(publicador=pub)
        await robo.volta()
        for data in ("15/12 10:00", "01/12/2026 09:00"):
            await evento(redis, tipo="data", op=None, post="endereco-a1", texto=data)
            await robo.volta()
            x = await post(repo)
            assert x.estado == "revisao" and x.agendado_para is None
            assert "já passou" in p.enviados[-1][2] and "Este café tem endereço" in p.enviados[-1][2]
        assert (await feed_central.esperando_marcado(redis)) == {"tipo": "data", "post": "endereco-a1"}


def test_data_sem_ano_so_pula_para_o_ano_que_vem_quando_o_mes_ja_ficou_bem_para_tras():
    assert ler_data("05/01 10:00", AGORA).isoformat().startswith("2027-01-05T10:00")
    assert ler_data("15/12 10:00", AGORA).isoformat().startswith("2026-12-15T10:00")   # hoje mais cedo: passado, quem recusa é o robô
    assert ler_data("18/12 19h00", AGORA).isoformat().startswith("2026-12-18T19:00")


async def test_post_com_pendencia_no_laudo_nao_entra_na_agenda_com_a_publicacao_ligada():
    pub = Publicador()
    robo, repo, redis, p = await montar(publicador=pub, meta={**META, "laudo": {"reprovadas": [], "verificar": 1}})
    await robo.volta()
    await clicar(robo, redis, "agendar")
    assert "[VERIFICAR]" in p.enviados[-1][2] and await feed_central.esperando_marcado(redis) is None
    await evento(redis, tipo="data", op=None, post="endereco-a1", texto="18/12 19:00")
    await robo.volta()
    assert (await post(repo)).estado == "revisao" and "[VERIFICAR]" in p.enviados[-1][2]


async def test_agendado_que_falha_na_hora_volta_para_revisao_e_nao_tenta_de_novo_sozinho():
    pub, relogio = Publicador(erro=ErroInstagram("a Meta demorou demais para processar as imagens")), Relogio()
    robo, repo, redis, p = await montar(publicador=pub, relogio=relogio)
    await robo.volta()
    await evento(redis, tipo="data", op=None, post="endereco-a1", texto="15/12 19:00")
    await robo.volta()
    relogio.t = AGORA + timedelta(hours=8)
    await robo.volta()
    await robo.volta()
    assert len(pub.chamadas) == 1 and (await post(repo)).estado == "revisao"
    assert "demorou demais" in p.enviados[-1][2]


async def test_ajuste_em_post_ja_publicado_nao_vira_trabalho():
    pub = Publicador()
    robo, repo, redis, p = await montar(publicador=pub)
    await robo.volta()
    await clicar(robo, redis)
    await evento(redis, tipo="ajuste", op=None, post="endereco-a1", texto="muda a capa")
    await robo.volta()
    assert await repo.trabalhos() == [] and "já foi publicado" in p.enviados[-1][2]


# ── resultado de 48 h ──

class Medidor(Publicador):
    def __init__(self, resultado=None, erro=None):
        super().__init__()
        self.resultado, self.erro_medir, self.medidas = resultado, erro, []

    async def medir(self, midia_id):
        self.medidas.append(midia_id)
        if self.erro_medir:
            raise self.erro_medir
        return dict(self.resultado)


NUMEROS = {"reach": 910, "views": 1500, "likes": 40, "comments": 6, "saved": 12, "shares": 9, "follows": 7, "profile_visits": 33}


async def publicado(pub):
    relogio = Relogio()
    robo, repo, redis, p = await montar(publicador=pub, relogio=relogio)
    await robo.volta()
    await clicar(robo, redis)
    assert (await post(repo)).estado == "publicado"

    async def avancar(horas, minutos=0):
        """Anda o relógio com a janela do WhatsApp aberta (o Rafael falou há pouco): o texto sai direto, sem modelo."""
        relogio.t = AGORA + timedelta(hours=horas, minutes=minutos)
        await janela.registrar_entrada(redis, relogio.t - timedelta(minutes=30))

    relogio.avancar = avancar
    return robo, repo, relogio, p


async def test_48_horas_depois_de_publicar_o_rafael_recebe_o_resultado_uma_vez():
    pub = Medidor(NUMEROS)
    robo, repo, relogio, p = await publicado(pub)
    await relogio.avancar(47)
    await robo.volta()
    assert pub.medidas == [] and (await post(repo)).resultado is None
    await relogio.avancar(48, 5)
    antes = len(p.enviados)
    await robo.volta()
    assert pub.medidas == ["17900000000000001"]
    texto = p.enviados[-1][2]
    assert len(p.enviados) == antes + 1 and texto.startswith("🖼️ Feed: ")
    for trecho in ("48 h", "Este café tem endereço", "910", "7 seguidores", "33 visitas", "9 envios", "428", LINK):
        assert trecho in texto, trecho
    salvo = await post(repo)
    assert salvo.resultado == NUMEROS and salvo.medido_em and salvo.estado == "publicado"
    await relogio.avancar(60)
    await robo.volta()
    assert len(pub.medidas) == 1 and len(p.enviados) == antes + 1


async def test_metrica_que_a_meta_nao_entregou_aparece_como_sem_dado_e_nao_como_zero():
    pub = Medidor({"reach": 300, "shares": 2})
    robo, repo, relogio, p = await publicado(pub)
    await relogio.avancar(49)
    await robo.volta()
    texto = p.enviados[-1][2]
    assert "300" in texto and "seguidores ganhos: sem dado" in texto and "0 seguidores" not in texto


async def test_medicao_que_falha_tenta_de_novo_de_hora_em_hora_e_desiste_avisando_uma_vez():
    pub = Medidor(erro=ErroInstagram("a Meta recusou ler as métricas: limite de chamadas"))
    robo, repo, relogio, p = await publicado(pub)
    antes = len(p.enviados)
    await relogio.avancar(49)
    await robo.volta()
    await robo.volta()
    assert len(pub.medidas) == 1 and len(p.enviados) == antes            # falhou calado e não insiste na mesma hora
    for h in range(1, 12):
        await relogio.avancar(49 + h, 1)
        await robo.volta()
    assert len(pub.medidas) == 6                                         # seis tentativas e para
    avisos = [x[2] for x in p.enviados[antes:]]
    assert len(avisos) == 1 and "não consegui ler o resultado" in avisos[0].lower()
    assert (await post(repo)).resultado is None


async def test_sem_publicacao_ligada_ninguem_mede():
    robo, repo, redis, p = await montar()
    await robo.volta()
    salvo = await post(repo)
    salvo.estado, salvo.midia_id, salvo.publicado_em = "publicado", "1", (AGORA - timedelta(hours=72)).isoformat()
    await repo.gravar_post(salvo)
    await robo.volta()
    assert (await post(repo)).resultado is None


async def test_com_a_janela_do_whatsapp_fechada_o_resultado_chama_pelo_modelo_e_fica_guardado():
    pub = Medidor(NUMEROS)
    robo, repo, relogio, p = await publicado(pub)
    relogio.t = AGORA + timedelta(hours=49)                               # o Rafael não fala há mais de 24 h
    await robo.volta()
    assert p.enviados[-1][0] == "template" and (await post(repo)).resultado == NUMEROS
