"""Estúdio de feed na VPS: o executor da sessão (app/feed/estudio/sessao.py) contra um "claude" falso, um script em
Python que fala stream-json. Nada aqui chama o `claude` de verdade nem a rede.

Cobre: argumentos e permissões, ambiente limpo (nenhum segredo do backend chega à sessão), contagem de chamadas de
ferramenta, último texto, teto de chamadas, cancelamento matando a árvore de processos e o login vencido."""
import asyncio
import json
import sys

import pytest

from app.feed.estudio.sessao import (FERRAMENTAS_LIBERADAS, PedidoSessao, argumentos_sessao, criar_executor, env_sessao,
                                     eventos_da_linha, motivo_de_pausa)

FALSO = r'''
import json, os, subprocess, sys, time

def diz(o):
    sys.stdout.write(json.dumps(o) + "\n"); sys.stdout.flush()

def texto(t):
    diz({"type": "assistant", "message": {"content": [{"type": "text", "text": t}]}})

def ferramenta(i):
    diz({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "t%d" % i, "name": "Read", "input": {}}]}})

if len(sys.argv) > 1 and sys.argv[1] == "neto":
    while True:
        open(sys.argv[2], "a").write("x"); time.sleep(0.02)

prompt = sys.stdin.buffer.read().decode("utf-8")
modo = prompt.split("\n")[0]
diz({"type": "system", "subtype": "init"})
if modo == "normal":
    ferramenta(1); ferramenta(2)
    diz({"type": "assistant", "parent_tool_use_id": "t1", "message": {"content": [{"type": "tool_use", "id": "s1", "name": "Read", "input": {}}]}})
    texto(json.dumps({"args": sys.argv[1:], "env": dict(os.environ), "cwd": os.getcwd(), "prompt": prompt}))
    diz({"type": "result", "subtype": "success", "is_error": False, "total_cost_usd": 0.5, "result": "ok"})
elif modo == "gigante":
    diz({"type": "user", "message": {"content": [{"type": "tool_result", "content": "x" * 300000}]}})
    ferramenta(1); texto("enviado")
    diz({"type": "result", "subtype": "success", "is_error": False})
elif modo == "falha":
    ferramenta(1)
    diz({"type": "result", "subtype": "error_during_execution", "is_error": True, "errors": ["quebrou"]})
elif modo == "sem-login":
    texto("Failed to authenticate. API Error: 401 OAuth session expired")
    diz({"type": "result", "subtype": "success", "is_error": False, "total_cost_usd": 0, "result": "Failed to authenticate. API Error: 401 OAuth session expired"})
    sys.exit(1)
elif modo == "sem-credencial":
    diz({"type": "result", "subtype": "success", "is_error": True, "result": "Invalid API key · Please run /login"})
    sys.exit(1)
elif modo == "fala-de-login":
    ferramenta(1); texto("ERRO: a referência respondeu Failed to authenticate")
    diz({"type": "result", "subtype": "success", "is_error": False})
elif modo == "morre":
    sys.stderr.write("deu ruim no meio"); sys.exit(3)
else:  # eterno: uma ferramenta a cada 20 ms, para sempre, com um processo neto vivo junto
    pasta = prompt.split("\n")[1]
    subprocess.Popen([sys.executable, __file__, "neto", os.path.join(pasta, "neto.txt")])
    while not os.path.exists(os.path.join(pasta, "neto.txt")):   # só começa com o neto já vivo
        time.sleep(0.02)
    i = 0
    while True:
        i += 1; ferramenta(i); open(os.path.join(pasta, "filho.txt"), "a").write("x"); time.sleep(0.02)
'''

SEGREDOS_DO_BACKEND = {
    "SUPABASE_URL": "https://x.supabase.co", "SUPABASE_SERVICE_KEY": "chave-do-supabase", "SUPABASE_JWT_SECRET": "jwt",
    "META_IG_TOKEN": "token-da-meta", "META_ACCESS_TOKEN": "outro-da-meta", "GEMINI_API_KEY": "chave-do-gemini",
    "REDIS_URL": "redis://:senha@redis:6379", "AGENTE_FEED_TOKEN": "token-do-feed", "AGENTE_PEDIDOS_TOKEN": "token-pedidos",
    "ANTHROPIC_API_KEY": "sk-ant-x", "OPENAI_API_KEY": "sk-x", "SHOPIFY_CLIENT_SECRET": "s", "BLING_CLIENT_SECRET": "b",
    "SENTRY_DSN": "https://dsn", "DATABASE_URL": "postgres://u:p@db/x", "CENTRAL_ADMIN_PHONE": "5534999999999",
}


@pytest.fixture
def falso(tmp_path):
    arquivo = tmp_path / "claude_falso.py"
    arquivo.write_text(FALSO, encoding="utf-8")
    return arquivo


def executor(falso, **extra):
    import os
    pai = {**os.environ, **SEGREDOS_DO_BACKEND, "CHROME_BIN": "/usr/local/bin/chromium-estudio"}
    return criar_executor(bin=sys.executable, args_antes=[str(falso)], env=pai,
                          extras={"FEED_API_URL": "http://canastra_api:8000", "FEED_API_TOKEN": "token-do-feed"}, **extra)


