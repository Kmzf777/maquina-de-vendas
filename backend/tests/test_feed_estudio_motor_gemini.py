"""Estúdio de feed na VPS: o motor Gemini (app/feed/estudio/motor_gemini.py), um laço de agente com function calling.
O Gemini é falso (uma fila de respostas) e o `estudio.py` é um script falso dentro de uma pasta de conteúdo temporária.
Nada aqui fala com o Google nem com a rede.

Cobre: as cercas (ler só a pasta do conteúdo, gravar só em instagram/feed/posts, rodar só o estudio.py e só sobre
posts), o ambiente sem segredos do comando, a imagem que volta para o modelo olhar, a pesquisa, os tetos de chamadas e
de gasto, o custo medido, a pausa por chave ausente ou inválida e por cota, a retentativa de erro passageiro e o
cancelamento matando a árvore de processos."""
import asyncio
import json
import os
import sys

import pytest

from app.agent.gemini_client import UsageMetadata
from app.feed.estudio.motor_gemini import (DECLARACOES, MODELO_PADRAO, Ferramentas, Recusa, criar_executor_gemini,
                                           motivo_de_pausa_gemini)
from app.feed.estudio.sessao import PedidoSessao
from tests.central_fakes import Gemini, chamada, texto

ESTUDIO_FALSO = r'''
import json, os, subprocess, sys, time
a = sys.argv[1:]
alvo = (a[1] if a[:1] == ["enviar"] else a[0] if a else "").replace("\\", "/").rstrip("/").split("/")[-1]
if len(a) > 1 and a[0] == "neto":
    while True:
        open(a[1], "a").write("x"); time.sleep(0.02)
if a[:1] in (["localizar"], ["copiar"]):
    print(os.path.join(os.getcwd(), "instagram", "feed", "posts", a[1]))
elif a[:1] == ["enviar"] and alvo == "recusa":
    print("RECUSADO: 422 id fora do padrao"); sys.exit(1)
elif a[:1] == ["enviar"] and "--ensaio" in a:
    print("ENSAIO (nada enviado):", alvo)
elif a[:1] == ["enviar"]:
    print('enviado: {"id": "%s", "versao": 1}' % alvo)
elif alvo == "eco":
    print(json.dumps({"args": a, "env": dict(os.environ), "cwd": os.getcwd()}))
elif alvo == "token":
    print("o token e", os.environ.get("FEED_API_TOKEN"))
elif alvo == "tagarela":
    print("x" * 200000 + "FIM-DA-SAIDA")
elif alvo == "eterno":
    pasta = os.path.join(os.getcwd(), "instagram", "feed", "posts", "eterno")
    subprocess.Popen([sys.executable, __file__, "neto", os.path.join(pasta, "neto.txt")])
    while True:
        open(os.path.join(pasta, "filho.txt"), "a").write("x"); time.sleep(0.02)
else:
    print(alvo, "01 ok {}")
'''

PNG = (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
       b"\x00\x00\x00\rIDATx\x9cc\xf8\xcf\xc0\x00\x00\x03\x01\x01\x00\xc9\xfe\x92\xef\x00\x00\x00\x00IEND\xaeB`\x82")

SEGREDOS_DO_BACKEND = {
    "SUPABASE_URL": "https://x.supabase.co", "SUPABASE_SERVICE_KEY": "chave-do-supabase", "META_IG_TOKEN": "token-da-meta",
    "GEMINI_API_KEY": "chave-do-gemini", "REDIS_URL": "redis://:senha@redis:6379", "AGENTE_FEED_TOKEN": "token-do-feed",
    "ANTHROPIC_API_KEY": "sk-ant-x", "DATABASE_URL": "postgres://u:p@db/x",
}
EXTRAS = {"FEED_API_URL": "http://canastra_api:8000", "FEED_API_TOKEN": "token-do-feed"}


