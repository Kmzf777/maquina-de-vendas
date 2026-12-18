"""A sessão do Claude de um trabalho do estúdio: um processo `claude -p` dentro do contêiner `estudio`.

Permissões: a sessão roda sozinha, então nada pode ficar esperando aprovação. Em vez de liberar tudo
(`--dangerously-skip-permissions`), o modo é `dontAsk` com `--permission-prompts none`: o que está em
FERRAMENTAS_LIBERADAS passa e todo o resto é negado na hora. Escrever arquivo só dentro de `instagram/feed/posts/`;
Bash só para o `estudio.py`. Sem navegador e sem MCP (`--no-chrome`, `--strict-mcp-config`).

Ambiente: o contêiner sobe com o `.env` inteiro do backend (Supabase, Meta, Gemini, Redis). A sessão recebe uma
lista fechada de variáveis (ENV_PASSA) e nada mais; o que não está na lista não chega ao processo do `claude` nem
aos comandos que ele roda.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import signal
import subprocess
from dataclasses import dataclass
from typing import Awaitable, Callable, Mapping, Sequence

# As ferramentas que existem para a sessão (`--tools`): o resto nem aparece para o modelo.
FERRAMENTAS = ("Read", "Glob", "Grep", "TodoWrite", "WebSearch", "WebFetch", "Edit", "Write", "Bash", "Skill")
# O que passa sem pedir (`--allowedTools`). Caminhos relativos ao `cwd` da sessão (/workspace).
FERRAMENTAS_LIBERADAS = (
    "Read", "Glob", "Grep", "TodoWrite", "WebSearch", "WebFetch",
    "Skill",        # as skills de design e de carrossel em /workspace/.claude/skills (só leitura de instrução)
    "Edit(instagram/feed/posts/**)",
    "Write(instagram/feed/posts/**)",
    "Bash(python instagram/feed/estudio.py:*)",
)

# Tudo o que a sessão herda do contêiner. HOME e CLAUDE_CONFIG_DIR: onde o CLI acha o login; CHROME_BIN e FEED_API_*:
# o que o `estudio.py` lê. As últimas só existem no Windows (os testes rodam lá) e não carregam segredo.
ENV_PASSA = ("HOME", "PATH", "LANG", "LANGUAGE", "LC_ALL", "LC_CTYPE", "TZ", "TMPDIR", "CHROME_BIN", "CLAUDE_CONFIG_DIR",
             "FEED_API_URL", "FEED_API_TOKEN",
             "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "TEMP", "TMP", "USERPROFILE", "APPDATA", "LOCALAPPDATA")
ENV_FIXO = {"DISABLE_AUTOUPDATER": "1", "PYTHONUTF8": "1"}

LIMITE_LINHA = 64 * 1024 * 1024     # uma linha do stream maior que isto é descartada (imagem lida vem em base64)
ESPERA_MORTE_S = 3.0

# Medido em 15/12/2026 (CLI 2.1.345): com o login vencido o CLI escreve "Failed to authenticate...", emite um
# `result` de sucesso e sai com código 1. Sem credencial nenhuma: "Invalid API key · Please run /login".
_SEM_LOGIN = re.compile(r"failed to authenticate|oauth (session|token)[^.\n]{0,40}expired|invalid api key|please run /login"
                        r"|not logged in|authentication_error", re.I)
# "credit balance is too low": a conta da API da Anthropic (ANTHROPIC_API_KEY, pago por uso) ficou sem crédito.
_SEM_COTA = re.compile(r"usage limit reached|you'?ve hit your (usage )?limit|hit your limit|credit balance is too low", re.I)


@dataclass
class PedidoSessao:
    prompt: str
    cwd: str                # a pasta do conteúdo (/workspace)
    teto_voltas: int        # teto de chamadas de ferramenta


@dataclass
class ResultadoSessao:
    ok: bool
    erro: str | None = None
    ultimo_texto: str | None = None     # onde fica a linha `ERRO: ...` quando a sessão desiste
    voltas: int = 0                     # chamadas de ferramenta
    custo_usd: float | None = None
    estourou_voltas: bool = False
    # A sessão nem começou por um motivo que vale para todos os trabalhos: "login" (do Claude, vencido ou ausente),
    # "chave" (a chave da API do motor falta ou foi recusada), "limite" (cota de uso do motor) ou "ambiente" (o motor
    # não abre, ou falta a pasta do conteúdo). O laço pausa a fila.
    pausa: str | None = None
    # O que a sessão gastou. O motor Claude só sabe o custo (o CLI informa); o Gemini conta os tokens e calcula.
    tokens_entrada: int = 0             # inclui os que vieram do cache
    tokens_cache: int = 0
    tokens_saida: int = 0
    buscas: int = 0
    modelo: str | None = None


ExecutorSessao = Callable[[PedidoSessao], Awaitable[ResultadoSessao]]


def argumentos_sessao(modelo: str | None = None) -> list[str]:
    # O prompt vai pelo stdin (`-p` sem valor): nada de aspas nem de limite de linha de comando.
    a = ["-p", "--output-format", "stream-json", "--verbose",
         "--permission-mode", "dontAsk", "--permission-prompts", "none",
         "--tools", ",".join(FERRAMENTAS),
         "--allowedTools", ",".join(FERRAMENTAS_LIBERADAS),
         "--strict-mcp-config", "--no-chrome"]
    if modelo:
        a += ["--model", modelo]
    return a


def env_sessao(pai: Mapping[str, str], extras: Mapping[str, str] | None = None) -> dict[str, str]:
    """O ambiente da sessão: só ENV_PASSA do contêiner, mais `extras` (FEED_API_URL e FEED_API_TOKEN já resolvidos)."""
    env = {k: pai[k] for k in ENV_PASSA if pai.get(k)}
    env.setdefault("LANG", "C.UTF-8")
    env.update(ENV_FIXO)
    env.update({k: v for k, v in (extras or {}).items() if v})
    return env


def motivo_de_pausa(texto: str | None) -> str | None:
    if texto and _SEM_LOGIN.search(texto):
        return "login"
    if texto and _SEM_COTA.search(texto):
        return "limite"
    return None


def _uso(por_modelo) -> dict:
    """Os tokens da sessão, somando todos os modelos que o CLI usou (`modelUsage` do evento final). A entrada conta
    tudo o que entrou, inclusive o que veio do cache. O modelo é o que mais pesou no custo."""
    usos = {m: u for m, u in por_modelo.items() if isinstance(u, dict)} if isinstance(por_modelo, dict) else {}

    def soma(*chaves) -> int:
        return sum(int(u.get(k) or 0) for u in usos.values() for k in chaves)

    return {"tokens_entrada": soma("inputTokens", "cacheReadInputTokens", "cacheCreationInputTokens"),
            "tokens_cache": soma("cacheReadInputTokens"), "tokens_saida": soma("outputTokens"), "buscas": soma("webSearchRequests"),
            "modelo": max(usos, key=lambda m: float(usos[m].get("costUSD") or 0)) if usos else None}


def eventos_da_linha(linha: bytes | str) -> list[tuple]:
    """Uma linha do stream-json vira eventos: ("texto", str), ("ferramenta", nome), ("fim", {...}) ou ("outro", tipo)."""
    try:
        d = json.loads(linha)
    except (ValueError, UnicodeDecodeError):
        return []
    if not isinstance(d, dict):
        return []
    tipo = d.get("type")
    if tipo == "assistant":
        if d.get("parent_tool_use_id"):     # mensagem de subagente: não é a sessão principal
            return [("outro", tipo)]
        eventos = []
        conteudo = (d.get("message") or {}).get("content")
        for b in conteudo if isinstance(conteudo, list) else []:
            if not isinstance(b, dict):
                continue
            if b.get("type") == "text" and str(b.get("text") or "").strip():
                eventos.append(("texto", str(b["text"])))
            elif b.get("type") == "tool_use":
                eventos.append(("ferramenta", str(b.get("name") or "")))
        return eventos or [("outro", tipo)]
    if tipo == "result":
        # Subtipos de erro (error_max_turns, error_during_execution...) trazem `errors` em vez de `result`.
        ok = not d.get("is_error") and (d.get("subtype") or "success") == "success"
        resultado = d.get("result") if isinstance(d.get("result"), str) else ""
        erros = "\n".join(str(x) for x in d["errors"]) if isinstance(d.get("errors"), list) and d["errors"] else ""
        return [("fim", {"ok": ok, "erro": None if ok else (resultado or erros or str(d.get("subtype") or "erro")),
                         "texto": resultado, "custo_usd": d.get("total_cost_usd"), **_uso(d.get("modelUsage"))})]
    return [("outro", tipo)]


async def _linhas(stream):
    """As linhas do stdout sem o limite de 64 KB do `readline` do asyncio (um resultado de ferramenta passa disso)."""
    partes: list[bytes] = []
    tamanho = 0
    while True:
        bloco = await stream.read(65536)
        if not bloco:
            break
        if b"\n" not in bloco:
            tamanho += len(bloco)
            if tamanho <= LIMITE_LINHA:
                partes.append(bloco)
            continue
        *completas, resto = (b"".join(partes) + bloco).split(b"\n")
        if tamanho > LIMITE_LINHA:
            completas = completas[1:]       # o começo desta linha foi descartado: ela não é JSON inteiro
        partes, tamanho = [resto], len(resto)
        for linha in completas:
            if linha.strip():
                yield linha
    resto = b"".join(partes)
    if resto.strip() and tamanho <= LIMITE_LINHA:
        yield resto


def _sinalizar(proc, sinal_posix: int) -> None:
    """Manda o sinal para a árvore inteira: o claude abre filhos (python, Chromium do render) que morrem junto."""
    if proc.returncode is not None:
        return
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True, timeout=15)
        else:
            os.killpg(proc.pid, sinal_posix)    # start_new_session=True: o pid do filho é o id do grupo
    except (OSError, subprocess.SubprocessError):
        pass


async def _garantir_morte(proc) -> None:
    try:
        await asyncio.wait_for(proc.wait(), ESPERA_MORTE_S)
    except asyncio.TimeoutError:
        _sinalizar(proc, getattr(signal, "SIGKILL", signal.SIGTERM))
        try:
            await asyncio.wait_for(proc.wait(), ESPERA_MORTE_S)
        except asyncio.TimeoutError:
            pass


def criar_executor(*, bin: str = "claude", args_antes: Sequence[str] = (), modelo: str | None = None,
                   env: Mapping[str, str] | None = None, extras: Mapping[str, str] | None = None,
                   exigir: Sequence[str] = ()) -> ExecutorSessao:
    """Executor real. `exigir`: arquivos que têm de existir na pasta do conteúdo para a sessão valer a pena.
    Conta as chamadas de ferramenta no stream e mata a sessão quando passam do teto; cancelado
    (teto de tempo ou desligamento do laço), mata a árvore de processos antes de devolver o cancelamento.
    Fora o cancelamento, sempre devolve um ResultadoSessao: nunca levanta."""

    async def executar(p: PedidoSessao) -> ResultadoSessao:
        if not os.path.isdir(p.cwd):
            return ResultadoSessao(ok=False, erro=f"a pasta do conteúdo não existe: {p.cwd}", pausa="ambiente")
        faltam = [a for a in exigir if not os.path.isfile(os.path.join(p.cwd, a))]
        if faltam:
            return ResultadoSessao(ok=False, erro=f"falta na pasta do conteúdo: {', '.join(faltam)}", pausa="ambiente")
        grupo = {} if os.name == "nt" else {"start_new_session": True}
        try:
            proc = await asyncio.create_subprocess_exec(
                bin, *args_antes, *argumentos_sessao(modelo), cwd=p.cwd, env=env_sessao(os.environ if env is None else env, extras),
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, **grupo)
        except OSError as exc:
            return ResultadoSessao(ok=False, erro=f"não consegui abrir o claude: {exc}", pausa="ambiente")

        voltas, eventos, estourou = 0, 0, False
        ultimo_texto: str | None = None
        fim: dict | None = None
        stderr = b""
        escalada: list[asyncio.Future] = []

        async def escrever() -> None:
            try:
                proc.stdin.write(p.prompt.encode("utf-8"))
                await proc.stdin.drain()
                proc.stdin.close()
            except (OSError, RuntimeError):
                pass        # o processo morreu antes de ler o stdin; o desfecho sai pelo código de saída

        async def ler() -> None:
            nonlocal voltas, eventos, estourou, ultimo_texto, fim
            async for linha in _linhas(proc.stdout):
                for tipo, valor in eventos_da_linha(linha):
                    eventos += 1
                    if tipo == "texto":
                        ultimo_texto = valor
                    elif tipo == "fim":
                        fim = valor         # pode haver mais de um `result`; vale o último
                    elif tipo == "ferramenta":
                        voltas += 1
                        if voltas > p.teto_voltas and not estourou:
                            estourou = True
                            _sinalizar(proc, signal.SIGTERM)
                            escalada.append(asyncio.ensure_future(_garantir_morte(proc)))   # não morreu: SIGKILL

        async def ler_stderr() -> None:
            nonlocal stderr
            while True:
                bloco = await proc.stderr.read(4096)
                if not bloco:
                    return
                stderr = (stderr + bloco)[-2000:]

        try:
            await asyncio.gather(escrever(), ler(), ler_stderr())
            codigo = await proc.wait()
        except asyncio.CancelledError:
            _sinalizar(proc, signal.SIGTERM)
            await asyncio.shield(_garantir_morte(proc))
            raise
        finally:
            if proc.returncode is None:
                _sinalizar(proc, getattr(signal, "SIGKILL", signal.SIGTERM))

        erro_stderr = stderr.decode("utf-8", "replace").strip()
        base = {"ultimo_texto": ultimo_texto, "voltas": voltas, "custo_usd": (fim or {}).get("custo_usd"),
                **{k: (fim or {}).get(k) or (None if k == "modelo" else 0) for k in ("tokens_entrada", "tokens_cache", "tokens_saida", "buscas", "modelo")}}
        if estourou:
            return ResultadoSessao(ok=False, erro=f"passou de {p.teto_voltas} chamadas de ferramenta", estourou_voltas=True, **base)
        if fim and fim["ok"] and codigo != 0:
            # Código de saída manda: é assim que o login vencido aparece (ver _SEM_LOGIN).
            r = ResultadoSessao(ok=False, erro=(ultimo_texto or fim["texto"] or f"o claude saiu com código {codigo}")[:300], **base)
        elif fim:
            r = ResultadoSessao(ok=fim["ok"], erro=fim["erro"], **base)
        else:
            r = ResultadoSessao(ok=False, erro=f"o claude saiu com código {codigo}: {erro_stderr[-300:]}".rstrip(": "), **base)
        if not r.ok and voltas == 0:
            # Falhou sem ter feito nada: ou é o login/cota (vale para todo trabalho), ou o CLI nem falou
            # (opção desconhecida, instalação quebrada). Sessão que trabalhou e falhou é falha só do trabalho.
            r.pausa = motivo_de_pausa(" ".join(x for x in (ultimo_texto, (fim or {}).get("texto"), r.erro, erro_stderr) if x))
            if not r.pausa and eventos == 0:
                r.pausa = "ambiente"
        return r

    return executar
