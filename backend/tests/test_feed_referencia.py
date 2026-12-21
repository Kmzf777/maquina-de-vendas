"""Referência do "faz um desse" (16/12/2026): o post de referência chega ao estúdio como IMAGENS.

Dois caminhos, que entregam a mesma coisa (as lâminas e a legenda da referência, guardadas no trabalho):
 - o leitor do PC do Rafael abre o link num Chrome com login e envia as lâminas pela API;
 - sem PC (desligado, sem resposta ou sem login), o Rafael manda os prints pelo WhatsApp.
O estúdio só pega o trabalho quando a referência está pronta. No fim de cada trabalho o Rafael recebe o gasto."""
import json
import os
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.central import agente, janela, registro, roteador
from app.config import settings
from app.feed import central as feed, referencia, router as rota
from app.feed.estudio.pedido import montar_pedido
from app.feed.estudio.servico import Estudio
from app.feed.estudio.sessao import ResultadoSessao
from app.feed.recebimento import receber_post
from app.feed.repo import RepoMemoria
from app.feed.tipos import Trabalho
from app.feed.whatsapp import msg_custo
from app.feed.worker import Robo
from app.webhook.parser import IncomingMessage
from tests.central_fakes import ADMIN, Provider, Redis

AGORA = datetime(2026, 12, 16, 15, 0, tzinfo=timezone.utc)
LINK = "https://www.instagram.com/p/Dgu2dJyhTOh/?igsh=abc"
PEDIDO = f"faz um desse {LINK}"
H = {"X-Agente-Token": "segredo-de-teste"}
META = {"id": "moagem-a1", "titulo": "A moagem certa", "tipo": "guia", "linha": "consumo", "legenda": "x", "laudo": {}}
ARQS = {"prancha.png": b"P", "01.png": b"1", "01.jpg": b"J"}


class Relogio:
    def __init__(self, t=AGORA): self.t = t
    def __call__(self): return self.t
    def avancar(self, s): self.t += timedelta(seconds=s)


def ferr(nome):
    return registro.ferramenta(nome, [feed.AGENTE])[1]


@pytest.fixture
def cena(monkeypatch):
    """Repositório, Redis e relógio compartilhados pela conversa (central), pela API e pelo robô."""
    repo, redis, relogio = RepoMemoria(), Redis(), Relogio()
    monkeypatch.setattr(feed, "_repo", lambda: repo)
    monkeypatch.setattr(feed, "_agora", relogio)
    monkeypatch.setattr(rota, "_repo", lambda: repo)
    monkeypatch.setattr(rota, "_agora", relogio, raising=False)
    monkeypatch.setattr(settings, "agente_feed_token", "segredo-de-teste", raising=False)
    monkeypatch.setenv("FEED_ATIVO", "true")
    monkeypatch.setenv("CENTRAL_ATIVO", "true")
    monkeypatch.setenv("BLOG_ADMIN_PHONE", ADMIN)
    monkeypatch.delenv("CENTRAL_ADMIN_PHONE", raising=False)
    app = FastAPI()
    app.state.redis = redis
    app.include_router(rota.router)
    return repo, redis, relogio, TestClient(app)


async def robo_de(repo, redis, relogio):
    p = Provider()
    p.midia = (b"JPEG-DO-PRINT", "image/jpeg")
    await janela.registrar_entrada(redis, relogio() - timedelta(minutes=5))
    m = janela.Prefixado(janela.Mensageiro(redis, p, ADMIN, "modelo_util", agora=relogio), feed.AGENTE.rotulo)
    return Robo(redis=redis, mensageiro=m, repo=repo, agora=relogio, baixar_midia=p.download_media), p


def textos(p):
    return [e[2] for e in p.enviados if e[0] == "texto"]


async def um(repo) -> Trabalho:
    ts = await repo.trabalhos()
    assert len(ts) == 1
    return ts[0]