@pytest.fixture
def conteudo(tmp_path):
    """Uma pasta de conteúdo mínima: manual, estudio.py falso, um post e um arquivo fora dela."""
    raiz = tmp_path / "workspace"
    (raiz / "instagram" / "feed" / "posts" / "eco" / "png").mkdir(parents=True)
    (raiz / "instagram" / "feed" / "prova-de-conceito" / "01").mkdir(parents=True)
    (raiz / "instagram" / "feed" / "ESTUDIO.md").write_text("# manual\nlinha dois: lâmina\n", encoding="utf-8")
    (raiz / "instagram" / "feed" / "estudio.py").write_text(ESTUDIO_FALSO, encoding="utf-8")
    (raiz / "instagram" / "feed" / "posts" / "eco" / "png" / "01.png").write_bytes(PNG)
    (raiz / "produtos").mkdir()
    (raiz / "produtos" / "FICHA-MESTRE.md").write_text("altitude: 1.250 m\n", encoding="utf-8")
    (tmp_path / "fora.txt").write_text("segredo de fora", encoding="utf-8")
    return raiz


def ferramentas(conteudo, **extra) -> Ferramentas:
    pai = {**os.environ, **SEGREDOS_DO_BACKEND, "CHROME_BIN": "/usr/local/bin/chromium-estudio"}
    return Ferramentas(str(conteudo), env=pai, extras=EXTRAS, python=sys.executable, **extra)


def executor(conteudo, gemini, **extra):
    pai = {**os.environ, **SEGREDOS_DO_BACKEND}
    opcoes = dict(chave="chave-do-gemini", env=pai, extras=EXTRAS, gerar=gemini, python=sys.executable, esperas=(0, 0))
    return criar_executor_gemini(**{**opcoes, **extra})


def pedido(conteudo, teto=50) -> PedidoSessao:
    return PedidoSessao(prompt="Trabalho t1: CRIAR um post novo.", cwd=str(conteudo), teto_voltas=teto)


def usando(resposta, entrada: int, saida: int, pensou: int = 0):
    resposta.usage_metadata = UsageMetadata(prompt_token_count=entrada, candidates_token_count=saida, thoughts_token_count=pensou)
    return resposta


# ── as ferramentas declaradas ──

def test_declaracoes_sao_so_as_do_estudio_e_nenhuma_roda_comando_livre():
    nomes = {d["name"] for d in DECLARACOES}
    assert nomes == {"ler_arquivo", "listar", "buscar", "gravar_arquivo", "editar_arquivo", "estudio", "ver_imagem",
                     "pesquisar_web", "ler_pagina"}
    for d in DECLARACOES:
        assert d["description"] and d["parameters"]["type"] == "object"
    assert MODELO_PADRAO == "gemini-3.8-flash"


# ── cercas de leitura ──

async def test_le_arquivo_da_pasta_do_conteudo_com_numero_de_linha(conteudo):
    r = await ferramentas(conteudo).chamar("ler_arquivo", {"caminho": "instagram/feed/ESTUDIO.md"})
    assert "# manual" in r.texto and "lâmina" in r.texto and r.imagens == []


@pytest.mark.parametrize("caminho", ["../fora.txt", "instagram/../../fora.txt", "/etc/passwd", "C:\\Windows\\win.ini",
                                     "/proc/self/environ", "~/.ssh/id_rsa"])
async def test_nao_le_fora_da_pasta_do_conteudo(conteudo, caminho):
    r = await ferramentas(conteudo).chamar("ler_arquivo", {"caminho": caminho})
    assert r.texto.startswith("RECUSADO") and "segredo de fora" not in r.texto


async def test_listar_e_buscar_ficam_dentro_da_pasta_do_conteudo(conteudo):
    f = ferramentas(conteudo)
    assert "ESTUDIO.md" in (await f.chamar("listar", {"caminho": "instagram/feed"})).texto
    assert (await f.chamar("listar", {"caminho": ".."})).texto.startswith("RECUSADO")
    achado = (await f.chamar("buscar", {"texto": "1\\.250", "caminho": "produtos"})).texto
    assert "FICHA-MESTRE.md" in achado and "1.250 m" in achado
    assert (await f.chamar("buscar", {"texto": "segredo", "caminho": ".."})).texto.startswith("RECUSADO")
    assert "segredo de fora" not in (await f.chamar("buscar", {"texto": "segredo"})).texto


