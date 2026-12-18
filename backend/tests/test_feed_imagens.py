"""Estúdio v2 (18/12/2026): o estúdio gera imagem (cena realista, pacote, ícone, selo) pelo backend, com as fotos da
base como referência. A chave do Gemini fica no backend: a sessão do estúdio só chama `POST /api/agente-feed/imagens`
com o token que ela já tem. Cada imagem entra no custo do trabalho e há um teto por trabalho.
O motor Claude passa a ter a ferramenta de skills, e o gasto diz quando o valor é só o equivalente da assinatura."""
import json
import sys

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.config import settings
from app.feed import imagens, router as rota
from app.feed.estudio import worker as estudio_worker
from app.feed.estudio.motor_gemini import Ferramentas, Recusa
from app.feed.estudio.pedido import montar_pedido
from app.feed.estudio.servico import Estudio
from app.feed.estudio.sessao import FERRAMENTAS_LIBERADAS, ResultadoSessao, argumentos_sessao
from app.feed.repo import RepoMemoria
from app.feed.tipos import Trabalho
from app.feed.whatsapp import msg_custo
from tests.central_fakes import Redis

H = {"X-Agente-Token": "segredo-de-teste"}
JPEG = b"\xff\xd8\xff\xe0" + b"imagem-gerada"


class Gerador:
    """O Gemini de imagem falso: guarda o que recebeu e devolve a imagem ou levanta o erro pedido."""

    def __init__(self, erro=None, usd=0.134):
        self.erro, self.usd, self.chamadas = erro, usd, []

    async def __call__(self, prompt, referencias, modelo, proporcao):
        self.chamadas.append({"prompt": prompt, "referencias": list(referencias), "modelo": modelo, "proporcao": proporcao})
        if self.erro:
            raise self.erro
        return imagens.Imagem(dados=JPEG, mime="image/jpeg", usd=self.usd, modelo=modelo)


@pytest.fixture
def cena(monkeypatch):
    repo, gerador = RepoMemoria(), Gerador()
    monkeypatch.setattr(rota, "_repo", lambda: repo)
    monkeypatch.setattr(rota, "_gerador", lambda: gerador)
    monkeypatch.setattr(settings, "agente_feed_token", "segredo-de-teste", raising=False)
    monkeypatch.delenv("FEED_IMAGENS_TETO", raising=False)
    app = FastAPI()
    app.state.redis = Redis()
    app.include_router(rota.router)
    return TestClient(app), repo, gerador


async def trabalho(repo, **extra) -> Trabalho:
    t = Trabalho(**{**dict(id="t1", post=None, tipo="criar", texto="post sobre moagem", estado="em_andamento",
                           criado_em="2026-12-18T12:00:00+00:00"), **extra})
    await repo.gravar_trabalho(t)
    return t


def pedir(c, meta, refs=(), headers=H):
    arquivos = [(f"ref{i}", (nome, dados, mime)) for i, (nome, dados, mime) in enumerate(refs, 1)]
    return c.post("/api/agente-feed/imagens", data={"meta": json.dumps(meta)}, files=arquivos or None, headers=headers)


# ── a rota ──

async def test_gera_com_o_prompt_e_as_referencias_devolve_a_imagem_e_soma_no_custo_do_trabalho(cena):
    c, repo, gerador = cena
    await trabalho(repo, custo={"motor": "Claude", "usd": 0.2, "voltas": 12})
    r = pedir(c, {"prompt": "foto realista do pacote na mesa", "trabalho": "t1", "proporcao": "4:5"},
              refs=[("pacote.png", b"PNG-PACOTE", "image/png"), ("cafezal.jpg", b"JPG-CAFEZAL", "image/jpeg")])
    assert r.status_code == 200, r.text
    assert r.content == JPEG and r.headers["content-type"] == "image/jpeg"
    assert float(r.headers["x-imagem-usd"]) == 0.134 and r.headers["x-imagens-do-trabalho"] == "1"
    ch = gerador.chamadas[0]
    assert ch["prompt"] == "foto realista do pacote na mesa" and ch["proporcao"] == "4:5"
    assert ch["modelo"] == imagens.MODELOS["alta"]
    assert ch["referencias"] == [(b"PNG-PACOTE", "image/png"), (b"JPG-CAFEZAL", "image/jpeg")]
    custo = (await repo.trabalhos())[0].custo
    assert custo["imagens"] == 1 and custo["usd_imagens"] == 0.134
    assert custo["usd"] == 0.2 and custo["voltas"] == 12            # o que o motor gastou continua lá
    pedir(c, {"prompt": "ícone de xícara", "trabalho": "t1", "qualidade": "rapida", "proporcao": "1:1"})
    custo = (await repo.trabalhos())[0].custo
    assert custo["imagens"] == 2 and custo["usd_imagens"] == 0.268
    assert gerador.chamadas[1]["modelo"] == imagens.MODELOS["rapida"]