def imagem(media="IMG1", legenda=None):
    return IncomingMessage(from_number=ADMIN, remote_jid=ADMIN, message_id="wamid.x", timestamp="1", type="image", text=legenda,
                           media_url=media, media_mime="image/jpeg")


# ── o link ──

@pytest.mark.parametrize("texto,esperado", [
    ("faz um desse https://www.instagram.com/p/Dgu2dJyhTOh/?igsh=abc", "https://www.instagram.com/p/Dgu2dJyhTOh/"),
    ("olha instagram.com/reel/AbC_1-2 que legal", "https://www.instagram.com/reel/AbC_1-2/"),
    ("https://www.instagram.com/cafecanastra/p/XYZ123/", "https://www.instagram.com/p/XYZ123/"),
    ("https://www.instagram.com/cafecanastra/", None),
    ("post sobre moagem", None),
    ("https://evil.example/instagram.com/p/XYZ123/", None),
])
def test_acha_o_link_de_post_do_instagram_e_devolve_limpo(texto, esperado):
    assert referencia.link_do_instagram(texto) == esperado


# ── pedir: PC ligado, PC desligado, prints já mandados ──

async def test_link_com_o_leitor_do_pc_ligado_espera_o_pc_e_diz_isso(cena):
    repo, redis, _, c = cena
    assert c.get("/api/agente-feed/referencias", headers=H).json() == []       # o leitor bateu ponto
    t = await ferr("feed_criar").executar(redis, pedido=PEDIDO)
    assert "PC" in t and "\n" not in t
    tr = await um(repo)
    assert tr.estado == "pendente" and tr.referencia["estado"] == "esperando_pc"
    assert tr.referencia["link"] == "https://www.instagram.com/p/Dgu2dJyhTOh/"
    assert c.get("/api/agente-feed/referencias", headers=H).json() == [{"trabalho": tr.id, "link": tr.referencia["link"]}]


async def test_link_com_o_pc_desligado_pede_os_prints_na_hora(cena):
    repo, redis, _, _ = cena
    t = await ferr("feed_criar").executar(redis, pedido=PEDIDO)
    assert "PC" in t and "desligado" in t and "prints" in t
    assert (await um(repo)).referencia["estado"] == "esperando_prints"


async def test_o_ponto_do_leitor_vence_e_o_pc_volta_a_contar_como_desligado(cena):
    repo, redis, relogio, c = cena
    c.get("/api/agente-feed/referencias", headers=H)
    relogio.avancar(referencia.TTL_LEITOR_S + 1)
    await ferr("feed_criar").executar(redis, pedido=PEDIDO)
    assert (await um(repo)).referencia["estado"] == "esperando_prints"


async def test_pedido_sem_link_e_sem_print_nao_tem_referencia(cena):
    repo, redis, _, _ = cena
    await ferr("feed_criar").executar(redis, pedido="post sobre moagem para prensa francesa")
    assert (await um(repo)).referencia is None


async def test_a_fila_que_o_estudio_le_pela_api_nao_mostra_quem_espera_a_referencia(cena):
    repo, redis, _, c = cena
    await ferr("feed_criar").executar(redis, pedido=PEDIDO)
    await ferr("feed_criar").executar(redis, pedido="post sobre moagem")
    assert [t["texto"] for t in c.get("/api/agente-feed/trabalhos", headers=H).json()] == ["post sobre moagem"]


# ── o leitor do PC entrega ──

def _fotos(*nomes):
    return [(n, (n, b"JPEG-" + n.encode(), "image/jpeg")) for n in nomes]