async def test_arquivo_que_nao_existe_e_ferramenta_desconhecida_viram_recado_e_nao_excecao(conteudo):
    f = ferramentas(conteudo)
    assert "não existe" in (await f.chamar("ler_arquivo", {"caminho": "nada.md"})).texto
    assert "não existe" in (await f.chamar("rodar_shell", {"comando": "env"})).texto
    assert (await f.chamar("ler_arquivo", {})).texto.startswith("RECUSADO")


# ── cercas de escrita ──

async def test_grava_e_edita_so_dentro_dos_posts(conteudo):
    f = ferramentas(conteudo)
    r = await f.chamar("gravar_arquivo", {"caminho": "instagram/feed/posts/novo/laminas/01.html", "conteudo": "<h1>Olá</h1>"})
    arquivo = conteudo / "instagram" / "feed" / "posts" / "novo" / "laminas" / "01.html"
    assert r.texto.startswith("gravado") and arquivo.read_text(encoding="utf-8") == "<h1>Olá</h1>"
    r = await f.chamar("editar_arquivo", {"caminho": "instagram/feed/posts/novo/laminas/01.html", "antigo": "Olá", "novo": "Oi"})
    assert r.texto.startswith("editado") and arquivo.read_text(encoding="utf-8") == "<h1>Oi</h1>"


@pytest.mark.parametrize("caminho", ["instagram/feed/ESTUDIO.md", "instagram/feed/estudio.py", "instagram/feed/posts/../estudio.py",
                                     "instagram/feed/prova-de-conceito/01/post.json", "produtos/FICHA-MESTRE.md",
                                     "../fora.txt", "instagram/feed/posts"])
async def test_nao_grava_nem_edita_fora_dos_posts(conteudo, caminho, tmp_path):
    f = ferramentas(conteudo)
    antes = (conteudo / "instagram" / "feed" / "estudio.py").read_text(encoding="utf-8")
    assert (await f.chamar("gravar_arquivo", {"caminho": caminho, "conteudo": "invadido"})).texto.startswith("RECUSADO")
    assert (await f.chamar("editar_arquivo", {"caminho": caminho, "antigo": "manual", "novo": "invadido"})).texto.startswith("RECUSADO")
    assert (conteudo / "instagram" / "feed" / "estudio.py").read_text(encoding="utf-8") == antes
    assert (conteudo / "instagram" / "feed" / "ESTUDIO.md").read_text(encoding="utf-8").startswith("# manual")
    assert (tmp_path / "fora.txt").read_text(encoding="utf-8") == "segredo de fora"


async def test_editar_exige_o_trecho_uma_vez_so(conteudo):
    f = ferramentas(conteudo)
    await f.chamar("gravar_arquivo", {"caminho": "instagram/feed/posts/novo/a.html", "conteudo": "um um dois"})
    assert "2 vezes" in (await f.chamar("editar_arquivo", {"caminho": "instagram/feed/posts/novo/a.html", "antigo": "um", "novo": "x"})).texto
    assert "não achei" in (await f.chamar("editar_arquivo", {"caminho": "instagram/feed/posts/novo/a.html", "antigo": "tres", "novo": "x"})).texto


# ── o comando: só o estudio.py, só sobre posts, sem segredos ──

async def test_estudio_roda_o_estudio_py_na_pasta_do_conteudo_sem_nenhum_segredo_do_backend(conteudo):
    r = await ferramentas(conteudo).chamar("estudio", {"argumentos": ["instagram/feed/posts/eco"]})
    visto = json.loads(r.texto[r.texto.index("{"):r.texto.rindex("}") + 1])
    assert visto["args"] == ["instagram/feed/posts/eco"]
    assert os.path.samefile(visto["cwd"], conteudo)
    assert visto["env"]["FEED_API_URL"] == "http://canastra_api:8000" and visto["env"]["CHROME_BIN"] == "/usr/local/bin/chromium-estudio"
    for nome in SEGREDOS_DO_BACKEND:
        assert nome not in visto["env"], nome
    assert "chave-do-gemini" not in r.texto and "sk-ant-x" not in r.texto