async def test_teto_de_imagens_por_trabalho_recusa_com_frase_e_nao_chama_o_gerador(cena, monkeypatch):
    c, repo, gerador = cena
    monkeypatch.setenv("FEED_IMAGENS_TETO", "2")
    await trabalho(repo, custo={"imagens": 2, "usd_imagens": 0.268})
    r = pedir(c, {"prompt": "mais uma", "trabalho": "t1"})
    assert r.status_code == 429 and "2 imagens" in r.json()["detail"]["mensagem"]
    assert gerador.chamadas == []


async def test_recusa_o_que_nao_serve(cena):
    c, repo, gerador = cena
    await trabalho(repo)
    assert pedir(c, {"prompt": "  ", "trabalho": "t1"}).status_code == 422
    assert pedir(c, {"prompt": "x", "trabalho": "t1", "proporcao": "7:3"}).status_code == 422
    assert pedir(c, {"prompt": "x", "trabalho": "t1", "qualidade": "ultra"}).status_code == 422
    assert pedir(c, {"prompt": "x", "trabalho": "nao-existe"}).status_code == 404
    assert pedir(c, {"prompt": "x", "trabalho": "t1"}, headers={}).status_code in (401, 403)
    muitas = [(f"r{i}.png", b"x", "image/png") for i in range(imagens.MAX_REFERENCIAS + 1)]
    assert pedir(c, {"prompt": "x", "trabalho": "t1"}, refs=muitas).status_code == 422
    assert pedir(c, {"prompt": "x", "trabalho": "t1"}, refs=[("a.txt", b"x", "text/plain")]).status_code == 422
    assert pedir(c, {"prompt": "x" * (imagens.LIMITE_PROMPT + 1), "trabalho": "t1"}).status_code == 422
    assert gerador.chamadas == []


async def test_falha_do_gerador_vira_502_com_motivo_e_nao_conta_no_custo(cena):
    c, repo, gerador = cena
    await trabalho(repo)
    gerador.erro = imagens.ErroImagem("o modelo não devolveu imagem (bloqueio de segurança)")
    r = pedir(c, {"prompt": "x", "trabalho": "t1"})
    assert r.status_code == 502 and "não devolveu imagem" in r.json()["detail"]["mensagem"]
    gerador.erro = RuntimeError("503 UNAVAILABLE chave=segredo-de-teste")
    r = pedir(c, {"prompt": "x", "trabalho": "t1"})
    assert r.status_code == 502 and "segredo-de-teste" not in r.text
    assert (await repo.trabalhos())[0].custo is None


async def test_sem_trabalho_gera_e_nao_grava_custo_em_lugar_nenhum(cena):
    c, repo, gerador = cena
    assert pedir(c, {"prompt": "teste à mão"}).status_code == 200
    assert await repo.trabalhos() == []


def test_preco_sai_dos_tokens_de_imagem_e_tem_valor_de_tabela_quando_faltam():
    assert imagens.preco("gemini-3-pro-image", 1120) == pytest.approx(0.1344)
    assert imagens.preco("gemini-3.1-flash-image", 1680) == pytest.approx(0.1008)
    assert imagens.preco("gemini-3-pro-image", 0) == imagens.PRECO_TABELA["gemini-3-pro-image"]


# ── o custo no fim do trabalho ──

def test_o_gasto_soma_as_imagens_e_diz_quantas():
    t = Trabalho(id="t1", post=None, tipo="criar", texto="post sobre moagem",
                 custo={"motor": "Gemini", "modelo": "gemini-3.8-flash", "usd": 0.51, "tokens_entrada": 2000000, "tokens_cache": 0,
                        "tokens_saida": 20000, "voltas": 60, "segundos": 600, "imagens": 8, "usd_imagens": 1.072})
    m = msg_custo(t, None)
    assert "US$ 1,58" in m and "8 geradas" in m and "US$ 1,07" in m


def test_na_assinatura_o_valor_do_claude_e_equivalente_e_nao_cobranca():
    t = Trabalho(id="t1", post=None, tipo="criar", texto="post sobre moagem",
                 custo={"motor": "Claude (assinatura)", "modelo": "claude-opus-5-5", "usd": 2.4, "tokens_entrada": 900000, "tokens_cache": 700000,
                        "tokens_saida": 30000, "voltas": 80, "segundos": 900, "imagens": 6, "usd_imagens": 0.804})
    m = msg_custo(t, None)
    assert "assinatura" in m and "limite do plano" in m
    assert "US$ 0,80" in m and "6 geradas" in m            # o que foi cobrado de verdade: as imagens
    assert "US$ 2,40" in m                                  # o equivalente do Claude, dito como equivalente