async def test_o_pc_entrega_as_laminas_e_a_legenda_e_o_trabalho_fica_pronto_para_o_estudio(cena):
    repo, redis, _, c = cena
    c.get("/api/agente-feed/referencias", headers=H)
    await ferr("feed_criar").executar(redis, pedido=PEDIDO)
    tid = (await um(repo)).id
    r = c.post(f"/api/agente-feed/trabalhos/{tid}/referencia", data={"meta": json.dumps({"legenda": "3 erros ao guardar café", "autor": "outracafeteria"})},
               files=_fotos("02.jpg", "01.jpg"), headers=H)
    assert r.status_code == 200, r.text
    ref = (await um(repo)).referencia
    assert ref["estado"] == "pronta" and ref["origem"] == "pc" and ref["legenda"] == "3 erros ao guardar café"
    assert ref["arquivos"] == [f"referencias/{tid}/01.jpg", f"referencias/{tid}/02.jpg"]
    assert repo.arquivos[f"referencias/{tid}/01.jpg"] == b"JPEG-01.jpg"
    assert c.get("/api/agente-feed/referencias", headers=H).json() == []
    aviso = [json.loads(x)["texto"] for x in dict.get(redis, "feed:eventos", [])][-1]
    assert "2 lâminas" in aviso and "PC" in aviso


async def test_o_pc_avisa_que_nao_conseguiu_e_o_rafael_recebe_o_pedido_de_prints(cena):
    repo, redis, _, c = cena
    c.get("/api/agente-feed/referencias", headers=H)
    await ferr("feed_criar").executar(redis, pedido=PEDIDO)
    tid = (await um(repo)).id
    r = c.post(f"/api/agente-feed/trabalhos/{tid}/referencia", data={"meta": json.dumps({"erro": "o perfil do leitor não está logado no Instagram"})}, headers=H)
    assert r.status_code == 200, r.text
    assert (await um(repo)).referencia["estado"] == "esperando_prints"
    aviso = [json.loads(x)["texto"] for x in dict.get(redis, "feed:eventos", [])][-1]
    assert "não está logado" in aviso and "prints" in aviso
    assert c.get("/api/agente-feed/referencias", headers=H).json() == []      # o PC não tenta o mesmo link em laço


async def test_a_rota_de_referencia_recusa_o_que_nao_serve(cena):
    repo, redis, _, c = cena
    await ferr("feed_criar").executar(redis, pedido="post sobre moagem")
    tid = (await um(repo)).id
    url = "/api/agente-feed/trabalhos/{}/referencia"
    assert c.post(url.format("nao-existe"), data={"meta": "{}"}, files=_fotos("01.jpg"), headers=H).status_code == 404
    assert c.post(url.format(tid), data={"meta": "{}"}, files=_fotos("01.jpg"), headers=H).status_code == 409   # este trabalho não espera referência
    assert c.post(url.format(tid), data={"meta": "{}"}, files=_fotos("01.jpg")).status_code in (401, 403)       # sem token
    await ferr("feed_criar").executar(redis, pedido=PEDIDO)
    tid2 = next(t.id for t in await repo.trabalhos() if t.referencia)
    assert c.post(url.format(tid2), data={"meta": "{}"}, headers=H).status_code == 422                          # nem imagem nem erro
    assert c.post(url.format(tid2), data={"meta": "{}"}, files=_fotos("../01.jpg", "x.exe"), headers=H).status_code == 422
    demais = _fotos(*[f"{i:02d}.jpg" for i in range(1, referencia.MAX_IMAGENS + 2)])
    assert c.post(url.format(tid2), data={"meta": "{}"}, files=demais, headers=H).status_code == 422


# ── o robô: PC que não responde, prints pelo WhatsApp ──

async def test_pc_que_nao_responde_em_3_minutos_vira_pedido_de_prints_uma_vez(cena):
    repo, redis, relogio, c = cena
    c.get("/api/agente-feed/referencias", headers=H)
    await ferr("feed_criar").executar(redis, pedido=PEDIDO)
    robo, p = await robo_de(repo, redis, relogio)
    relogio.avancar(referencia.ESPERA_PC_S - 10)
    await robo.volta()
    assert textos(p) == [] and (await um(repo)).referencia["estado"] == "esperando_pc"
    relogio.avancar(20)
    await robo.volta()
    await robo.volta()
    assert (await um(repo)).referencia["estado"] == "esperando_prints"
    assert len(textos(p)) == 1 and "prints" in textos(p)[0] and "PC" in textos(p)[0]