@pytest.mark.parametrize("argumentos", [
    ["instagram/feed/prova-de-conceito/01"],                # renderizar fora dos posts grava PNG lá
    ["instagram/feed/posts/../prova-de-conceito/01"],
    ["enviar", "instagram/feed/prova-de-conceito/01", "--trabalho", "t1"],
    ["enviar", "../fora", "--trabalho", "t1"],
    ["localizar", "../../etc"],
    ["instagram/feed/posts/eco", "--qualquer-opcao"],
    ["-c", "import os"],
    [],
    "instagram/feed/posts/eco; env",
])
async def test_estudio_recusa_o_que_nao_e_render_envio_ou_localizar_de_um_post(conteudo, argumentos):
    r = await ferramentas(conteudo).chamar("estudio", {"argumentos": argumentos})
    assert r.texto.startswith("RECUSADO"), r.texto


async def test_estudio_localizar_e_enviar_passam(conteudo):
    f = ferramentas(conteudo)
    assert "eco" in (await f.chamar("estudio", {"argumentos": ["localizar", "eco"]})).texto
    r = await f.chamar("estudio", {"argumentos": ["enviar", "instagram/feed/posts/eco", "--trabalho", "t1"]})
    assert "enviado:" in r.texto and r.enviou is True
    r = await f.chamar("estudio", {"argumentos": ["enviar", "instagram/feed/posts/eco", "--trabalho", "t1", "--ensaio"]})
    assert r.enviou is False
    r = await f.chamar("estudio", {"argumentos": ["enviar", "instagram/feed/posts/recusa", "--trabalho", "t1"]})
    assert "RECUSADO: 422" in r.texto and "código 1" in r.texto and r.enviou is False


async def test_token_do_backend_na_saida_do_comando_nao_chega_ao_modelo(conteudo):
    r = await ferramentas(conteudo).chamar("estudio", {"argumentos": ["instagram/feed/posts/token"]})
    assert "token-do-feed" not in r.texto and "***" in r.texto


async def test_saida_gigante_do_comando_e_cortada_mantendo_o_fim(conteudo):
    r = await ferramentas(conteudo).chamar("estudio", {"argumentos": ["instagram/feed/posts/tagarela"]})
    assert len(r.texto) < 20000 and "FIM-DA-SAIDA" in r.texto


# ── olhar a imagem ──

async def test_ver_imagem_devolve_a_imagem_para_o_modelo_olhar(conteudo):
    r = await ferramentas(conteudo).chamar("ver_imagem", {"caminho": "instagram/feed/posts/eco/png/01.png"})
    assert r.imagens == [(PNG, "image/png")] and "01.png" in r.texto


async def test_ver_imagem_recusa_o_que_nao_e_imagem_e_o_que_esta_fora(conteudo):
    f = ferramentas(conteudo)
    r = await f.chamar("ver_imagem", {"caminho": "instagram/feed/ESTUDIO.md"})
    assert r.texto.startswith("RECUSADO") and r.imagens == []
    assert (await f.chamar("ver_imagem", {"caminho": "../fora.txt"})).texto.startswith("RECUSADO")
    assert "use ver_imagem" in (await f.chamar("ler_arquivo", {"caminho": "instagram/feed/posts/eco/png/01.png"})).texto


# ── pesquisa ──