async def test_o_custo_do_motor_gravado_no_fim_nao_apaga_as_imagens_ja_contadas():
    repo, redis = RepoMemoria(), Redis()
    await repo.gravar_trabalho(Trabalho(id="a", post=None, tipo="criar", texto="x", criado_em="2026-12-18T12:00:00+00:00"))

    async def sessao(p):
        t = (await repo.trabalhos())[0]
        t.custo = {"imagens": 3, "usd_imagens": 0.402}                  # a rota de imagens gravou no meio da sessão
        await repo.gravar_trabalho(t)
        return ResultadoSessao(ok=False, erro="quebrou", voltas=5, custo_usd=0.3, tokens_entrada=1000, tokens_saida=100, modelo="claude-opus-5-5")

    e = Estudio(repo=repo, redis=redis, executar=sessao, log=lambda *a, **k: None, workspace="/workspace", intervalo_s=0.005, teto_s=1,
                teto_voltas=50, pausa_conferencia_s=0.001, graca_s=0.01, nome_motor="Claude (assinatura)")
    await e.ciclo()
    custo = (await repo.trabalhos())[0].custo
    assert custo["imagens"] == 3 and custo["usd_imagens"] == 0.402 and custo["usd"] == 0.3 and custo["motor"] == "Claude (assinatura)"


# ── os motores ──

def test_o_motor_claude_tem_a_ferramenta_de_skills_e_continua_sem_liberar_o_resto():
    a = argumentos_sessao("claude-opus-5-5")
    assert "Skill" in a[a.index("--tools") + 1].split(",")
    assert "Skill" in FERRAMENTAS_LIBERADAS
    assert "Bash(python instagram/feed/estudio.py:*)" in FERRAMENTAS_LIBERADAS
    assert not any(x in ("Bash", "Write", "Edit") for x in FERRAMENTAS_LIBERADAS)
    assert a[-2:] == ["--model", "claude-opus-5-5"]


def test_o_nome_do_motor_diz_quando_e_a_assinatura():
    base = {"FEED_API_URL": "http://api", "AGENTE_FEED_TOKEN": "tok", "FEED_ESTUDIO_MOTOR": "claude"}
    assert estudio_worker.nome_do_motor(estudio_worker.ler_config(base), base) == "Claude (assinatura)"
    com_chave = {**base, "ANTHROPIC_API_KEY": "sk-x"}
    assert estudio_worker.nome_do_motor(estudio_worker.ler_config(com_chave), com_chave) == "Claude"
    gemini = {**base, "FEED_ESTUDIO_MOTOR": "gemini"}
    assert estudio_worker.nome_do_motor(estudio_worker.ler_config(gemini), gemini) == "Gemini"


def test_o_pedido_manda_gerar_imagem_pelo_estudio_e_nao_proibe_mais():
    p = montar_pedido(Trabalho(id="t1", post=None, tipo="criar", texto="post sobre moagem"))
    assert "não gere imagem nova" not in p
    assert "estudio.py imagem" in p


@pytest.fixture
def cerca(tmp_path):
    (tmp_path / "instagram" / "feed" / "posts" / "moagem").mkdir(parents=True)
    (tmp_path / "base-curada").mkdir()
    return Ferramentas(str(tmp_path), env={"PATH": ""}, extras={}, python=sys.executable)


@pytest.mark.parametrize("args", [
    ["imagem", "instagram/feed/posts/moagem", "01-capa"],
    ["imagem", "instagram/feed/posts/moagem", "02-pacote", "--ref", "base-curada/x.jpg", "--ref", "saida-teste/p.png",
     "--proporcao", "1:1", "--recortar", "--rapida", "--trabalho", "abc123def456"],
    ["recortar", "instagram/feed/posts/moagem", "pacote-suave", "--de", "saida-teste/catalogo-estudio/1-suave/1.1-frente-branco.png"],
])
def test_o_motor_gemini_aceita_os_comandos_de_imagem(cerca, args):
    assert cerca._validar_comando(args) == args