async def test_imagem_do_dono_vai_para_o_feed_e_nao_para_a_central(cena):
    _, redis, _, _ = cena
    assert await roteador.capturar(redis, imagem("IMG1"))
    assert dict.get(redis, agente.FILA, []) == []
    assert [json.loads(x)["media"] for x in dict.get(redis, referencia.CHAVE_PRINTS, [])] == ["IMG1"]


async def test_imagem_com_legenda_guarda_o_print_e_manda_o_texto_para_a_central(cena):
    _, redis, _, _ = cena
    assert await roteador.capturar(redis, imagem("IMG1", "faz um desse sobre moagem"))
    assert len(dict.get(redis, referencia.CHAVE_PRINTS, [])) == 1
    assert [json.loads(x) for x in dict.get(redis, agente.FILA, [])] == [{"tipo": "texto", "texto": "faz um desse sobre moagem"}]


async def test_com_o_feed_desligado_a_imagem_segue_como_antes(cena, monkeypatch):
    _, redis, _, _ = cena
    monkeypatch.setenv("FEED_ATIVO", "false")
    assert await roteador.capturar(redis, imagem("IMG1"))
    assert [json.loads(x) for x in dict.get(redis, agente.FILA, [])] == [{"tipo": "outro", "msg_tipo": "image"}]


async def test_prints_pedidos_entram_no_trabalho_e_ele_fica_pronto_quando_param_de_chegar(cena):
    repo, redis, relogio, _ = cena
    await ferr("feed_criar").executar(redis, pedido=PEDIDO)            # PC desligado: já pediu os prints
    tid = (await um(repo)).id
    robo, p = await robo_de(repo, redis, relogio)
    await roteador.capturar(redis, imagem("IMG1"))
    await roteador.capturar(redis, imagem("IMG2"))
    await robo.volta()
    ref = (await um(repo)).referencia
    assert ref["estado"] == "esperando_prints" and ref["arquivos"] == [f"referencias/{tid}/01.jpg", f"referencias/{tid}/02.jpg"]
    assert repo.arquivos[f"referencias/{tid}/02.jpg"] == b"JPEG-DO-PRINT" and textos(p) == []
    relogio.avancar(10)
    await roteador.capturar(redis, imagem("IMG3"))                      # ainda está mandando
    await robo.volta()
    relogio.avancar(referencia.SILENCIO_S - 5)
    await robo.volta()
    assert (await um(repo)).referencia["estado"] == "esperando_prints"
    relogio.avancar(10)
    await robo.volta()
    await robo.volta()
    ref = (await um(repo)).referencia
    assert ref["estado"] == "pronta" and ref["origem"] == "prints" and len(ref["arquivos"]) == 3
    assert len(textos(p)) == 1 and "3 prints" in textos(p)[0] and "estúdio" in textos(p)[0]


async def test_prints_mandados_antes_do_pedido_viram_a_referencia_dele(cena):
    repo, redis, relogio, _ = cena
    robo, p = await robo_de(repo, redis, relogio)
    await roteador.capturar(redis, imagem("IMG1"))
    await roteador.capturar(redis, imagem("IMG2"))
    await robo.volta()
    assert textos(p) == []                                              # ainda pode vir mais print ou o pedido
    relogio.avancar(referencia.SILENCIO_S + 1)
    await robo.volta()
    await robo.volta()
    assert len(textos(p)) == 1 and "2 prints" in textos(p)[0]           # recebi; o que faço com eles?
    t = await ferr("feed_criar").executar(redis, pedido="faz um desse sobre como guardar o café")
    assert "2 prints" in t
    tr = await um(repo)
    assert tr.referencia["estado"] == "esperando_prints" and tr.referencia["link"] is None
    await robo.volta()                                                  # baixa; o silêncio já passou
    ref = (await um(repo)).referencia
    assert ref["estado"] == "pronta" and len(ref["arquivos"]) == 2
    assert dict.get(redis, referencia.CHAVE_PRINTS, []) == []