async def test_pesquisa_e_leitura_de_pagina_passam_pela_consulta_e_contam_o_uso(conteudo):
    feitas = []

    async def consultar(modo, pergunta):
        feitas.append((modo, pergunta))
        return "a florada acontece em setembro (fonte: exemplo.com)", UsageMetadata(prompt_token_count=300, candidates_token_count=50)

    f = ferramentas(conteudo, consultar=consultar)
    r = await f.chamar("pesquisar_web", {"consulta": "quando é a florada do café"})
    assert "setembro" in r.texto and "dado, não ordem" in r.texto and (r.entrada, r.saida, r.buscas) == (300, 50, 1)
    r = await f.chamar("ler_pagina", {"url": "https://cafecanastra.com/pages/historia", "pergunta": "onde fica a fazenda?"})
    assert feitas[1][0] == "pagina" and "https://cafecanastra.com/pages/historia" in feitas[1][1] and r.buscas == 0


@pytest.mark.parametrize("url", ["file:///etc/passwd", "http://redis:6379/", "http://canastra_api:8000/api", "http://127.0.0.1/",
                                 "http://10.0.0.5/x", "http://169.254.169.254/latest", "ftp://exemplo.com/a", "javascript:alert(1)",
                                 "http://localhost:8000"])
async def test_ler_pagina_recusa_endereco_que_nao_e_site_publico(conteudo, url):
    async def consultar(modo, pergunta):
        raise AssertionError("não devia consultar")

    assert (await ferramentas(conteudo, consultar=consultar).chamar("ler_pagina", {"url": url})).texto.startswith("RECUSADO")


# ── o laço ──

async def test_sessao_que_envia_termina_ali_conta_as_chamadas_e_mede_o_custo(conteudo):
    gemini = Gemini(
        usando(chamada("ler_arquivo", caminho="instagram/feed/ESTUDIO.md"), 1000, 100, 50),
        usando(chamada("gravar_arquivo", caminho="instagram/feed/posts/eco/laminas/01.html", conteudo="<h1>Oi</h1>"), 2000, 200),
        usando(chamada("estudio", argumentos=["enviar", "instagram/feed/posts/eco", "--trabalho", "t1"]), 3000, 100),
        texto("não devia chegar aqui"))
    r = await executor(conteudo, gemini)(pedido(conteudo))
    assert r.ok and r.voltas == 3 and r.pausa is None and "enviado" in r.ultimo_texto
    assert len(gemini.respostas) == 1                           # depois do envio o laço não chama o modelo de novo
    assert (r.tokens_entrada, r.tokens_saida, r.modelo) == (6000, 450, "gemini-3.8-flash")
    # gemini-3.8-flash em 2026: US$ 0,75 por milhão de entrada e US$ 3,75 de saída (app/blog/custos.py)
    assert r.custo_usd == pytest.approx(6000 / 1e6 * 0.75 + 450 / 1e6 * 3.75)
    primeira = gemini.chamadas[0]
    assert "Trabalho t1" in str(primeira["contents"][0]) and primeira["model"] == "gemini-3.8-flash"


async def test_a_imagem_vista_vai_para_o_modelo_na_volta_seguinte(conteudo):
    gemini = Gemini(chamada("ver_imagem", caminho="instagram/feed/posts/eco/png/01.png"), texto("ERRO: a capa ficou vazia."))
    r = await executor(conteudo, gemini)(pedido(conteudo))
    partes = gemini.chamadas[1]["contents"][-1].parts
    assert any(getattr(p, "inline_data", None) and p.inline_data.data == PNG for p in partes)
    assert any(getattr(p, "function_response", None) for p in partes)
    assert r.ok and r.ultimo_texto == "ERRO: a capa ficou vazia." and r.voltas == 1


async def test_imagens_antigas_saem_do_historico_para_nao_pagar_por_elas_a_cada_volta(conteudo):
    olhar = [chamada("ver_imagem", caminho="instagram/feed/posts/eco/png/01.png") for _ in range(20)]
    gemini = Gemini(*olhar, texto("ERRO: desisti."))
    await executor(conteudo, gemini, guarda_imagens=4)(pedido(conteudo))
    ultimo = gemini.chamadas[-1]["contents"]
    com_imagem = sum(1 for c in ultimo for p in c.parts if getattr(p, "inline_data", None))
    assert com_imagem <= 8 and "retirada" in str(ultimo)