def pedido(modo, pasta, teto=100):
    return PedidoSessao(prompt=f"{modo}\n{pasta}\nresto do pedido com acento: lâmina", cwd=str(pasta), teto_voltas=teto)


# ── argumentos e ambiente (puros) ──

def test_argumentos_sem_perguntas_sem_liberar_tudo_sem_navegador_e_sem_mcp():
    a = argumentos_sessao()
    assert a[:4] == ["-p", "--output-format", "stream-json", "--verbose"]
    assert a[a.index("--permission-mode") + 1] == "dontAsk"
    assert "--dangerously-skip-permissions" not in a and "--allow-dangerously-skip-permissions" not in a
    assert "--chrome" not in a and "--mcp-config" not in a and "--strict-mcp-config" in a
    assert not any("mcp__" in x for x in a)
    assert "--model" not in a
    assert argumentos_sessao("claude-sonnet-4-5")[-2:] == ["--model", "claude-sonnet-4-5"]


def test_ferramentas_liberadas_escrita_so_nos_posts_e_bash_so_para_o_estudio_py():
    liberadas = argumentos_sessao()[argumentos_sessao().index("--allowedTools") + 1].split(",")
    assert liberadas == list(FERRAMENTAS_LIBERADAS)
    assert set(liberadas) == {"Read", "Glob", "Grep", "TodoWrite", "WebSearch", "WebFetch", "Edit(instagram/feed/posts/**)",
                              "Write(instagram/feed/posts/**)", "Bash(python instagram/feed/estudio.py:*)", "Skill"}
    for solta in ("Edit", "Write", "Bash", "NotebookEdit", "Task", "Agent"):
        assert solta not in liberadas


def test_ambiente_da_sessao_so_leva_o_necessario():
    pai = {**SEGREDOS_DO_BACKEND, "HOME": "/root", "PATH": "/usr/local/bin:/usr/bin", "LANG": "C.UTF-8", "CHROME_BIN": "/c",
           "FEED_API_URL": "http://errada", "QUALQUER_OUTRA": "x"}
    env = env_sessao(pai, {"FEED_API_URL": "http://canastra_api:8000", "FEED_API_TOKEN": "token-do-feed"})
    assert env["HOME"] == "/root" and env["PATH"] == "/usr/local/bin:/usr/bin" and env["LANG"] == "C.UTF-8"
    assert env["CHROME_BIN"] == "/c" and env["FEED_API_URL"] == "http://canastra_api:8000" and env["FEED_API_TOKEN"] == "token-do-feed"
    for nome in [*SEGREDOS_DO_BACKEND, "QUALQUER_OUTRA"]:
        assert nome not in env, nome
    vazados = [v for v in SEGREDOS_DO_BACKEND.values() if v in env.values() and v != "token-do-feed"]
    assert vazados == []


def test_ambiente_sem_locale_ganha_utf8():
    assert env_sessao({"PATH": "/usr/bin"})["LANG"] == "C.UTF-8"


def test_eventos_da_linha():
    assert eventos_da_linha(b"isto nao e json") == [] and eventos_da_linha(b"[1]") == []
    assert eventos_da_linha(json.dumps({"type": "assistant", "message": {"content": [
        {"type": "text", "text": "oi"}, {"type": "tool_use", "name": "Read"}]}})) == [("texto", "oi"), ("ferramenta", "Read")]
    fim = eventos_da_linha(json.dumps({"type": "result", "subtype": "error_max_turns", "errors": ["a", "b"]}))[0]
    assert fim[0] == "fim" and fim[1]["ok"] is False and fim[1]["erro"] == "a\nb"


def test_motivo_de_pausa_reconhece_login_vencido_e_ausente():
    assert motivo_de_pausa("Failed to authenticate. API Error: 401") == "login"
    assert motivo_de_pausa("OAuth session expired") == "login"
    assert motivo_de_pausa("Invalid API key · Please run /login") == "login"
    assert motivo_de_pausa("processo saiu com código 1") is None and motivo_de_pausa("") is None


# ── o processo ──

async def test_sessao_que_termina_bem_conta_chamadas_guarda_o_texto_e_roda_na_pasta_do_conteudo(falso, tmp_path):
    r = await executor(falso, modelo="claude-opus-4-5")(pedido("normal", tmp_path))
    assert r.ok is True and r.erro is None and r.pausa is None
    assert r.voltas == 2                         # a chamada do subagente (parent_tool_use_id) não conta
    assert r.custo_usd == 0.5
    visto = json.loads(r.ultimo_texto)
    assert visto["args"][-2:] == ["--model", "claude-opus-4-5"] and "dontAsk" in visto["args"]
    import os
    assert os.path.samefile(visto["cwd"], tmp_path)
    assert visto["prompt"].endswith("lâmina")    # o pedido chega pelo stdin, em UTF-8