async def test_print_velho_de_mais_de_meia_hora_nao_entra_em_pedido_nenhum(cena):
    repo, redis, relogio, _ = cena
    await roteador.capturar(redis, imagem("IMG1"))
    relogio.avancar(referencia.VALIDADE_PRINT_S + 60)
    await ferr("feed_criar").executar(redis, pedido="post sobre moagem")
    assert (await um(repo)).referencia is None


async def test_quem_ficou_sem_os_prints_por_duas_horas_vira_erro_avisado(cena):
    repo, redis, relogio, _ = cena
    await ferr("feed_criar").executar(redis, pedido=PEDIDO)
    robo, p = await robo_de(repo, redis, relogio)
    relogio.avancar(referencia.ESPERA_PRINTS_S + 60)
    await robo.volta()
    await robo.volta()
    assert (await um(repo)).estado == "erro"
    assert len(textos(p)) == 1 and "prints" in textos(p)[0]


async def test_pedido_novo_aposenta_calado_o_que_esperava_prints_sem_nenhum(cena):
    repo, redis, _, _ = cena
    await ferr("feed_criar").executar(redis, pedido=PEDIDO)
    await ferr("feed_criar").executar(redis, pedido="deixa, faz um post sobre moagem")
    ts = sorted(await repo.trabalhos(), key=lambda t: t.referencia is None)
    assert [t.estado for t in ts] == ["erro", "pendente"]
    assert dict.get(redis, "feed:eventos", []) == []


async def test_como_esta_o_feed_diz_que_o_pedido_espera_a_referencia(cena):
    _, redis, _, _ = cena
    await ferr("feed_criar").executar(redis, pedido=PEDIDO)
    assert "prints" in await ferr("feed_em_andamento").executar(redis)


# ── o estúdio ──

async def estudio_de(repo, redis, relogio, tmp_path, executar):
    pedidos = []

    async def exe(p):
        pedidos.append(p)
        return await executar(p)

    e = Estudio(repo=repo, redis=redis, executar=exe, log=lambda *a, **k: None, workspace=str(tmp_path), intervalo_s=0.005, teto_s=1,
                teto_voltas=50, pausa_conferencia_s=0.001, graca_s=0.01, agora=relogio, nome_motor="Gemini")
    return e, pedidos


async def test_o_estudio_nao_pega_trabalho_que_ainda_espera_a_referencia(cena, tmp_path):
    repo, redis, relogio, _ = cena
    await ferr("feed_criar").executar(redis, pedido=PEDIDO)

    async def nunca(p):
        raise AssertionError("o estúdio abriu sessão sem a referência")

    e, _ = await estudio_de(repo, redis, relogio, tmp_path, nunca)
    assert await e.ciclo() is False and (await um(repo)).estado == "pendente"


async def test_o_estudio_recebe_as_laminas_da_referencia_na_pasta_e_no_pedido_e_limpa_depois(cena, tmp_path):
    repo, redis, relogio, c = cena
    c.get("/api/agente-feed/referencias", headers=H)
    await ferr("feed_criar").executar(redis, pedido=PEDIDO)
    tid = (await um(repo)).id
    c.post(f"/api/agente-feed/trabalhos/{tid}/referencia", data={"meta": json.dumps({"legenda": "3 erros ao guardar café"})},
           files=_fotos("01.jpg", "02.jpg"), headers=H)
    visto = {}

    async def sessao(p):
        pasta = tmp_path / "instagram" / "feed" / "referencias" / tid
        visto["arquivos"] = sorted(os.listdir(pasta))
        visto["bytes"] = (pasta / "01.jpg").read_bytes()
        t = next(x for x in await repo.trabalhos() if x.id == tid)
        t.estado = "feito"
        await repo.gravar_trabalho(t)
        return ResultadoSessao(ok=True, ultimo_texto="enviado", voltas=9)

    e, pedidos = await estudio_de(repo, redis, relogio, tmp_path, sessao)
    assert await e.ciclo() is True
    assert visto == {"arquivos": ["01.jpg", "02.jpg"], "bytes": b"JPEG-01.jpg"}
    prompt = pedidos[0].prompt
    assert f"instagram/feed/referencias/{tid}/01.jpg" in prompt and "3 erros ao guardar café" in prompt
    assert "2 imagens" in prompt and "não tente abrir o link" in prompt.lower()
    assert not (tmp_path / "instagram" / "feed" / "referencias" / tid).exists()