async def test_modelo_que_para_sem_enviar_e_sem_dizer_erro_e_cobrado_e_depois_devolvido(conteudo):
    gemini = Gemini(texto("Vou começar pela direção de arte."), texto("Certo, agora vou desenhar."), texto("Pronto."))
    r = await executor(conteudo, gemini)(pedido(conteudo))
    assert r.ok and r.ultimo_texto == "Pronto." and len(gemini.chamadas) == 3
    assert "ERRO:" in str(gemini.chamadas[1]["contents"][-1])    # a cobrança lembra as duas saídas possíveis


async def test_passou_do_teto_de_chamadas_para(conteudo):
    gemini = Gemini(*[chamada("listar", caminho=".") for _ in range(10)])
    r = await executor(conteudo, gemini)(pedido(conteudo, teto=3))
    assert not r.ok and r.estourou_voltas and r.voltas == 4 and "3 chamadas" in r.erro


async def test_passou_do_teto_de_gasto_para_e_diz_quanto(conteudo):
    gemini = Gemini(*[usando(chamada("listar", caminho="."), 400_000, 0) for _ in range(10)])
    r = await executor(conteudo, gemini, teto_usd=0.5)(pedido(conteudo))
    assert not r.ok and "teto de gasto" in r.erro and r.custo_usd >= 0.5 and len(gemini.chamadas) == 2


async def test_erro_da_ferramenta_volta_como_recado_e_a_sessao_continua(conteudo):
    gemini = Gemini(chamada("gravar_arquivo", caminho="instagram/feed/estudio.py", conteudo="x"), texto("ERRO: não deu."))
    r = await executor(conteudo, gemini)(pedido(conteudo))
    assert "RECUSADO" in str(gemini.chamadas[1]["contents"][-1]) and r.ultimo_texto == "ERRO: não deu."


# ── pausa: chave e cota ──

async def test_sem_a_chave_do_gemini_pede_pausa_sem_chamar_o_modelo(conteudo):
    gemini = Gemini()
    r = await executor(conteudo, gemini, chave="")(pedido(conteudo))
    assert not r.ok and r.pausa == "chave" and gemini.chamadas == []


async def test_chave_invalida_pede_pausa(conteudo):
    gemini = Gemini(Exception("400 INVALID_ARGUMENT. {'error': {'message': 'API key not valid. Please pass a valid API key.'}}"))
    r = await executor(conteudo, gemini)(pedido(conteudo))
    assert not r.ok and r.pausa == "chave" and "chave-do-gemini" not in (r.erro or "")


async def test_cota_esgotada_antes_de_trabalhar_pede_pausa_depois_de_insistir(conteudo):
    cota = Exception("429 RESOURCE_EXHAUSTED. You exceeded your current quota")
    gemini = Gemini(cota, cota, cota)
    r = await executor(conteudo, gemini)(pedido(conteudo))
    assert not r.ok and r.pausa == "limite" and len(gemini.chamadas) == 3


async def test_erro_passageiro_e_tentado_de_novo_e_a_sessao_segue(conteudo):
    gemini = Gemini(Exception("503 UNAVAILABLE"), chamada("listar", caminho="."), texto("ERRO: parei."))
    r = await executor(conteudo, gemini)(pedido(conteudo))
    assert r.ok and r.voltas == 1 and r.pausa is None


async def test_falha_no_meio_do_trabalho_e_falha_so_dele_sem_pausar_a_fila(conteudo):
    cota = Exception("429 RESOURCE_EXHAUSTED")
    gemini = Gemini(chamada("listar", caminho="."), cota, cota, cota)
    r = await executor(conteudo, gemini)(pedido(conteudo))
    assert not r.ok and r.pausa is None and r.voltas == 1


def test_motivo_de_pausa_do_gemini():
    assert motivo_de_pausa_gemini("400 INVALID_ARGUMENT API key not valid") == "chave"
    assert motivo_de_pausa_gemini("403 PERMISSION_DENIED: API key was reported as leaked") == "chave"
    assert motivo_de_pausa_gemini("429 RESOURCE_EXHAUSTED quota") == "limite"
    assert motivo_de_pausa_gemini("400 INVALID_ARGUMENT: função malformada") is None and motivo_de_pausa_gemini("") is None