@pytest.mark.parametrize("args", [
    ["imagem", "instagram/feed/posts/moagem"],                                   # falta o nome
    ["imagem", "instagram/feed/posts/moagem", "../fora"],                        # nome com caminho
    ["imagem", "instagram/feed/estudio", "capa"],                                # fora de posts/
    ["imagem", "instagram/feed/posts/moagem", "capa", "--ref", "../../etc/passwd"],
    ["imagem", "instagram/feed/posts/moagem", "capa", "--proporcao", "7:3"],
    ["imagem", "instagram/feed/posts/moagem", "capa", "--saida", "/tmp/x"],      # opção que não existe
    ["recortar", "instagram/feed/posts/moagem", "pacote", "--de", "/etc/passwd"],
])
def test_o_motor_gemini_recusa_comando_de_imagem_fora_da_cerca(cerca, args):
    with pytest.raises(Recusa):
        cerca._validar_comando(args)


# ── o gasto fala a assinatura separada das imagens (pedido do Rafael, 18/12/2026) ──

RESULTADO_DO_CLAUDE = {
    "type": "result", "subtype": "success", "is_error": False, "result": "enviado", "total_cost_usd": 2.53,
    "modelUsage": {
        "claude-opus-5-5": {"inputTokens": 1200, "outputTokens": 30000, "cacheReadInputTokens": 900000, "cacheCreationInputTokens": 98800,
                            "webSearchRequests": 2, "costUSD": 2.5},
        "claude-haiku-5-5": {"inputTokens": 5000, "outputTokens": 400, "cacheReadInputTokens": 0, "cacheCreationInputTokens": 0,
                             "webSearchRequests": 0, "costUSD": 0.03},
    },
}


def test_o_resultado_do_claude_traz_os_tokens_somados_e_o_modelo_principal():
    from app.feed.estudio.sessao import eventos_da_linha
    (tipo, fim), = eventos_da_linha(json.dumps(RESULTADO_DO_CLAUDE))
    assert tipo == "fim" and fim["custo_usd"] == 2.53
    assert fim["tokens_entrada"] == 1200 + 900000 + 98800 + 5000         # tudo o que entrou, com o cache
    assert fim["tokens_cache"] == 900000 and fim["tokens_saida"] == 30400
    assert fim["buscas"] == 2 and fim["modelo"] == "claude-opus-5-5"
    (_, sem), = eventos_da_linha(json.dumps({"type": "result", "subtype": "success", "result": "ok"}))
    assert sem["tokens_entrada"] == 0 and sem["modelo"] is None            # CLI antigo, sem a contagem: não quebra


def test_na_assinatura_a_mensagem_separa_os_tokens_do_plano_e_o_dinheiro_das_imagens():
    t = Trabalho(id="t1", post=None, tipo="criar", texto="faz um desse",
                 custo={"motor": "Claude (assinatura)", "modelo": "claude-opus-5-5", "usd": 2.53, "tokens_entrada": 1005000, "tokens_cache": 900000,
                        "tokens_saida": 30400, "voltas": 76, "segundos": 603, "imagens": 5, "usd_imagens": 0.784})
    linhas = msg_custo(t, None).split("\n")
    assinatura = next(x for x in linhas if x.startswith("Assinatura"))
    imagens_ = next(x for x in linhas if x.startswith("Imagens"))
    assert "1,01 mi" in assinatura and "900,0 mil em cache" in assinatura and "30,4 mil" in assinatura
    assert "claude-opus-5-5" in assinatura and "76 chamadas" in assinatura and "limite do plano" in assinatura and "US$ 2,53" in assinatura
    assert "5 geradas" in imagens_ and "US$ 0,78" in imagens_ and "tokens" not in imagens_
    assert linhas[0].endswith("US$ 0,78 cobrados.") and "10 min" in linhas[0]


def test_sem_contagem_de_tokens_a_mensagem_nao_escreve_zero():
    t = Trabalho(id="t1", post=None, tipo="criar", texto="x",
                 custo={"motor": "Claude (assinatura)", "usd": 2.0, "tokens_entrada": 0, "tokens_saida": 0, "voltas": 40, "segundos": 300})
    m = msg_custo(t, None)
    assert "0 de entrada" not in m and "40 chamadas" in m


def test_no_gemini_a_mensagem_tambem_separa_o_texto_das_imagens():
    t = Trabalho(id="t1", post=None, tipo="criar", texto="x",
                 custo={"motor": "Gemini", "modelo": "gemini-3.8-flash", "usd": 0.91, "tokens_entrada": 3810000, "tokens_cache": 3460000,
                        "tokens_saida": 33100, "voltas": 79, "segundos": 813, "imagens": 5, "usd_imagens": 0.78})
    linhas = msg_custo(t, None).split("\n")
    assert linhas[0].endswith("US$ 1,69 cobrados.")
    assert any(x.startswith("Texto (Gemini") and "US$ 0,91" in x and "3,81 mi" in x for x in linhas)
    assert any(x.startswith("Imagens") and "US$ 0,78" in x for x in linhas)