def test_pedido_sem_referencia_continua_como_era():
    t = Trabalho(id="t1", post=None, tipo="criar", texto="post sobre moagem")
    assert "referencias/" not in montar_pedido(t) and montar_pedido(t) == montar_pedido(t, None)


# ── o gasto no fim de cada trabalho ──

CUSTO = {"motor": "Gemini", "modelo": "gemini-3.8-flash", "usd": 0.5128, "tokens_entrada": 2168304, "tokens_cache": 2003821,
         "tokens_saida": 22450, "buscas": 1, "voltas": 63, "segundos": 665, "sessoes": 1}


def test_mensagem_do_gasto_traz_dolar_tokens_chamadas_e_tempo():
    t = Trabalho(id="t1", post=None, tipo="criar", texto="post sobre moagem", custo=CUSTO)
    m = msg_custo(t, None)
    assert "US$ 0,51" in m and "2,17 mi" in m and "2,00 mi em cache" in m and "22,5 mil" in m
    assert "63 chamadas" in m and "11 min" in m and "Gemini" in m and "gemini-3.8-flash" in m
    assert "post novo" in m and "moagem" in m


def test_gasto_pequeno_e_soma_do_post_quando_ja_teve_ajuste():
    t = Trabalho(id="t2", post="moagem-a1", tipo="ajuste", texto="número menor",
                 custo={**CUSTO, "usd": 0.004, "tokens_entrada": 900, "tokens_cache": 0, "tokens_saida": 80, "voltas": 1, "segundos": 20})
    m = msg_custo(t, None, total_do_post=0.5168)
    assert "menos de US$ 0,01" in m and "900" in m and "1 chamada" in m and "20 s" in m
    assert "US$ 0,52" in m                                              # o post inteiro, com a criação


async def test_no_fim_do_trabalho_o_estudio_manda_o_gasto_e_ele_chega_depois_da_previa(cena, tmp_path):
    repo, redis, relogio, _ = cena
    await ferr("feed_criar").executar(redis, pedido="post sobre moagem")
    tid = (await um(repo)).id

    async def sessao(p):
        await receber_post(repo, {**META, "trabalho": tid}, ARQS, relogio())      # o `estudio.py enviar`
        return ResultadoSessao(ok=True, ultimo_texto="enviado", voltas=63, custo_usd=0.5128, tokens_entrada=2168304,
                               tokens_cache=2003821, tokens_saida=22450, buscas=1, modelo="gemini-3.8-flash")

    e, _ = await estudio_de(repo, redis, relogio, tmp_path, sessao)
    assert await e.ciclo() is True
    robo, p = await robo_de(repo, redis, relogio)
    await robo.volta()
    tipos = [x[0] for x in p.enviados]
    assert tipos == ["texto", "imagem", "imagem", "botoes", "texto"]            # começou, prévia inteira, e só então o gasto
    gasto = textos(p)[-1]
    assert "US$ 0,51" in gasto and "A moagem certa" in gasto and "63 chamadas" in gasto