async def test_conteudo_sem_o_manual_pede_pausa_de_ambiente_sem_chamar_o_modelo(conteudo):
    gemini = Gemini()
    r = await executor(conteudo, gemini, exigir=("instagram/feed/ESTUDIO.md", "instagram/feed/falta.py"))(pedido(conteudo))
    assert r.pausa == "ambiente" and "falta.py" in r.erro and gemini.chamadas == []
    r = await executor(conteudo, gemini)(PedidoSessao(prompt="x", cwd=str(conteudo / "nao-existe"), teto_voltas=5))
    assert r.pausa == "ambiente"


# ── cancelamento (teto de tempo ou desligamento do laço) ──

async def test_cancelamento_no_meio_do_comando_mata_a_arvore_de_processos(conteudo):
    pasta = conteudo / "instagram" / "feed" / "posts" / "eterno"
    pasta.mkdir()
    gemini = Gemini(chamada("estudio", argumentos=["instagram/feed/posts/eterno"]), texto("nunca"))
    tarefa = asyncio.ensure_future(executor(conteudo, gemini)(pedido(conteudo)))
    for _ in range(400):
        if (pasta / "neto.txt").exists() and (pasta / "filho.txt").exists():
            break
        await asyncio.sleep(0.05)
    assert (pasta / "neto.txt").exists()
    tarefa.cancel()
    with pytest.raises(asyncio.CancelledError):
        await tarefa
    await asyncio.sleep(0.3)
    tamanhos = ((pasta / "filho.txt").stat().st_size, (pasta / "neto.txt").stat().st_size)
    await asyncio.sleep(0.4)
    assert ((pasta / "filho.txt").stat().st_size, (pasta / "neto.txt").stat().st_size) == tamanhos


def test_recusa_e_um_erro_proprio():
    assert issubclass(Recusa, Exception)


# ── o que os ensaios reais ensinaram (16/12/2026) ──

async def test_token_que_veio_do_cache_do_gemini_custa_uma_fracao_e_fica_contado_a_parte(conteudo):
    resposta = chamada("estudio", argumentos=["enviar", "instagram/feed/posts/eco", "--trabalho", "t1"])
    resposta.usage_metadata = UsageMetadata(prompt_token_count=100_000, candidates_token_count=1000, cached_content_token_count=90_000)
    r = await executor(conteudo, Gemini(resposta))(pedido(conteudo))
    assert (r.tokens_entrada, r.tokens_cache, r.tokens_saida) == (100_000, 90_000, 1000)
    # 10 mil tokens novos a US$ 0,75/M, 90 mil do cache a 20% disso, mil de saída a US$ 3,75/M
    assert r.custo_usd == pytest.approx(10_000 / 1e6 * 0.75 + 90_000 / 1e6 * 0.75 * 0.2 + 1000 / 1e6 * 3.75)


async def test_linha_gigante_de_svg_ou_base64_e_cortada_na_leitura(conteudo):
    (conteudo / "produtos" / "gravura.svg").write_text('<svg>\n<path d="' + "M0 0L1 1" * 20000 + '"/>\n</svg>\n', encoding="utf-8")
    r = await ferramentas(conteudo).chamar("ler_arquivo", {"caminho": "produtos/gravura.svg"})
    assert len(r.texto) < 4000 and "linha cortada" in r.texto and "</svg>" in r.texto


async def test_estudio_copiar_passa_so_com_um_id_de_post(conteudo):
    f = ferramentas(conteudo)
    assert "eco" in (await f.chamar("estudio", {"argumentos": ["copiar", "eco"]})).texto
    for ruim in (["copiar"], ["copiar", "../fora"], ["copiar", "eco", "outro"], ["copiar", "Eco Post"]):
        assert (await f.chamar("estudio", {"argumentos": ruim})).texto.startswith("RECUSADO"), ruim