async def test_nenhum_segredo_do_backend_chega_ao_processo_da_sessao(falso, tmp_path):
    r = await executor(falso)(pedido("normal", tmp_path))
    env = json.loads(r.ultimo_texto)["env"]
    assert env["FEED_API_URL"] == "http://canastra_api:8000" and env["FEED_API_TOKEN"] == "token-do-feed"
    assert env["CHROME_BIN"] == "/usr/local/bin/chromium-estudio" and env.get("PATH")
    for nome, valor in SEGREDOS_DO_BACKEND.items():
        assert nome not in env, nome
        if valor != "token-do-feed":
            assert valor not in env.values(), nome
    assert not [k for k in env if any(x in k.upper() for x in ("SUPABASE", "META_", "GEMINI", "REDIS", "ANTHROPIC", "SENTRY"))]


async def test_linha_gigante_no_stream_nao_quebra_a_leitura(falso, tmp_path):
    r = await executor(falso)(pedido("gigante", tmp_path))
    assert r.ok is True and r.voltas == 1 and r.ultimo_texto == "enviado"


async def test_result_de_erro_vira_falha_com_o_motivo(falso, tmp_path):
    r = await executor(falso)(pedido("falha", tmp_path))
    assert r.ok is False and "quebrou" in r.erro and r.pausa is None


async def test_login_vencido_result_de_sucesso_com_codigo_1_pede_pausa(falso, tmp_path):
    r = await executor(falso)(pedido("sem-login", tmp_path))
    assert r.ok is False and "Failed to authenticate" in r.erro and r.pausa == "login"


async def test_sem_credencial_tambem_pede_pausa(falso, tmp_path):
    r = await executor(falso)(pedido("sem-credencial", tmp_path))
    assert r.ok is False and r.pausa == "login"


async def test_sessao_que_so_cita_a_frase_de_login_nao_pausa(falso, tmp_path):
    r = await executor(falso)(pedido("fala-de-login", tmp_path))
    assert r.ok is True and r.pausa is None


async def test_processo_que_morre_sem_result_devolve_o_codigo_e_o_stderr(falso, tmp_path):
    r = await executor(falso)(pedido("morre", tmp_path))
    assert r.ok is False and "código 3" in r.erro and "deu ruim no meio" in r.erro


async def test_pasta_do_conteudo_que_nao_existe_pede_pausa_de_ambiente(falso, tmp_path):
    r = await executor(falso)(PedidoSessao(prompt="normal", cwd=str(tmp_path / "nao-existe"), teto_voltas=10))
    assert r.ok is False and "pasta do conteúdo não existe" in r.erro and r.pausa == "ambiente"


async def test_conteudo_sem_o_manual_pede_pausa_de_ambiente_sem_abrir_o_claude(falso, tmp_path):
    r = await executor(falso, exigir=("instagram/feed/ESTUDIO.md",))(pedido("normal", tmp_path))
    assert r.ok is False and "instagram/feed/ESTUDIO.md" in r.erro and r.pausa == "ambiente" and r.voltas == 0
    (tmp_path / "instagram" / "feed").mkdir(parents=True)
    (tmp_path / "instagram" / "feed" / "ESTUDIO.md").write_text("manual", encoding="utf-8")
    assert (await executor(falso, exigir=("instagram/feed/ESTUDIO.md",))(pedido("normal", tmp_path))).ok is True


async def test_claude_que_nao_existe_pede_pausa_de_ambiente(tmp_path):
    exe = criar_executor(bin=str(tmp_path / "claude-que-nao-existe"), env={"PATH": str(tmp_path)})
    r = await exe(PedidoSessao(prompt="normal", cwd=str(tmp_path), teto_voltas=10))
    assert r.ok is False and "não consegui abrir o claude" in r.erro and r.pausa == "ambiente"


async def _parou_de_crescer(*arquivos) -> bool:
    await asyncio.sleep(0.3)
    antes = [a.stat().st_size for a in arquivos]
    await asyncio.sleep(0.3)
    return antes == [a.stat().st_size for a in arquivos]


async def test_passou_do_teto_de_chamadas_mata_a_sessao_e_o_processo_neto(falso, tmp_path):
    r = await asyncio.wait_for(executor(falso)(pedido("eterno", tmp_path, teto=3)), timeout=20)
    assert r.ok is False and r.estourou_voltas is True and r.voltas > 3
    assert await _parou_de_crescer(tmp_path / "filho.txt", tmp_path / "neto.txt")


async def test_cancelamento_mata_a_arvore_de_processos(falso, tmp_path):
    tarefa = asyncio.ensure_future(executor(falso)(pedido("eterno", tmp_path, teto=100_000)))
    for _ in range(400):                           # espera o neto nascer e o filho escrever a primeira vez
        await asyncio.sleep(0.05)
        if (tmp_path / "neto.txt").exists() and (tmp_path / "filho.txt").exists():
            break
    assert (tmp_path / "neto.txt").exists() and (tmp_path / "filho.txt").exists()
    tarefa.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(tarefa, timeout=20)
    assert await _parou_de_crescer(tmp_path / "filho.txt", tmp_path / "neto.txt")