async def test_trabalho_que_deu_erro_tambem_diz_quanto_gastou(cena, tmp_path):
    repo, redis, relogio, _ = cena
    await ferr("feed_criar").executar(redis, pedido="post sobre moagem")

    async def sessao(p):
        return ResultadoSessao(ok=True, ultimo_texto="ERRO: não achei fonte", voltas=4, custo_usd=0.0229, tokens_entrada=30000,
                               tokens_saida=900, modelo="gemini-3.8-flash")

    e, _ = await estudio_de(repo, redis, relogio, tmp_path, sessao)
    await e.ciclo()
    avisos = [json.loads(x)["texto"] for x in dict.get(redis, "feed:eventos", [])]
    assert any("US$ 0,02" in a and "4 chamadas" in a for a in avisos)


async def test_sessao_sem_medida_nao_manda_gasto(cena, tmp_path):
    repo, redis, relogio, _ = cena
    await ferr("feed_criar").executar(redis, pedido="post sobre moagem")

    async def sessao(p):
        return ResultadoSessao(ok=False, erro="quebrou")

    e, _ = await estudio_de(repo, redis, relogio, tmp_path, sessao)
    await e.ciclo()
    assert not any("US$" in json.loads(x)["texto"] for x in dict.get(redis, "feed:eventos", []))


# ── 20/12/2026: "igual o do print" logo depois de um pedido que já usou o print ──

async def _pedido_com_print_pronto(repo, redis, relogio):
    """O Rafael manda um print e um pedido; o robô baixa e a referência fica pronta (o estúdio já pode pegar)."""
    await roteador.capturar(redis, imagem("IMG1"))
    await ferr("feed_criar").executar(redis, pedido="fazer post")
    robo, _ = await robo_de(repo, redis, relogio)
    relogio.avancar(referencia.SILENCIO_S + 1)
    await robo.volta()
    primeiro = await um(repo)
    assert primeiro.referencia["estado"] == "pronta"
    return primeiro


async def test_pedido_que_cita_o_print_reaproveita_a_referencia_do_pedido_anterior(cena):
    repo, redis, relogio, _ = cena
    primeiro = await _pedido_com_print_pronto(repo, redis, relogio)
    relogio.avancar(20 * 60)
    t = await ferr("feed_criar").executar(redis, pedido="quero fazer um post igual, simples igual o do print, 1 slide apenas")
    assert "mesma referência" in t and "\n" not in t
    novo = next(x for x in await repo.trabalhos() if x.id != primeiro.id)
    assert novo.estado == "pendente" and novo.referencia["estado"] == "pronta"
    assert novo.referencia["arquivos"] == primeiro.referencia["arquivos"] and novo.referencia["origem"] == "prints"


async def test_pedido_que_nao_cita_referencia_nao_herda_nada(cena):
    repo, redis, relogio, _ = cena
    primeiro = await _pedido_com_print_pronto(repo, redis, relogio)
    await ferr("feed_criar").executar(redis, pedido="faz um post sobre moagem para prensa francesa")
    novo = next(x for x in await repo.trabalhos() if x.id != primeiro.id)
    assert novo.referencia is None


async def test_referencia_de_mais_de_um_dia_nao_e_reaproveitada(cena):
    repo, redis, relogio, _ = cena
    primeiro = await _pedido_com_print_pronto(repo, redis, relogio)
    relogio.avancar(referencia.VALIDADE_REUSO_S + 60)
    await ferr("feed_criar").executar(redis, pedido="faz igual o do print")
    novo = next(x for x in await repo.trabalhos() if x.id != primeiro.id)
    assert novo.referencia is None


def test_o_pedido_com_referencia_manda_seguir_o_formato_dela_e_aponta_a_secao_do_manual():
    t = Trabalho(id="t1", post=None, tipo="criar", texto="igual o do print, 1 slide")
    p = montar_pedido(t, {"arquivos": ["instagram/feed/referencias/t1/01.jpg"], "origem": "prints", "legenda": ""})
    assert "formato" in p.lower() and "seção 7" in p
    assert "Referência é só estrutura" not in p
    assert "O que o Rafael pediu vale mais" in p
