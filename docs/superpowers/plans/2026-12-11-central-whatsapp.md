# Central do Rafael no WhatsApp — plano de implementação

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** O número do Rafael passa a falar com uma central (texto, áudio e botões) que conversa com os agentes da operação; na v1, o robô do blog.

**Architecture:** O webhook desvia tudo o que vem do número do dono: botão com prefixo de agente vai para a fila dele; o resto vai para `central:eventos`. Um serviço novo (`central`, imagem `canastra-api`) consome essa fila, transcreve áudio, pergunta ao Gemini qual ferramenta de qual agente usar e responde. A janela de 24 h (pulso, template, pendentes) sai do blog e vai para `app/central/janela.py`, compartilhada por todos os agentes. Cada agente se liga criando `app/<agente>/central.py` com um `AGENTE`.

**Tech Stack:** Python 3.12, FastAPI (webhook), Redis (filas e estado), google-genai (`app.agent.gemini_client.generate` e `transcribe_audio`), Supabase (`blog_custos`), pytest com `asyncio_mode = auto`, Docker Swarm.

**Desenho:** `docs/superpowers/specs/2026-12-11-central-whatsapp-design.md`.

**Regra do Rafael:** teste num commit separado e ANTES do código (cada tarefa tem os dois commits). Nenhum deploy sem o roteiro de aceitação aprovado por ele.

**Ajustes ao desenho, decididos aqui (registrar no desenho na Tarefa 9):**
- Custo por agente pelo prefixo do `item` em `blog_custos` (`central_gemini`, `central_audio`), sem coluna nova e sem migração.
- O histórico da central guarda as últimas 40 mensagens, sem prazo de validade (o FakeRedis não tem `expire`).
- Sem `agentes_ligados`: a lista de agentes já vai no contexto de toda chamada.
- `refazer_esboco` sai: pedir outra versão é um ajuste (`blog_ajustar`).
- A própria central é um agente do registro (`app/central/agente.py`, prefixo `central:`), com a ferramenta `central_custo_do_mes` e os botões de "você quis dizer".
- Com `CENTRAL_ATIVO` desligada, os botões dos agentes ativos continuam indo para eles e o texto do Rafael vai para a ValerIA, como antes. Isso permite publicar o código antes de ligar a central.
- Sem "aviso não urgente" na v1: o blog não tem nenhum aviso que possa esperar. Entra quando um agente precisar.

Todos os comandos rodam em `backend/` do worktree `ValerIA/.claude/worktrees/central-whatsapp`.

---

## Mapa dos arquivos

| Arquivo | Responsabilidade |
|---|---|
| `backend/app/central/__init__.py` | docstring do pacote |
| `backend/app/central/config.py` | `admin()` (número do dono) e `ligada()` (`CENTRAL_ATIVO`) |
| `backend/app/central/janela.py` | janela de 24 h, pulso, template, pendentes, `Prefixado` e migração das chaves do blog (sai de `app/blog/janela.py`) |
| `backend/app/central/registro.py` | `Agente`, `Ferramenta`, lista de agentes, busca por botão e por ferramenta, validação |
| `backend/app/central/agente.py` | a central como agente: fila `central:eventos`, `central_custo_do_mes`, botões `central:` |
| `backend/app/central/roteador.py` | desvio no webhook (substitui `app/blog/roteador.py`) |
| `backend/app/central/cerebro.py` | prompt, declarações, chamada ao Gemini, execução da ferramenta |
| `backend/app/central/worker.py` | serviço `central`: consome a fila, áudio, histórico, pulso e pendentes |
| `backend/app/blog/central.py` | o blog como agente: fila, "esperando", pausa e ferramentas |
| `backend/app/blog/janela.py` | vira só `from app.central.janela import *` |
| `backend/app/blog/roteador.py` | **apagado** |
| `backend/app/blog/custos.py` | `item` em `tokens()`, filtro `central=` em `resumo_mes()`, `cotacao()`, preço do flash-lite |
| `backend/app/blog/worker.py` | usa `blog.central`, `Prefixado`, pausa; perde pulso e pendentes |
| `backend/app/webhook/meta_router.py` | chama `app.central.roteador.capturar` |
| `backend/docker-compose.yml`, `.github/workflows/deploy.yml` | serviço `central` |
| `docs/central-whatsapp.md` | como funciona, variáveis, como ligar um agente, ordem para ligar, roteiro |
| `backend/tests/central_fakes.py` | Redis, Provider e Gemini falsos dos testes da central |
| `backend/tests/test_central_*.py` | testes novos |

---

### Task 1: Fakes dos testes e janela na central

**Files:**
- Create: `backend/tests/central_fakes.py`
- Create: `backend/tests/test_central_janela.py`
- Create: `backend/app/central/__init__.py`, `backend/app/central/config.py`, `backend/app/central/janela.py`
- Modify: `backend/app/blog/janela.py` (vira re-export)

- [ ] **Step 1: Escrever os fakes**

`backend/tests/central_fakes.py`:
```python
"""Fakes dos testes da central: Redis com lpop, provider do WhatsApp e Gemini."""
from app.agent.gemini_client import FunctionCall, GenerateResult, UsageMetadata

ADMIN = "553498861441"


class Redis(dict):
    async def get(self, k): return super().get(k)
    async def set(self, k, v, ex=None, **_): self[k] = v
    async def delete(self, *ks): [self.pop(k, None) for k in ks]
    async def rpush(self, k, *vs): self.setdefault(k, []).extend(vs)
    async def lrange(self, k, a, b): return list(super().get(k, []))
    async def lpop(self, k):
        lst = super().get(k) or []
        return lst.pop(0) if lst else None


class Provider:
    def __init__(self):
        self.enviados = []
        self.midia = (b"OGG", "audio/ogg; codecs=opus")

    async def send_text(self, to, body): self.enviados.append(("texto", to, body)); return {"messages": [{}]}
    async def send_interactive_buttons(self, to, body, buttons, image_url=None):
        self.enviados.append(("botoes", to, body, list(buttons))); return {"messages": [{}]}
    async def send_image_bytes(self, to, image_bytes, mimetype="image/png", caption=None):
        self.enviados.append(("imagem", to, caption)); return {"messages": [{}]}
    async def send_template(self, to, template_name, components=None, language_code="pt_BR"):
        self.enviados.append(("template", to, template_name)); return {"messages": [{}]}
    async def download_media(self, media_id):
        if isinstance(self.midia, Exception):
            raise self.midia
        return self.midia


class Gemini:
    """`generate` falso: devolve as respostas da fila, na ordem; Exception na fila é levantada."""

    def __init__(self, *respostas):
        self.respostas = list(respostas)
        self.chamadas = []

    async def __call__(self, model, **kw):
        self.chamadas.append({"model": model, **kw})
        r = self.respostas.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def texto(t: str) -> GenerateResult:
    return GenerateResult(content=None, text=t, usage_metadata=UsageMetadata(prompt_token_count=100, candidates_token_count=20))


def chamada(nome: str, **args) -> GenerateResult:
    return GenerateResult(content=None, text=None, function_calls=[FunctionCall(name=nome, args=args)],
                          usage_metadata=UsageMetadata(prompt_token_count=100, candidates_token_count=20))
```

- [ ] **Step 2: Escrever os testes da janela**

`backend/tests/test_central_janela.py`:
```python
"""Janela de 24 h na central: pulso único para todos os agentes, template, pendentes e migração das chaves do blog."""
import json
from datetime import datetime, timedelta, timezone

from app.central import janela
from tests.central_fakes import ADMIN, Provider, Redis

AGORA = datetime(2026, 12, 11, 15, 0, tzinfo=timezone.utc)


def mensageiro(redis, p):
    return janela.Mensageiro(redis, p, ADMIN, "modelo_util", agora=lambda: AGORA)


async def test_pulso_fala_da_central_e_marca_pendente():
    redis, p = Redis(), Provider()
    await janela.registrar_entrada(redis, AGORA - timedelta(hours=21))
    assert await mensageiro(redis, p).pulso_se_preciso() is True
    assert p.enviados[-1][2].startswith("🤖 Central:")
    assert await janela.pulso_pendente(redis) is True
    assert await mensageiro(redis, p).pulso_se_preciso() is False  # um por janela


async def test_template_marca_pulso_pendente_e_guarda_a_mensagem():
    redis, p = Redis(), Provider()
    assert await mensageiro(redis, p).texto("guardada") is False
    assert p.enviados == [("template", ADMIN, "modelo_util")]
    assert await janela.pulso_pendente(redis) is True
    await janela.limpar_pulso_pendente(redis)
    assert await janela.pulso_pendente(redis) is False
    await janela.registrar_entrada(redis, AGORA)
    assert await mensageiro(redis, p).despejar_pendentes() == 1


async def test_prefixado_poe_o_nome_do_agente_e_respeita_1024():
    redis, p = Redis(), Provider()
    await janela.registrar_entrada(redis, AGORA)
    m = janela.Prefixado(mensageiro(redis, p), "📝 Blog")
    await m.texto("oi")
    await m.botoes("x" * 1100, [("blog:publicar:g", "Publicar")])
    assert p.enviados[0][2] == "📝 Blog: oi"
    assert p.enviados[1][2].startswith("📝 Blog: x") and len(p.enviados[1][2]) == 1024


async def test_migra_as_chaves_do_blog_uma_vez():
    redis = Redis()
    await redis.set("blog:janela:ultima_entrada", AGORA.isoformat())
    await redis.set("blog:janela:pulso_em", AGORA.isoformat())
    await redis.rpush("blog:pendentes", json.dumps({"k": "texto", "corpo": "a"}), json.dumps({"k": "texto", "corpo": "b"}))
    assert await janela.migrar_chaves_do_blog(redis) == 4
    assert await janela.ultima_entrada(redis) == AGORA
    assert len(await redis.lrange(janela.CHAVE_PENDENTES, 0, -1)) == 2
    assert await redis.get("blog:janela:ultima_entrada") is None and await redis.lrange("blog:pendentes", 0, -1) == []
    assert await janela.migrar_chaves_do_blog(redis) == 0


def test_blog_janela_e_a_mesma_da_central():
    from app.blog import janela as antiga
    assert antiga.Mensageiro is janela.Mensageiro and antiga.registrar_entrada is janela.registrar_entrada
```

- [ ] **Step 3: Rodar e ver falhar**

Run: `python -m pytest tests/test_central_janela.py -q`
Expected: FAIL / erro de coleta `ModuleNotFoundError: No module named 'app.central'`.

- [ ] **Step 4: Commit dos testes**

```bash
git add backend/tests/central_fakes.py backend/tests/test_central_janela.py
git commit -m "test(central): janela de 24 h na central, pulso único, Prefixado e migração das chaves do blog (antes do código)"
```

- [ ] **Step 5: Criar o pacote e a config**

`backend/app/central/__init__.py`:
```python
"""Central do Rafael no WhatsApp: conversa com os agentes da operação (desenho: docs/superpowers/specs/2026-12-11-central-whatsapp-design.md)."""
```

`backend/app/central/config.py`:
```python
"""Quem é o dono e se a central está ligada. CENTRAL_* com BLOG_* como valor padrão na transição."""
from __future__ import annotations

import os


def admin() -> str | None:
    bruto = os.environ.get("CENTRAL_ADMIN_PHONE") or os.environ.get("BLOG_ADMIN_PHONE") or ""
    return "".join(c for c in bruto if c.isdigit()) or None


def ligada() -> bool:
    return (os.environ.get("CENTRAL_ATIVO") or "").strip().lower() == "true"


def so_digitos(x: str | None) -> str:
    return "".join(c for c in (x or "") if c.isdigit())
```

- [ ] **Step 6: Mover a janela**

Criar `backend/app/central/janela.py` com o conteúdo abaixo (é o `app/blog/janela.py` de hoje com chaves `central:*`, texto do pulso da central, pulso pendente no lugar do `roteador.aguardar`, `Prefixado` e a migração):
```python
"""Janela de 24 h do WhatsApp com o dono, para a central e todos os agentes (saiu do robô do blog em 11/12/2026).

A Meta só aceita mensagem livre (texto, botões, imagem) até 24 h depois da última mensagem DELE. Com a janela fechada,
sai um modelo de utilidade aprovado (CENTRAL_TEMPLATE_JANELA) e as mensagens ficam guardadas; quando ele responde,
saem na ordem. Para a janela não fechar, quando faltam menos de 4 h a central manda UM pulso, valendo por todos os
agentes; a resposta curta dele só renova a janela (app/central/roteador.py). Desde 01/10/2026 a Meta cobra também a
mensagem dentro da janela: um pulso por janela, no máximo.
"""
from __future__ import annotations

import base64
import json
from datetime import datetime, timedelta, timezone
from typing import Callable

CHAVE_ENTRADA = "central:janela:ultima_entrada"
CHAVE_TEMPLATE = "central:janela:template_em"
CHAVE_PULSO = "central:janela:pulso_em"
CHAVE_PULSO_PENDENTE = "central:janela:pulso_pendente"
CHAVE_PENDENTES = "central:pendentes"
ANTIGAS = {"blog:janela:ultima_entrada": CHAVE_ENTRADA, "blog:janela:template_em": CHAVE_TEMPLATE,
           "blog:janela:pulso_em": CHAVE_PULSO}
ANTIGA_PENDENTES = "blog:pendentes"
DURACAO = timedelta(hours=24)
MARGEM = timedelta(minutes=15)
PULSO_ANTES = timedelta(hours=4)
LIMITE_CORPO = 1024

TEXTO_PULSO = "🤖 Central: responda qualquer coisa (um 👍 basta) para os agentes continuarem falando com você."


def _texto(x):
    return x.decode() if isinstance(x, bytes) else x


async def registrar_entrada(redis, quando: datetime) -> None:
    await redis.set(CHAVE_ENTRADA, quando.isoformat())


async def ultima_entrada(redis) -> datetime | None:
    v = _texto(await redis.get(CHAVE_ENTRADA))
    return datetime.fromisoformat(v) if v else None


async def aberta(redis, agora: datetime) -> bool:
    u = await ultima_entrada(redis)
    return u is not None and agora < u + DURACAO - MARGEM


async def marcar_pulso_pendente(redis) -> None:
    await redis.set(CHAVE_PULSO_PENDENTE, "1", ex=int(DURACAO.total_seconds()))


async def pulso_pendente(redis) -> bool:
    return bool(await redis.get(CHAVE_PULSO_PENDENTE))


async def limpar_pulso_pendente(redis) -> None:
    await redis.delete(CHAVE_PULSO_PENDENTE)


async def migrar_chaves_do_blog(redis) -> int:
    """Primeiro boot da central: traz a janela e as mensagens guardadas pelo blog. Devolve quantas chaves/itens moveu."""
    n = 0
    for velha, nova in ANTIGAS.items():
        v = await redis.get(velha)
        if v is None:
            continue
        if not await redis.get(nova):
            await redis.set(nova, v)
            n += 1
        await redis.delete(velha)
    itens = await redis.lrange(ANTIGA_PENDENTES, 0, -1)
    if itens:
        await redis.rpush(CHAVE_PENDENTES, *itens)
        await redis.delete(ANTIGA_PENDENTES)
        n += len(itens)
    return n


def _corta(s: str | None) -> str | None:
    if s is None or len(s) <= LIMITE_CORPO:
        return s
    return s[: LIMITE_CORPO - 1] + "…"


class Mensageiro:
    """Envia ao dono respeitando a janela. Devolve True se saiu agora, False se ficou guardada."""

    def __init__(self, redis, provider, telefone: str, template: str | None, *, parametros: list[str] | None = None,
                 agora: Callable[[], datetime] | None = None, medidor=None):
        self.redis, self.p, self.tel, self.template = redis, provider, telefone, template
        self.medidor = medidor
        # Os modelos de utilidade aprovados da conta pedem o nome ({{1}}): CENTRAL_TEMPLATE_PARAMETROS=Rafael.
        self.parametros = parametros or []
        self._agora = agora or (lambda: datetime.now(timezone.utc))

    async def _abrir(self) -> None:
        """Manda o modelo de utilidade uma vez a cada 23 h enquanto a janela está fechada."""
        ultimo = _texto(await self.redis.get(CHAVE_TEMPLATE))
        if ultimo and self._agora() - datetime.fromisoformat(ultimo) < timedelta(hours=23):
            return
        if not self.template:
            raise RuntimeError("janela de 24 h fechada e sem CENTRAL_TEMPLATE_JANELA para reabrir")
        comp = [{"type": "body", "parameters": [{"type": "text", "text": x} for x in self.parametros]}] if self.parametros else None
        await self.p.send_template(self.tel, self.template, comp)
        if self.medidor:
            await self.medidor.whatsapp(None, "template")
        await self.redis.set(CHAVE_TEMPLATE, self._agora().isoformat())
        # A resposta do dono ao modelo é só para reabrir (1º teste real do blog: a ValerIA reagiu com ❤️ ao 👍 dele).
        await marcar_pulso_pendente(self.redis)

    async def _enviar(self, item: dict) -> None:
        if self.medidor:
            await self.medidor.whatsapp(None, "mensagem")
        if item["k"] == "texto":
            await self.p.send_text(self.tel, item["corpo"])
        elif item["k"] == "botoes":
            await self.p.send_interactive_buttons(self.tel, item["corpo"], [tuple(b) for b in item["botoes"]])
        elif item["k"] == "imagem":
            await self.p.send_image_bytes(self.tel, base64.b64decode(item["b64"]), mimetype="image/png", caption=item.get("corpo"))

    async def _mandar(self, item: dict) -> bool:
        if await aberta(self.redis, self._agora()):
            await self._enviar(item)
            return True
        await self.redis.rpush(CHAVE_PENDENTES, json.dumps(item))
        await self._abrir()
        return False

    async def texto(self, corpo: str) -> bool:
        return await self._mandar({"k": "texto", "corpo": corpo})

    async def botoes(self, corpo: str, botoes: list[tuple[str, str]]) -> bool:
        return await self._mandar({"k": "botoes", "corpo": corpo, "botoes": [list(b) for b in botoes]})

    async def imagem(self, png: bytes, legenda: str | None = None) -> bool:
        return await self._mandar({"k": "imagem", "b64": base64.b64encode(png).decode(), "corpo": legenda})

    async def despejar_pendentes(self) -> int:
        """Com a janela aberta, manda o que ficou guardado, na ordem."""
        if not await aberta(self.redis, self._agora()):
            return 0
        itens = await self.redis.lrange(CHAVE_PENDENTES, 0, -1)
        await self.redis.delete(CHAVE_PENDENTES)
        for x in itens:
            await self._enviar(json.loads(_texto(x)))
        return len(itens)

    async def pulso_se_preciso(self) -> bool:
        """Janela aberta mas perto de fechar e sem pulso nesta janela: manda o pulso."""
        agora = self._agora()
        u = await ultima_entrada(self.redis)
        if u is None or not await aberta(self.redis, agora) or agora < u + DURACAO - PULSO_ANTES:
            return False
        p = _texto(await self.redis.get(CHAVE_PULSO))
        if p and datetime.fromisoformat(p) > u:
            return False
        await self.p.send_text(self.tel, TEXTO_PULSO)
        await self.redis.set(CHAVE_PULSO, agora.isoformat())
        await marcar_pulso_pendente(self.redis)
        return True


class Prefixado:
    """As mensagens de um agente: toda mensagem começa com o emoji e o nome dele ("📝 Blog: …")."""

    def __init__(self, m: Mensageiro, rotulo: str):
        self.m, self.rotulo = m, rotulo

    def _p(self, corpo: str) -> str:
        return _corta(f"{self.rotulo}: {corpo}")

    async def texto(self, corpo: str) -> bool:
        return await self.m.texto(self._p(corpo))

    async def botoes(self, corpo: str, botoes: list[tuple[str, str]]) -> bool:
        return await self.m.botoes(self._p(corpo), botoes)

    async def imagem(self, png: bytes, legenda: str | None = None) -> bool:
        return await self.m.imagem(png, self._p(legenda) if legenda else None)
```

Substituir TODO o `backend/app/blog/janela.py` por:
```python
"""A janela de 24 h saiu do robô do blog e foi para a central (11/12/2026). Mantido para os imports antigos."""
from app.central.janela import *  # noqa: F401,F403
from app.central.janela import CHAVE_PENDENTES, TEXTO_PULSO, Mensageiro, Prefixado, aberta, registrar_entrada, ultima_entrada  # noqa: F401
```

- [ ] **Step 7: Rodar e ver passar**

Run: `python -m pytest tests/test_central_janela.py -q`
Expected: `5 passed`.

- [ ] **Step 8: Commit do código**

```bash
git add backend/app/central/__init__.py backend/app/central/config.py backend/app/central/janela.py backend/app/blog/janela.py
git commit -m "feat(central): janela de 24 h sai do blog e vai para a central (pulso único, Prefixado, migração das chaves)"
```

(Os testes antigos do blog que olham `roteador.aguardando` para o pulso quebram aqui; eles são acertados na Tarefa 5, junto com a remoção do roteador do blog.)

---

### Task 2: Registro de agentes

**Files:**
- Create: `backend/tests/test_central_registro.py`
- Create: `backend/app/central/registro.py`

- [ ] **Step 1: Escrever os testes**

`backend/tests/test_central_registro.py`:
```python
"""Registro de agentes da central: busca por botão e por ferramenta, e validação do contrato."""
import pytest

from app.central import registro
from app.central.registro import Agente, Ferramenta


async def _ok(redis, **_): return "ok"
async def _botao(redis, **_): return "Confirma?", [("x:sim:1", "Sim")]
async def _nada(redis): return []


def agente(id_="x", ferramentas=None):
    return Agente(id=id_, nome=id_.title(), emoji="🧪", prefixo_botao=f"{id_}:", descricao="teste",
                  ferramentas=ferramentas if ferramentas is not None else [Ferramenta(f"{id_}_status", "status", "consulta", executar=_ok)],
                  esperando=_nada, fila=f"{id_}:eventos", evento_do_botao=lambda p: {"tipo": "botao", "id": p})


def test_por_botao_acha_pelo_prefixo():
    lista = [agente("blog"), agente("repost")]
    assert registro.por_botao("repost:sim:1", lista).id == "repost"
    assert registro.por_botao("outra:coisa", lista) is None
    assert registro.por_botao(None, lista) is None


def test_ferramenta_acha_o_agente_dono():
    a = agente("blog")
    dono, f = registro.ferramenta("blog_status", [a])
    assert dono is a and f.nome == "blog_status"
    assert registro.ferramenta("nao_existe", [a]) is None


def test_validar_recusa_nome_repetido_e_contrato_errado():
    with pytest.raises(ValueError, match="mesmo nome"):
        registro.validar([agente("a", [Ferramenta("dup", "d", "consulta", executar=_ok)]),
                          agente("b", [Ferramenta("dup", "d", "consulta", executar=_ok)])])
    with pytest.raises(ValueError, match="botao"):
        registro.validar([agente("a", [Ferramenta("a_pub", "d", "sem_volta", executar=_ok)])])
    with pytest.raises(ValueError, match="tipo"):
        registro.validar([agente("a", [Ferramenta("a_x", "d", "talvez", executar=_ok)])])
    registro.validar([agente("a", [Ferramenta("a_pub", "d", "sem_volta", botao=_botao)])])


def test_rotulo():
    assert agente("blog").rotulo == "🧪 Blog"


def test_agentes_so_os_ativos(monkeypatch):
    ligado, desligado = agente("a"), agente("b")
    desligado.ativo = lambda: False
    monkeypatch.setattr(registro, "_carregar", lambda: [ligado, desligado])
    assert registro.agentes() == [ligado]
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `python -m pytest tests/test_central_registro.py -q`
Expected: erro de coleta `cannot import name 'registro' from 'app.central'`.

- [ ] **Step 3: Commit dos testes**

```bash
git add backend/tests/test_central_registro.py
git commit -m "test(central): registro de agentes, busca por botão e por ferramenta, validação (antes do código)"
```

- [ ] **Step 4: Implementar**

`backend/app/central/registro.py`:
```python
"""Registro dos agentes ligados à central.

Ligar um agente novo: criar app/<agente>/central.py com um `AGENTE = Agente(...)` e pôr o módulo em MODULOS.
Tipos de ferramenta:
- consulta: lê o estado e devolve texto (resposta direta);
- reversivel: executa (pausar, retomar, pedir ajuste) e devolve o texto do que fez;
- sem_volta: a central NÃO executa; manda o corpo com o botão do próprio agente, e só o clique executa.
"""
from __future__ import annotations

import importlib
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

TIPOS = ("consulta", "reversivel", "sem_volta")
MODULOS = ["app.central.agente", "app.blog.central"]


@dataclass
class Ferramenta:
    nome: str                 # único entre todos os agentes: comece com o id do agente (blog_pausar)
    descricao: str            # o Gemini lê esta frase para escolher
    tipo: str                 # consulta | reversivel | sem_volta
    executar: Callable[..., Awaitable[str]] | None = None
    botao: Callable[..., Awaitable[tuple[str, list[tuple[str, str]]]]] | None = None
    parametros: dict = field(default_factory=lambda: {"type": "object", "properties": {}})


@dataclass
class Agente:
    id: str
    nome: str
    emoji: str
    prefixo_botao: str
    descricao: str
    ferramentas: list[Ferramenta]
    esperando: Callable[[Any], Awaitable[list[str]]]      # (redis) -> o que espera do dono agora
    fila: str                                             # fila Redis que o agente consome
    evento_do_botao: Callable[[str], dict | None]         # payload do botão -> evento da fila (None = não é dele)
    ativo: Callable[[], bool] = lambda: True

    @property
    def rotulo(self) -> str:
        return f"{self.emoji} {self.nome}"


def _carregar() -> list[Agente]:
    return [importlib.import_module(m).AGENTE for m in MODULOS]


def agentes() -> list[Agente]:
    return [a for a in _carregar() if a.ativo()]


def por_botao(payload: str | None, lista: list[Agente] | None = None) -> Agente | None:
    if not payload:
        return None
    return next((a for a in (agentes() if lista is None else lista) if payload.startswith(a.prefixo_botao)), None)


def ferramenta(nome: str, lista: list[Agente]) -> tuple[Agente, Ferramenta] | None:
    for a in lista:
        for f in a.ferramentas:
            if f.nome == nome:
                return a, f
    return None


def validar(lista: list[Agente]) -> None:
    nomes = [f.nome for a in lista for f in a.ferramentas]
    repetidos = sorted({n for n in nomes if nomes.count(n) > 1})
    if repetidos:
        raise ValueError(f"ferramentas com o mesmo nome: {repetidos}")
    for a in lista:
        for f in a.ferramentas:
            if f.tipo not in TIPOS:
                raise ValueError(f"{f.nome}: tipo {f.tipo!r} não existe")
            if f.tipo == "sem_volta" and not f.botao:
                raise ValueError(f"{f.nome}: sem_volta precisa de botao")
            if f.tipo != "sem_volta" and not f.executar:
                raise ValueError(f"{f.nome}: {f.tipo} precisa de executar")
```

- [ ] **Step 5: Rodar e ver passar**

Run: `python -m pytest tests/test_central_registro.py -q`
Expected: `5 passed`.

- [ ] **Step 6: Commit do código**

```bash
git add backend/app/central/registro.py
git commit -m "feat(central): registro de agentes (contrato Agente/Ferramenta, busca e validação)"
```

---

### Task 3: Custos com a central

**Files:**
- Modify: `backend/tests/test_blog_custos.py` (acrescentar testes no fim)
- Modify: `backend/app/blog/custos.py`

- [ ] **Step 1: Escrever os testes**

Acrescentar ao fim de `backend/tests/test_blog_custos.py`:
```python
# ── central (11/12/2026): o custo da central fica na mesma tabela, com item central_* ──

async def test_item_da_central_e_filtro_por_mes():
    from datetime import datetime, timezone
    from app.blog.custos import Medidor
    from app.blog.repo import RepoMemoria
    repo = RepoMemoria()
    m = Medidor(repo, agora=lambda: datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc))
    await m.tokens(None, "gemini-3.8-flash", 1_000_000, 0)
    await m.tokens(None, "gemini-3.8-flash", 1_000_000, 0, item="central_gemini")
    assert round((await m.resumo_mes("2026-12"))["usd"], 2) == 1.50
    assert round((await m.resumo_mes("2026-12", central=True))["usd"], 2) == 0.75
    assert round((await m.resumo_mes("2026-12", central=False))["usd"], 2) == 0.75


def test_preco_do_modelo_de_transcricao():
    from datetime import datetime, timezone
    from app.blog.custos import custo_tokens
    assert custo_tokens("gemini-2.5-flash-lite", 1_000_000, 0, datetime(2026, 12, 11, tzinfo=timezone.utc)) is not None


async def test_cotacao_cai_na_referencia_sem_cambio(monkeypatch):
    import app.blog.custos as custos
    monkeypatch.setenv("BLOG_COTACAO_REFERENCIA", "5.5")
    monkeypatch.setattr("app.fx.service.get_usd_brl", lambda: (_ for _ in ()).throw(RuntimeError("sem rede")))
    assert await custos.cotacao() == 5.5
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `python -m pytest tests/test_blog_custos.py -q`
Expected: os 3 novos FAIL (`unexpected keyword argument 'item'`, `None`, `has no attribute 'cotacao'`).

- [ ] **Step 3: Commit dos testes**

```bash
git add backend/tests/test_blog_custos.py
git commit -m "test(central): custo da central com item central_*, preço do flash-lite e cotação (antes do código)"
```

- [ ] **Step 4: Conferir o preço do modelo de transcrição**

Abrir `https://ai.google.dev/gemini-api/docs/pricing` e anotar, para `gemini-2.5-flash-lite`, o preço de **entrada de áudio** e de saída por 1 milhão de tokens. Os valores abaixo (0,30 e 0,40) são os da tabela de 2025; troque pelos de hoje se mudaram.

- [ ] **Step 5: Implementar**

Em `backend/app/blog/custos.py`:

a) Na tabela `PRECOS`, acrescentar a linha:
```python
    # Transcrição de áudio da central (settings.transcription_model). Preço de ENTRADA DE ÁUDIO, lido em 11/12/2026.
    "gemini-2.5-flash-lite": [(date(2026, 1, 1), 0.30, 0.40)],
```

b) Trocar o método `tokens` por:
```python
    async def tokens(self, guia_id: str | None, modelo: str, entrada: int, saida: int, item: str = "gemini") -> None:
        usd = custo_tokens(modelo, entrada, saida, self._agora())
        await self._gravar(guia_id, item, entrada=entrada, saida=saida, usd=usd or 0.0, modelo=modelo)
```

c) Trocar o método `resumo_mes` por:
```python
    async def resumo_mes(self, ano_mes: str, *, central: bool | None = None) -> dict:
        """central=None: tudo; True: só a central (item central_*); False: tudo menos a central."""
        linhas = [c for c in await self.repo.custos() if c["quando"][:7] == ano_mes]
        if central is not None:
            linhas = [c for c in linhas if str(c["item"]).startswith("central_") == central]
        return self._somar(linhas)
```

d) No fim do arquivo, acrescentar:
```python
async def cotacao() -> float:
    """Dólar do dia; sem câmbio, o valor de referência (BLOG_COTACAO_REFERENCIA, padrão 5,5)."""
    try:
        from app.fx.service import get_usd_brl
        return (await get_usd_brl()).rate
    except Exception:  # noqa: BLE001
        return float(os.environ.get("BLOG_COTACAO_REFERENCIA") or 5.5)
```

- [ ] **Step 6: Rodar e ver passar**

Run: `python -m pytest tests/test_blog_custos.py -q`
Expected: todos passam.

- [ ] **Step 7: Commit do código**

```bash
git add backend/app/blog/custos.py
git commit -m "feat(central): custo da central na tabela do blog (item central_*), preço do flash-lite e cotação compartilhada"
```

---

### Task 4: O blog e a própria central como agentes

**Files:**
- Create: `backend/tests/test_central_agentes.py`
- Create: `backend/app/blog/central.py`
- Create: `backend/app/central/agente.py`

- [ ] **Step 1: Escrever os testes**

`backend/tests/test_central_agentes.py`:
```python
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
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `python -m pytest tests/test_central_agentes.py -q`
Expected: erro de coleta `cannot import name 'central' from 'app.blog'`.

- [ ] **Step 3: Commit dos testes**

```bash
git add backend/tests/test_central_agentes.py
git commit -m "test(central): blog e central como agentes (ferramentas, esperando, pausa, botões, custos) (antes do código)"
```

- [ ] **Step 4: Implementar o blog como agente**

`backend/app/blog/central.py`:
```python
"""O robô do blog ligado à central (11/12/2026): fila, o que ele espera do Rafael, pausa e ferramentas.

O worker do blog marca o que espera (ajuste de um guia, data para agendar) e a central decide para onde vai o texto.
Pausado: o robô não coleta, não propõe e não avança guias; agendados continuam saindo e os cliques continuam valendo.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone

from app.blog.tipos import ESTADOS_FINAIS
from app.blog.whatsapp import botao_id, ler_botao, nome_do_post
from app.central.registro import Agente, Ferramenta

FILA = "blog:eventos"
CHAVE_ESPERANDO = "blog:esperando"
CHAVE_PAUSADO = "blog:pausado"
TTL_ESPERANDO = 7 * 86400
BRT = timezone(timedelta(hours=-3))
ESPERANDO_OK = ("proposto", "esboco", "revisao", "erro")
ESTADO = {"proposto": "proposta esperando seu ok", "transcrevendo": "transcrevendo os vídeos", "pesquisando": "pesquisando",
          "esbocando": "escrevendo o esboço", "esboco": "esboço esperando seu ok", "redigindo": "escrevendo o texto",
          "revisao": "prévia esperando seu ok", "agendado": "agendado", "erro": "parado com erro"}
GUIA = {"type": "string", "description": "id do guia, como aparece nas listas (ex.: cafe-coado-k3x9)"}


def _repo():
    from app.blog.repo import RepoSupabase
    from app.db.supabase import get_supabase
    return RepoSupabase(get_supabase())


def _texto(x):
    return x.decode() if isinstance(x, bytes) else x


async def marcar_esperando(redis, tipo: str, guia: str | None) -> None:
    """O blog espera do Rafael: `ajuste` (texto sobre o esboço/prévia) ou `data` (quando publicar)."""
    await redis.set(CHAVE_ESPERANDO, json.dumps({"tipo": tipo, "guia": guia}), ex=TTL_ESPERANDO)


async def esperando_marcado(redis) -> dict | None:
    v = _texto(await redis.get(CHAVE_ESPERANDO))
    return json.loads(v) if v else None


async def limpar_esperando(redis) -> None:
    await redis.delete(CHAVE_ESPERANDO)


async def pausado(redis) -> bool:
    return bool(await redis.get(CHAVE_PAUSADO))


async def _nome(guia_id: str) -> str:
    g = next((x for x in await _repo().guias() if x.id == guia_id), None)
    return f"{nome_do_post(g)} (id {g.id})" if g else f"o guia {guia_id}"


async def _esperando(redis) -> list[str]:
    out = []
    e = await esperando_marcado(redis)
    if e:
        nome = await _nome(e["guia"]) if e.get("guia") else "o post"
        out.append(f"a data para agendar {nome}" if e["tipo"] == "data" else f"ajuste ou aprovação de {nome}")
    if await pausado(redis):
        out.append("o blog está pausado")
    return out


def _linha(g) -> str:
    return f"• {nome_do_post(g)}: {ESTADO.get(g.estado, g.estado)} (id {g.id})"


async def _em_andamento(redis) -> str:
    abertos = [g for g in await _repo().guias() if g.estado not in ESTADOS_FINAIS]
    linhas = [_linha(g) for g in abertos] or ["Nenhum post andando agora."]
    if await pausado(redis):
        linhas.append("⏸️ O blog está pausado.")
    return "\n".join(linhas)


async def _esperando_ok(redis) -> str:
    gs = [g for g in await _repo().guias() if g.estado in ESPERANDO_OK]
    return "\n".join(_linha(g) for g in gs) or "Nada esperando o seu ok."


async def _pausar(redis) -> str:
    await redis.set(CHAVE_PAUSADO, "1")
    return "Pausei. Não coleto, não proponho e não avanço posts até você pedir para retomar. Os agendados continuam saindo."


async def _retomar(redis) -> str:
    await redis.delete(CHAVE_PAUSADO)
    return "Retomei."


async def _ajustar(redis, guia: str, texto: str) -> str:
    await redis.rpush(FILA, json.dumps({"tipo": "ajuste", "op": None, "guia": guia, "texto": texto}))
    return f"Pedi o ajuste em {await _nome(guia)}: “{texto}”. Aviso quando a nova versão ficar pronta."


async def _agendar(redis, guia: str, data: str) -> str:
    await redis.rpush(FILA, json.dumps({"tipo": "data", "op": None, "guia": guia, "texto": data}))
    return f"Mandei agendar {await _nome(guia)} para {data}."


async def _publicar(redis, guia: str) -> tuple[str, list[tuple[str, str]]]:
    return f"Confirma publicar {await _nome(guia)}?", [(botao_id("publicar", guia), "Publicar agora")]


async def _descartar(redis, guia: str) -> tuple[str, list[tuple[str, str]]]:
    return f"Confirma descartar {await _nome(guia)}?", [(botao_id("descartar", guia), "Descartar")]


async def _custo_do_mes(redis, mes: str | None = None) -> str:
    from app.blog import custos
    mes = mes or datetime.now(BRT).strftime("%Y-%m")
    repo = _repo()
    r = await custos.Medidor(repo).resumo_mes(mes, central=False)
    publicados = sum(1 for g in await repo.guias() if g.estado == "publicado" and (g.publicado_em or "")[:7] == mes)
    return custos.texto_resumo_mes(mes, r, publicados, await custos.cotacao())


def _evento(payload: str) -> dict | None:
    b = ler_botao(payload)
    return {"tipo": "botao", "op": b[0], "guia": b[1], "texto": None} if b else None


def _ativo() -> bool:
    return (os.environ.get("BLOG_ATIVO") or "").strip().lower() == "true"


AGENTE = Agente(
    id="blog", nome="Blog", emoji="📝", prefixo_botao="blog:",
    descricao="Escreve e publica os posts do blog do Café Canastra a partir dos vídeos das redes; nada sai sem o clique do Rafael.",
    fila=FILA, esperando=_esperando, evento_do_botao=_evento, ativo=_ativo,
    ferramentas=[
        Ferramenta("blog_em_andamento", "Lista os posts do blog que estão andando e em que etapa estão.", "consulta", executar=_em_andamento),
        Ferramenta("blog_esperando_ok", "Lista os posts do blog que esperam o ok do Rafael.", "consulta", executar=_esperando_ok),
        Ferramenta("blog_pausar", "Pausa o robô do blog (não coleta, não propõe, não avança).", "reversivel", executar=_pausar),
        Ferramenta("blog_retomar", "Retoma o robô do blog depois de uma pausa.", "reversivel", executar=_retomar),
        Ferramenta("blog_ajustar", "Pede um ajuste no esboço ou na prévia de um post (também serve para pedir outra versão).",
                   "reversivel", executar=_ajustar,
                   parametros={"type": "object", "properties": {"guia": GUIA, "texto": {"type": "string", "description": "o ajuste pedido, nas palavras do Rafael"}},
                               "required": ["guia", "texto"]}),
        Ferramenta("blog_agendar", "Agenda a publicação de um post aprovado.", "reversivel", executar=_agendar,
                   parametros={"type": "object", "properties": {"guia": GUIA, "data": {"type": "string", "description": "DD/MM HH:MM no horário de Brasília"}},
                               "required": ["guia", "data"]}),
        Ferramenta("blog_publicar", "Publicar um post agora (pede confirmação com botão).", "sem_volta", botao=_publicar,
                   parametros={"type": "object", "properties": {"guia": GUIA}, "required": ["guia"]}),
        Ferramenta("blog_descartar", "Descartar um post (pede confirmação com botão).", "sem_volta", botao=_descartar,
                   parametros={"type": "object", "properties": {"guia": GUIA}, "required": ["guia"]}),
        Ferramenta("blog_custo_do_mes", "Quanto o robô do blog gastou num mês.", "consulta", executar=_custo_do_mes,
                   parametros={"type": "object", "properties": {"mes": {"type": "string", "description": "AAAA-MM; vazio = mês atual"}}}),
    ],
)
```

(`RepoMemoria` e `RepoSupabase` têm `guias()` e `gravar_guia(g)`, mas não `guia(id)`: por isso `_nome` busca na lista.)

- [ ] **Step 5: Implementar a central como agente**

`backend/app/central/agente.py`:
```python
"""A própria central como agente: a fila dela, o custo e os botões de "você quis dizer" (prefixo central:)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.central import config
from app.central.registro import Agente, Ferramenta

FILA = "central:eventos"
PREFIXO = "central:"
BRT = timezone(timedelta(hours=-3))


def _repo():
    from app.blog.repo import RepoSupabase
    from app.db.supabase import get_supabase
    return RepoSupabase(get_supabase())


def _brl(v: float) -> str:
    return f"R$ {v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


async def _custo_do_mes(redis, mes: str | None = None) -> str:
    from app.blog import custos
    mes = mes or datetime.now(BRT).strftime("%Y-%m")
    m, c = custos.Medidor(_repo()), await custos.cotacao()
    so, tudo = await m.resumo_mes(mes, central=True), await m.resumo_mes(mes)
    return (f"Central em {mes}: {_brl(so['usd'] * c + so['brl_extra'])} (IA e áudio). "
            f"Somando todos os agentes: {_brl(tudo['usd'] * c + tudo['brl_extra'])}. Câmbio: {_brl(c)}.")


async def _nada(redis) -> list[str]:
    return []


AGENTE = Agente(
    id="central", nome="Central", emoji="🤖", prefixo_botao=PREFIXO,
    descricao="A própria central: o custo dela e o total de todos os agentes.",
    fila=FILA, esperando=_nada, ativo=config.ligada,
    evento_do_botao=lambda p: {"tipo": "texto", "texto": p[len(PREFIXO):]} if p.startswith(PREFIXO) and len(p) > len(PREFIXO) else None,
    ferramentas=[
        Ferramenta("central_custo_do_mes", "Quanto a central gastou num mês e o total somando todos os agentes.", "consulta",
                   executar=_custo_do_mes,
                   parametros={"type": "object", "properties": {"mes": {"type": "string", "description": "AAAA-MM; vazio = mês atual"}}}),
    ],
)
```

- [ ] **Step 6: Rodar e ver passar**

Run: `python -m pytest tests/test_central_agentes.py tests/test_central_registro.py -q`
Expected: todos passam.

- [ ] **Step 7: Commit do código**

```bash
git add backend/app/blog/central.py backend/app/central/agente.py
git commit -m "feat(central): blog e central como agentes (ferramentas, esperando, pausa, botões de confirmação, custos)"
```

---

### Task 5: Roteador da central no webhook

**Files:**
- Create: `backend/tests/test_central_roteador.py`
- Create: `backend/app/central/roteador.py`
- Modify: `backend/app/webhook/meta_router.py:18` e `:672-676`
- Delete: `backend/app/blog/roteador.py`
- Modify: `backend/tests/test_blog_whatsapp.py`, `backend/tests/test_blog_modulos.py`

- [ ] **Step 1: Escrever os testes novos**

`backend/tests/test_central_roteador.py`:
```python
"""Desvio do número do dono no webhook: botão de agente → fila dele; resto → central; nada vai para a ValerIA."""
import json
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.blog import central as blog
from app.blog.whatsapp import botao_id
from app.central import agente, janela, roteador
from app.webhook.parser import IncomingMessage
from tests.central_fakes import ADMIN, Redis


def msg(texto=None, tipo="text", payload=None, de=ADMIN, media=None):
    return IncomingMessage(from_number=de, remote_jid=de, message_id="wamid.x", timestamp="1", type=tipo, text=texto,
                           media_url=media, media_mime="audio/ogg; codecs=opus" if media else None,
                           metadata={"payload": payload, "title": "x"} if payload else None)


@pytest.fixture
def ligada(monkeypatch):
    monkeypatch.setenv("CENTRAL_ATIVO", "true")
    monkeypatch.setenv("BLOG_ATIVO", "true")
    monkeypatch.setenv("BLOG_ADMIN_PHONE", ADMIN)
    monkeypatch.delenv("CENTRAL_ADMIN_PHONE", raising=False)


async def fila(redis, nome):
    return [json.loads(x) for x in await redis.lrange(nome, 0, -1)]


async def test_botao_do_blog_vai_para_a_fila_do_blog(ligada):
    redis = Redis()
    assert await roteador.capturar(redis, msg("Publicar", "button", botao_id("publicar", "g1")))
    assert await fila(redis, blog.FILA) == [{"tipo": "botao", "op": "publicar", "guia": "g1", "texto": None}]
    assert await fila(redis, agente.FILA) == []


async def test_texto_e_audio_vao_para_a_central(ligada):
    redis = Redis()
    assert await roteador.capturar(redis, msg("como está o blog?"))
    assert await roteador.capturar(redis, msg(tipo="audio", media="MEDIA1"))
    assert await roteador.capturar(redis, msg(tipo="image", media="IMG1"))
    assert await fila(redis, agente.FILA) == [
        {"tipo": "texto", "texto": "como está o blog?"},
        {"tipo": "audio", "media": "MEDIA1", "mime": "audio/ogg; codecs=opus"},
        {"tipo": "outro", "msg_tipo": "image"},
    ]


async def test_botao_da_central_vira_texto(ligada):
    redis = Redis()
    assert await roteador.capturar(redis, msg("Pausar o blog", "button", "central:Pausar o blog"))
    assert await fila(redis, agente.FILA) == [{"tipo": "texto", "texto": "Pausar o blog"}]


async def test_resposta_curta_ao_pulso_so_renova(ligada):
    redis = Redis()
    await janela.marcar_pulso_pendente(redis)
    assert await roteador.capturar(redis, msg("👍"))
    assert await fila(redis, agente.FILA) == []
    assert await janela.pulso_pendente(redis) is False
    assert await janela.aberta(redis, datetime.now(timezone.utc) + timedelta(hours=23))
    # sem pulso pendente, o mesmo 👍 vai para a central
    assert await roteador.capturar(redis, msg("👍"))
    assert await fila(redis, agente.FILA) == [{"tipo": "texto", "texto": "👍"}]


async def test_pedido_de_verdade_com_pulso_pendente_vai_para_a_central(ligada):
    redis = Redis()
    await janela.marcar_pulso_pendente(redis)
    assert await roteador.capturar(redis, msg("ok, pausa o blog"))
    assert await fila(redis, agente.FILA) == [{"tipo": "texto", "texto": "ok, pausa o blog"}]


def test_resposta_curta():
    assert roteador.e_resposta_curta("👍") and roteador.e_resposta_curta("ok!") and roteador.e_resposta_curta("blz valeu")
    assert not roteador.e_resposta_curta("pausa o blog") and not roteador.e_resposta_curta("") and not roteador.e_resposta_curta("oi")


async def test_outro_numero_nunca_e_capturado(ligada):
    redis = Redis()
    assert not await roteador.capturar(redis, msg("oi", de="5534999990000"))
    assert not await roteador.capturar(redis, msg("x", "button", botao_id("publicar", "g1"), de="5534999990000"))


async def test_central_desligada_so_desvia_botao_de_agente(ligada, monkeypatch):
    monkeypatch.setenv("CENTRAL_ATIVO", "false")
    redis = Redis()
    assert await roteador.capturar(redis, msg("Publicar", "button", botao_id("publicar", "g1")))
    assert not await roteador.capturar(redis, msg("quero café"))  # segue para a ValerIA, como antes
    assert await janela.ultima_entrada(redis) is not None


async def test_erro_com_a_central_ligada_descarta_em_vez_de_virar_lead(ligada, monkeypatch):
    async def quebra(*a, **k): raise RuntimeError("redis fora")
    monkeypatch.setattr(roteador.janela, "registrar_entrada", quebra)
    assert await roteador.capturar(Redis(), msg("oi"))


PAYLOAD = {"entry": [{"changes": [{"value": {"messaging_product": "whatsapp", "metadata": {"phone_number_id": "PHONE_ID"},
    "messages": [{"from": ADMIN, "id": "wamid.c1", "type": "text", "text": {"body": "como está o blog?"}}]}}]}]}
CANAL = {"id": "ch", "is_active": True, "provider": "meta_cloud", "provider_config": {"phone_number_id": "PHONE_ID", "app_secret": ""}}


def test_webhook_texto_do_dono_nao_vira_lead(fake_redis, ligada):
    from app.webhook.meta_router import router
    app = FastAPI(); app.include_router(router); app.state.redis = fake_redis
    with (
        patch("app.webhook.meta_router.get_channel_by_provider_config", return_value=CANAL),
        patch("app.webhook.meta_router.get_dev_route", new_callable=AsyncMock, return_value=None),
        patch("app.webhook.meta_router.is_dev_number", new_callable=AsyncMock, return_value=False),
        patch("app.webhook.meta_router.push_to_buffer", new_callable=AsyncMock) as push,
        patch("app.webhook.meta_router._register_lead") as registra,
        patch("app.webhook.meta_router.log_inbound"),
    ):
        r = TestClient(app).post("/webhook/meta", content=json.dumps(PAYLOAD))
    assert r.status_code == 200
    push.assert_not_called()
    registra.assert_not_called()
```

- [ ] **Step 2: Acertar os testes antigos do blog**

Em `backend/tests/test_blog_whatsapp.py`:
- linha 10: trocar `from app.blog import janela, roteador` por `from app.blog import janela`;
- apagar as funções `msg`, a fixture `ligado` só se nenhum teste restante a usar (o `test_webhook_desvia_o_botao_do_blog_antes_do_lead` usa `ligado`: mantenha a fixture), `eventos`, `test_botao_do_blog_vai_para_a_fila`, `test_texto_depois_da_previa_vira_ajuste_uma_vez`, `test_resposta_ao_pulso_e_capturada`, `test_outro_numero_e_desligado_nao_capturam` e `test_qualquer_mensagem_do_rafael_renova_a_janela` (cobertos agora por `test_central_roteador.py`);
- em `test_pulso_so_quando_a_janela_esta_perto_de_fechar`, trocar
  `assert p.enviados[-1][0] == "texto" and await roteador.aguardando(fake_redis) == {"tipo": "pulso", "guia": None}`
  por
  `assert p.enviados[-1][0] == "texto" and await janela.pulso_pendente(fake_redis)`;
- substituir `test_resposta_ao_modelo_da_janela_vai_para_o_robo` por:
```python
async def test_resposta_ao_modelo_da_janela_so_renova(fake_redis, ligado, monkeypatch):
    from app.central import roteador
    monkeypatch.setenv("CENTRAL_ATIVO", "true")
    p = Provider()
    m = janela.Mensageiro(fake_redis, p, ADMIN, "modelo_util", agora=lambda: AGORA)
    await m.texto("prévia guardada")  # janela fechada: sai o modelo
    assert await janela.pulso_pendente(fake_redis)
    assert await roteador.capturar(fake_redis, IncomingMessage(from_number=ADMIN, remote_jid=ADMIN, message_id="w", timestamp="1", type="text", text="👍"))
```

Em `backend/tests/test_blog_modulos.py` linha 7: trocar `"roteador"` por `"central"` na lista de módulos.

- [ ] **Step 3: Rodar e ver falhar**

Run: `python -m pytest tests/test_central_roteador.py tests/test_blog_whatsapp.py tests/test_blog_modulos.py -q`
Expected: FAIL (`cannot import name 'roteador' from 'app.central'`).

- [ ] **Step 4: Commit dos testes**

```bash
git add backend/tests/test_central_roteador.py backend/tests/test_blog_whatsapp.py backend/tests/test_blog_modulos.py
git commit -m "test(central): desvio do número do dono (botão de agente, central, pulso, desligada, erro) (antes do código)"
```

- [ ] **Step 5: Implementar o roteador**

`backend/app/central/roteador.py`:
```python
"""Desvio, no webhook da Meta, do que vem do número do dono (central do Rafael, 11/12/2026).

Do número do dono (config.admin()):
- botão com o prefixo de um agente ativo → fila daquele agente (sem IA);
- com a central ligada (CENTRAL_ATIVO=true):
  - resposta curta a um pulso pendente → só renova a janela;
  - texto, áudio e o resto → fila da central (app/central/worker.py);
  - nunca vai para a ValerIA; se o desvio der erro, a mensagem é descartada com log (decisão: nada do dono vira lead);
- com a central desligada, o texto segue para a ValerIA, como antes.
Toda mensagem do dono renova a janela de 24 h.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone

from app.central import config, janela, registro
from app.central.agente import FILA

logger = logging.getLogger(__name__)
ACKS = {"ok", "okay", "sim", "blz", "beleza", "certo", "s", "tá", "ta", "show", "valeu", "feito", "pronto", "opa", "joia", "jóia", "top"}


def e_resposta_curta(texto: str | None) -> bool:
    t = (texto or "").strip().lower()
    if not t:
        return False
    if not any(c.isalnum() for c in t):
        return True  # só emoji ou pontuação
    palavras = re.sub(r"[^\w\s]", " ", t).split()
    return 0 < len(palavras) <= 3 and all(p in ACKS for p in palavras)


async def _enfileirar(redis, fila: str, ev: dict) -> None:
    await redis.rpush(fila, json.dumps(ev))


def _payload(msg) -> str | None:
    return (msg.metadata or {}).get("payload") if msg.type == "button" else None


async def capturar(redis, msg) -> bool:
    """True = a mensagem é da central ou de um agente e já foi para a fila; o webhook não a entrega à ValerIA."""
    numero = config.admin()
    if not numero or config.so_digitos(msg.from_number) != numero:
        return False
    try:
        await janela.registrar_entrada(redis, datetime.now(timezone.utc))
        payload = _payload(msg)
        a = registro.por_botao(payload)
        if a:
            ev = a.evento_do_botao(payload)
            if ev:
                await _enfileirar(redis, a.fila, ev)
                return True
        if not config.ligada():
            return False
        pendente = await janela.pulso_pendente(redis)
        if pendente:
            await janela.limpar_pulso_pendente(redis)
            if msg.type == "text" and e_resposta_curta(msg.text):
                return True
        if msg.type == "text" and msg.text and msg.text.strip():
            await _enfileirar(redis, FILA, {"tipo": "texto", "texto": msg.text.strip()})
        elif msg.type == "audio" and msg.media_url:
            await _enfileirar(redis, FILA, {"tipo": "audio", "media": msg.media_url, "mime": msg.media_mime})
        elif msg.type != "reaction":
            await _enfileirar(redis, FILA, {"tipo": "outro", "msg_tipo": msg.type})
        return True
    except Exception:  # noqa: BLE001 — o desvio nunca derruba o webhook
        logger.exception("[CENTRAL] desvio falhou; mensagem do dono descartada (não vira lead)")
        return config.ligada()
```

- [ ] **Step 6: Trocar o desvio no webhook e apagar o roteador do blog**

Em `backend/app/webhook/meta_router.py`:
- linha 18: trocar `from app.blog.roteador import capturar as capturar_blog` por `from app.central.roteador import capturar as capturar_central`;
- linhas 672-676: trocar o bloco por
```python
        # Central do Rafael (app/central/roteador.py): do número dele, o botão de um agente vai para a fila do agente e,
        # com CENTRAL_ATIVO=true, todo o resto vai para a central. Nada disso vira lead nem turno da ValerIA.
        if await capturar_central(redis, msg):
            logger.info("[CENTRAL] mensagem %s desviada para a central", msg.message_id)
            continue
```

Apagar o roteador do blog:
```bash
git rm backend/app/blog/roteador.py
```

- [ ] **Step 7: Rodar e ver passar**

Run: `python -m pytest tests/test_central_roteador.py tests/test_blog_whatsapp.py tests/test_blog_modulos.py -q`
Expected: todos passam. (`tests/test_blog_worker.py` ainda importa `roteador` e quebra; é acertado na Tarefa 8.)

- [ ] **Step 8: Commit do código**

```bash
git add backend/app/central/roteador.py backend/app/webhook/meta_router.py
git commit -m "feat(central): desvio do número do dono no webhook (botão de agente, central, pulso); sai o roteador do blog"
```

---

### Task 6: O cérebro da central

**Files:**
- Create: `backend/tests/test_central_cerebro.py`
- Create: `backend/app/central/cerebro.py`

- [ ] **Step 1: Escrever os testes**

`backend/tests/test_central_cerebro.py`:
```python
"""O cérebro: escolhe a ferramenta, responde com o texto dela, botão para o sem volta, perguntas e falhas."""
from app.central import cerebro
from app.central.registro import Agente, Ferramenta
from tests.central_fakes import Gemini, Redis, chamada, texto

EXECUTADAS = []


async def _status(redis, **_): return "2 posts andando"
async def _pausar(redis, **_): EXECUTADAS.append("pausar"); return "Pausei."
async def _publicar(redis, guia): return f"Confirma publicar {guia}?", [(f"x:publicar:{guia}", "Publicar agora")]
async def _quebra(redis, **_): raise RuntimeError("banco fora")
async def _esperando(redis): return ["ajuste do guia g1"]


A = Agente(id="x", nome="Blog", emoji="📝", prefixo_botao="x:", descricao="escreve posts", esperando=_esperando,
           fila="x:eventos", evento_do_botao=lambda p: None, ferramentas=[
               Ferramenta("x_status", "status", "consulta", executar=_status),
               Ferramenta("x_pausar", "pausa", "reversivel", executar=_pausar),
               Ferramenta("x_publicar", "publica", "sem_volta", botao=_publicar,
                          parametros={"type": "object", "properties": {"guia": {"type": "string"}}, "required": ["guia"]}),
               Ferramenta("x_quebra", "quebra", "consulta", executar=_quebra),
           ])


async def responder(*respostas, texto_="como está o blog?"):
    g = Gemini(*respostas)
    r = await cerebro.responder(Redis(), texto_, lista=[A], historico=[], gerar=g, tentativas=3)
    return r, g


async def test_consulta_responde_com_o_texto_da_ferramenta():
    r, g = await responder(chamada("x_status"))
    assert (r.rotulo, r.texto, r.botoes) == ("📝 Blog", "2 posts andando", [])
    assert "ajuste do guia g1" in g.chamadas[0]["system_instruction"]  # o contexto leva o que o agente espera
    nomes = [d.name for d in g.chamadas[0]["tools"][0].function_declarations]
    assert "x_status" in nomes and "central_perguntar" in nomes


async def test_reversivel_executa():
    EXECUTADAS.clear()
    r, _ = await responder(chamada("x_pausar"))
    assert r.texto == "Pausei." and EXECUTADAS == ["pausar"]


async def test_sem_volta_so_manda_botao():
    r, _ = await responder(chamada("x_publicar", guia="g1"))
    assert r.botoes == [("x:publicar:g1", "Publicar agora")] and "Confirma" in r.texto


async def test_pergunta_vira_botoes_da_central():
    r, _ = await responder(chamada("central_perguntar", pergunta="Pausar qual?", opcoes=["Pausar o blog", "Pausar o repost de stories"]))
    assert r.rotulo == "🤖 Central" and r.texto == "Pausar qual?"
    assert r.botoes == [("central:Pausar o blog", "Pausar o blog"), ("central:Pausar o repost de stories", "Pausar o repost de s")]


async def test_sem_ferramenta_responde_o_texto_do_modelo():
    r, _ = await responder(texto("Ainda não tenho um agente para isso."))
    assert (r.rotulo, r.texto) == ("🤖 Central", "Ainda não tenho um agente para isso.")


async def test_gemini_fora_tenta_tres_vezes_e_avisa():
    r, g = await responder(RuntimeError("503"), RuntimeError("503"), RuntimeError("503"))
    assert len(g.chamadas) == 3 and r.texto == cerebro.TEXTO_FORA


async def test_gemini_volta_na_segunda_tentativa():
    r, g = await responder(RuntimeError("503"), chamada("x_status"))
    assert len(g.chamadas) == 2 and r.texto == "2 posts andando"


async def test_ferramenta_com_erro_diz_qual_agente():
    r, _ = await responder(chamada("x_quebra"))
    assert r.texto == "o Blog não respondeu agora." and r.rotulo == "🤖 Central"


async def test_ferramenta_inventada():
    r, _ = await responder(chamada("nao_existe"))
    assert r.texto == cerebro.TEXTO_NAO_ENTENDI


async def test_mede_o_custo():
    class M:
        def __init__(self): self.chamadas = []
        async def tokens(self, *a, **k): self.chamadas.append((a, k))
    m = M()
    await cerebro.responder(Redis(), "oi", lista=[A], historico=[], gerar=Gemini(texto("oi")), medidor=m)
    assert m.chamadas and m.chamadas[0][1]["item"] == "central_gemini"
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `python -m pytest tests/test_central_cerebro.py -q`
Expected: erro de coleta `cannot import name 'cerebro'`.

- [ ] **Step 3: Commit dos testes**

```bash
git add backend/tests/test_central_cerebro.py
git commit -m "test(central): cérebro (consulta, reversível, sem volta, pergunta, falhas, custo) (antes do código)"
```

- [ ] **Step 4: Implementar**

`backend/app/central/cerebro.py`:
```python
"""O cérebro da central: entende o pedido do Rafael e chama a ferramenta certa de um agente.

A resposta é o texto que a ferramenta devolveu (a IA não inventa número). Ação sem volta vira botão do agente.
Pedido ambíguo: a ferramenta central_perguntar vira botões `central:<opção>`, e o clique volta como texto.
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field

from app.agent.gemini_client import build_tools, history_to_contents, user_content
from app.central import registro

logger = logging.getLogger(__name__)

MODELO = os.environ.get("CENTRAL_MODEL") or "gemini-3.8-flash"
ROTULO = "🤖 Central"
TEXTO_FORA = "não consegui entender agora, tenta de novo daqui a pouco."
TEXTO_NAO_ENTENDI = "não entendi. Pode dizer de outro jeito?"
TITULO_MAX = 20  # limite da Meta para o título de botão

SISTEMA = """Você é a central do Rafael, dono do Café Canastra, no WhatsApp. Você conversa com os agentes da operação.

Regras:
- Você só fala dos agentes listados abaixo. Para qualquer outra coisa, diga numa frase que ainda não há um agente para isso.
- Todo número, estado, pendência ou custo vem de uma ferramenta. Nunca invente nem estime.
- Se o pedido couber em mais de um agente ou em mais de uma ação, chame central_perguntar com as opções (até 3, curtas).
- Publicar, repostar e descartar sempre pela ferramenta do agente: ela pede a confirmação do Rafael com um botão.
- Se um agente espera um texto do Rafael (veja abaixo) e a mensagem dele responde a isso, use a ferramenta desse agente.
- Escreva em português do Brasil, curto e direto, sem markdown além de *negrito*."""

PERGUNTAR = {
    "name": "central_perguntar",
    "description": "Pergunta ao Rafael qual opção ele quis dizer, com até 3 botões.",
    "parameters": {"type": "object", "properties": {
        "pergunta": {"type": "string"},
        "opcoes": {"type": "array", "items": {"type": "string"}, "maxItems": 3},
    }, "required": ["pergunta", "opcoes"]},
}


@dataclass
class Resposta:
    texto: str
    rotulo: str = ROTULO
    botoes: list[tuple[str, str]] = field(default_factory=list)


def declaracoes(lista: list[registro.Agente]) -> list[dict]:
    return [{"name": f.nome, "description": f"[{a.nome}] {f.descricao}", "parameters": f.parametros}
            for a in lista for f in a.ferramentas] + [PERGUNTAR]


async def contexto(redis, lista: list[registro.Agente]) -> str:
    linhas = []
    for a in lista:
        try:
            esp = await a.esperando(redis)
        except Exception:  # noqa: BLE001
            logger.exception("[CENTRAL] esperando de %s falhou", a.id)
            esp = []
        linhas.append(f"- {a.rotulo}: {a.descricao}" + (f" Agora espera do Rafael: {'; '.join(esp)}." if esp else ""))
    return "Agentes ligados:\n" + "\n".join(linhas)


async def responder(redis, texto: str, *, lista: list[registro.Agente], historico: list[dict], gerar,
                    medidor=None, modelo: str = MODELO, tentativas: int = 3) -> Resposta:
    sistema = SISTEMA + "\n\n" + await contexto(redis, lista)
    contents = history_to_contents(historico) + [user_content(texto)]
    tools = build_tools(declaracoes(lista))
    r = None
    for i in range(tentativas):
        try:
            r = await gerar(modelo, contents=contents, system_instruction=sistema, tools=tools, temperature=0.2, max_output_tokens=1024)
            break
        except Exception:  # noqa: BLE001
            logger.exception("[CENTRAL] Gemini falhou (tentativa %d de %d)", i + 1, tentativas)
    if r is None:
        return Resposta(TEXTO_FORA)
    if medidor and r.usage_metadata:
        try:
            await medidor.tokens(None, modelo, r.usage_metadata.prompt_token_count, r.usage_metadata.billed_output_tokens, item="central_gemini")
        except Exception:  # noqa: BLE001 — custo nunca derruba a resposta
            logger.exception("[CENTRAL] não consegui registrar o custo")
    if not r.function_calls:
        return Resposta((r.text or "").strip() or TEXTO_NAO_ENTENDI)
    fc = r.function_calls[0]
    if fc.name == PERGUNTAR["name"]:
        opcoes = [str(o).strip() for o in (fc.args.get("opcoes") or []) if str(o).strip()][:3]
        return Resposta(fc.args.get("pergunta") or "Você quis dizer:", botoes=[(f"central:{o}"[:256], o[:TITULO_MAX]) for o in opcoes])
    achado = registro.ferramenta(fc.name, lista)
    if not achado:
        logger.warning("[CENTRAL] o Gemini pediu uma ferramenta que não existe: %s", fc.name)
        return Resposta(TEXTO_NAO_ENTENDI)
    a, f = achado
    try:
        if f.tipo == "sem_volta":
            corpo, botoes = await f.botao(redis, **fc.args)
            return Resposta(corpo, a.rotulo, botoes)
        return Resposta(await f.executar(redis, **fc.args), a.rotulo)
    except Exception:  # noqa: BLE001
        logger.exception("[CENTRAL] ferramenta %s falhou", f.nome)
        return Resposta(f"o {a.nome} não respondeu agora.")
```

- [ ] **Step 5: Rodar e ver passar**

Run: `python -m pytest tests/test_central_cerebro.py -q`
Expected: `10 passed`.

- [ ] **Step 6: Commit do código**

```bash
git add backend/app/central/cerebro.py
git commit -m "feat(central): cérebro com ferramentas por agente (sem volta vira botão, pergunta com botões, falhas)"
```

---

### Task 7: O serviço da central

**Files:**
- Create: `backend/tests/test_central_worker.py`
- Create: `backend/app/central/worker.py`

- [ ] **Step 1: Escrever os testes**

`backend/tests/test_central_worker.py`:
```python
"""O serviço da central: consome a fila, transcreve áudio, guarda o histórico, manda a resposta, pulso e pendentes."""
import json
from datetime import datetime, timedelta, timezone

from app.central import janela
from app.central.agente import FILA
from app.central.registro import Agente, Ferramenta
from app.central.worker import Central, TEXTO_AUDIO, TEXTO_SO_TEXTO
from tests.central_fakes import ADMIN, Gemini, Provider, Redis, chamada, texto

AGORA = datetime(2026, 12, 11, 15, 0, tzinfo=timezone.utc)


async def _status(redis, **_): return "2 posts andando"
async def _nada(redis): return []

A = Agente(id="x", nome="Blog", emoji="📝", prefixo_botao="x:", descricao="posts", esperando=_nada, fila="x:eventos",
           evento_do_botao=lambda p: None, ferramentas=[Ferramenta("x_status", "status", "consulta", executar=_status)])


def montar(*respostas, transcrever=None):
    redis, p = Redis(), Provider()
    m = janela.Mensageiro(redis, p, ADMIN, "modelo_util", agora=lambda: AGORA)
    async def transcreve(dados, tipo): return "como está o blog?"
    c = Central(redis=redis, mensageiro=m, provider=p, gerar=Gemini(*respostas), transcrever=transcrever or transcreve, lista=lambda: [A])
    return c, redis, p


async def evento(redis, ev):
    await redis.rpush(FILA, json.dumps(ev))


async def test_texto_vira_resposta_com_rotulo_e_historico():
    c, redis, p = montar(chamada("x_status"))
    await janela.registrar_entrada(redis, AGORA)
    await evento(redis, {"tipo": "texto", "texto": "como está o blog?"})
    assert await c.volta() == 1
    assert p.enviados[-1][2] == "📝 Blog: 2 posts andando"
    assert await c.historico() == [{"role": "user", "content": "como está o blog?"}, {"role": "assistant", "content": "📝 Blog: 2 posts andando"}]


async def test_audio_e_transcrito_antes():
    vistos = []
    async def transcreve(dados, tipo): vistos.append((dados, tipo)); return "como está o blog?"
    c, redis, p = montar(chamada("x_status"), transcrever=transcreve)
    await janela.registrar_entrada(redis, AGORA)
    await evento(redis, {"tipo": "audio", "media": "M1", "mime": "audio/ogg; codecs=opus"})
    await c.volta()
    assert vistos == [(b"OGG", "audio/ogg; codecs=opus")] and p.enviados[-1][2] == "📝 Blog: 2 posts andando"


async def test_audio_que_falha_pede_texto():
    async def quebra(dados, tipo): raise RuntimeError("vazio")
    c, redis, p = montar(transcrever=quebra)
    await janela.registrar_entrada(redis, AGORA)
    await evento(redis, {"tipo": "audio", "media": "M1", "mime": None})
    await c.volta()
    assert p.enviados[-1][2] == TEXTO_AUDIO


async def test_imagem_e_outros_tipos():
    c, redis, p = montar()
    await janela.registrar_entrada(redis, AGORA)
    await evento(redis, {"tipo": "outro", "msg_tipo": "image"})
    await c.volta()
    assert p.enviados[-1][2] == TEXTO_SO_TEXTO


async def test_botoes_da_resposta():
    c, redis, p = montar(chamada("central_perguntar", pergunta="Qual?", opcoes=["Pausar o blog"]))
    await janela.registrar_entrada(redis, AGORA)
    await evento(redis, {"tipo": "texto", "texto": "pausa"})
    await c.volta()
    assert p.enviados[-1][0] == "botoes" and p.enviados[-1][3] == [("central:Pausar o blog", "Pausar o blog")]


async def test_historico_guarda_so_as_ultimas_40():
    c, redis, _ = montar()
    for i in range(45):
        await c.guardar("user", str(i))
    h = await c.historico()
    assert len(h) == 40 and h[0]["content"] == "5"


async def test_volta_manda_pulso_e_despeja_pendentes():
    c, redis, p = montar()
    await redis.rpush(janela.CHAVE_PENDENTES, json.dumps({"k": "texto", "corpo": "📝 Blog: guardada"}))
    await janela.registrar_entrada(redis, AGORA - timedelta(hours=21))
    await c.volta()
    assert [e[2] for e in p.enviados] == ["📝 Blog: guardada", janela.TEXTO_PULSO]
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `python -m pytest tests/test_central_worker.py -q`
Expected: erro de coleta `No module named 'app.central.worker'`.

- [ ] **Step 3: Commit dos testes**

```bash
git add backend/tests/test_central_worker.py
git commit -m "test(central): serviço da central (texto, áudio, outros tipos, botões, histórico, pulso, pendentes) (antes do código)"
```

- [ ] **Step 4: Implementar**

`backend/app/central/worker.py`:
```python
"""Serviço `central` da VPS (python -m app.central.worker).

A cada volta (1 s): consome `central:eventos` (texto, áudio e o resto que o webhook desviou do número do dono),
responde pelo cérebro e, com a janela aberta, despeja as mensagens guardadas de todos os agentes e manda o pulso.
Liga com CENTRAL_ATIVO=true. No primeiro boot, traz a janela e as pendentes que eram do blog.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
from typing import Callable

from app.central import cerebro, config, janela, registro
from app.central.agente import FILA

logger = logging.getLogger(__name__)
VOLTA_S = 1
CHAVE_HISTORICO = "central:historico"
HISTORICO_MAX = 40
TEXTO_AUDIO = "🤖 Central: não consegui ouvir o áudio, manda por texto?"
TEXTO_SO_TEXTO = "🤖 Central: por enquanto eu entendo texto e áudio."
TEXTO_FORA = f"🤖 Central: {cerebro.TEXTO_FORA}"


def _texto(x):
    return x.decode() if isinstance(x, bytes) else x


class Central:
    def __init__(self, *, redis, mensageiro: janela.Mensageiro, provider, gerar, transcrever, medidor=None,
                 lista: Callable[[], list[registro.Agente]] = registro.agentes):
        self.redis, self.m, self.p, self.gerar, self.transcrever = redis, mensageiro, provider, gerar, transcrever
        self.medidor, self.lista = medidor, lista

    async def historico(self) -> list[dict]:
        return [json.loads(_texto(x)) for x in await self.redis.lrange(CHAVE_HISTORICO, 0, -1)]

    async def guardar(self, role: str, content: str) -> None:
        itens = await self.redis.lrange(CHAVE_HISTORICO, 0, -1) + [json.dumps({"role": role, "content": content})]
        await self.redis.delete(CHAVE_HISTORICO)
        await self.redis.rpush(CHAVE_HISTORICO, *itens[-HISTORICO_MAX:])

    async def _texto_do_evento(self, ev: dict) -> str | None:
        if ev.get("tipo") == "texto":
            return ev.get("texto")
        if ev.get("tipo") == "audio":
            try:
                dados, tipo = await self.p.download_media(ev["media"])
                return await self.transcrever(dados, tipo or ev.get("mime"))
            except Exception:  # noqa: BLE001
                logger.exception("[CENTRAL] áudio %s não deu para ouvir", ev.get("media"))
                await self.m.texto(TEXTO_AUDIO)
                return None
        await self.m.texto(TEXTO_SO_TEXTO)
        return None

    async def tratar(self, ev: dict) -> None:
        texto = await self._texto_do_evento(ev)
        if not texto:
            return
        r = await cerebro.responder(self.redis, texto, lista=self.lista(), historico=await self.historico(),
                                    gerar=self.gerar, medidor=self.medidor)
        corpo = janela.Prefixado(self.m, r.rotulo)._p(r.texto)
        if r.botoes:
            await self.m.botoes(corpo, r.botoes)
        else:
            await self.m.texto(corpo)
        await self.guardar("user", texto)
        await self.guardar("assistant", corpo)

    async def volta(self) -> int:
        n = 0
        while True:
            bruto = await self.redis.lpop(FILA)
            if not bruto:
                break
            n += 1
            try:
                await self.tratar(json.loads(_texto(bruto)))
            except Exception:  # noqa: BLE001
                logger.exception("[CENTRAL] evento falhou: %s", bruto)
                await self.m.texto(TEXTO_FORA)
        await self.m.despejar_pendentes()
        await self.m.pulso_se_preciso()
        return n


def montar(redis) -> Central:
    """Monta a central a partir do ambiente do serviço `central`."""
    from app.agent.gemini_client import generate, transcribe_audio
    from app.blog.custos import Medidor
    from app.blog.repo import RepoSupabase
    from app.channels.service import get_active_channel, get_channel
    from app.config import settings
    from app.db.supabase import get_supabase
    from app.whatsapp.registry import get_provider

    e = os.environ.get
    canal_id = e("CENTRAL_CHANNEL_ID") or e("BLOG_CHANNEL_ID")
    canal = get_channel(canal_id) if canal_id else get_active_channel()
    if not canal:
        raise RuntimeError("nenhum canal ativo do WhatsApp para a central")
    admin = config.admin()
    if not admin:
        raise RuntimeError("defina CENTRAL_ADMIN_PHONE (ou BLOG_ADMIN_PHONE)")
    provider = get_provider(canal)
    medidor = Medidor(RepoSupabase(get_supabase()))
    parametros = e("CENTRAL_TEMPLATE_PARAMETROS") or e("BLOG_TEMPLATE_PARAMETROS") or ""
    m = janela.Mensageiro(redis, provider, admin, e("CENTRAL_TEMPLATE_JANELA") or e("BLOG_TEMPLATE_JANELA"), medidor=medidor,
                          parametros=[x.strip() for x in parametros.split(",") if x.strip()])

    async def transcrever(dados: bytes, tipo: str | None) -> str:
        mime = (tipo or "").split(";")[0].strip().lower() or "audio/ogg"
        texto, um = await transcribe_audio(settings.transcription_model, dados, mime)
        if um:
            await medidor.tokens(None, settings.transcription_model, um.prompt_token_count, um.billed_output_tokens, item="central_audio")
        if not texto:
            raise RuntimeError("transcrição vazia")
        return texto

    registro.validar(registro.agentes())
    return Central(redis=redis, mensageiro=m, provider=provider, gerar=generate, transcrever=transcrever, medidor=medidor)


async def principal() -> None:
    import redis.asyncio as aioredis
    from app.config import settings
    redis = aioredis.from_url(settings.redis_url, decode_responses=True)
    movidas = await janela.migrar_chaves_do_blog(redis)
    if movidas:
        logger.info("[CENTRAL] trouxe %d chaves/mensagens da janela do blog", movidas)
    central = montar(redis)
    logger.info("[CENTRAL] central no ar com %s", ", ".join(a.id for a in registro.agentes()))
    while True:
        try:
            await central.volta()
        except Exception:  # noqa: BLE001 — o relógio nunca morre
            logger.exception("[CENTRAL] volta falhou")
        await asyncio.sleep(VOLTA_S)


if __name__ == "__main__":
    from app.logging_setup import setup_logging
    from app.observability import init_sentry

    setup_logging()
    init_sentry()
    if not config.ligada():
        logger.warning("[CENTRAL] CENTRAL_ATIVO não é true: a central fica parada")
        asyncio.run(asyncio.Event().wait())  # parada, sem reiniciar em loop no Swarm
    asyncio.run(principal())
```

- [ ] **Step 5: Rodar e ver passar**

Run: `python -m pytest tests/test_central_worker.py -q`
Expected: `7 passed`.

- [ ] **Step 6: Commit do código**

```bash
git add backend/app/central/worker.py
git commit -m "feat(central): serviço da central (fila, áudio, histórico, resposta, pulso e pendentes)"
```

---

### Task 8: O worker do blog passa a falar pela central

**Files:**
- Modify: `backend/tests/test_blog_worker.py`, `backend/tests/test_blog_post_por_video.py` (se usar `roteador`)
- Modify: `backend/app/blog/worker.py`

- [ ] **Step 1: Acertar e acrescentar testes**

Em `backend/tests/test_blog_worker.py`:
- linha 5: trocar `from app.blog import janela, roteador` por `from app.blog import central as blog_central, janela`;
- trocar todo `roteador.FILA` por `blog_central.FILA`;
- trocar todo `await roteador.aguardando(redis) == {...}` por `await blog_central.esperando_marcado(redis) == {...}` (mesmo dicionário);
- substituir `test_texto_de_ajuste_e_ok_do_pulso` por:
```python
async def test_texto_de_ajuste_limpa_o_esperando():
    robo, repo, fluxo, redis, p = montar()
    await janela.registrar_entrada(redis, AGORA)
    gid = await ate_revisao(repo, fluxo)
    await blog_central.marcar_esperando(redis, "ajuste", gid)
    await robo.tratar({"tipo": "ajuste", "guia": gid, "texto": "troque o título"})
    assert (await fluxo.guia(gid)).estado == "redigindo"
    assert await blog_central.esperando_marcado(redis) is None
```
- acrescentar no fim:
```python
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
```

(`FluxoBlog.aceitar` deixa o guia em `transcrevendo`, conferido em 11/12/2026.)

Em `backend/tests/test_blog_post_por_video.py`, se houver `roteador`, aplicar as mesmas trocas (`grep -n roteador tests/test_blog_post_por_video.py`).

- [ ] **Step 2: Rodar e ver falhar**

Run: `python -m pytest tests/test_blog_worker.py -q`
Expected: FAIL (o worker ainda importa `app.blog.roteador`, que não existe mais).

- [ ] **Step 3: Commit dos testes**

```bash
git add backend/tests/test_blog_worker.py backend/tests/test_blog_post_por_video.py
git commit -m "test(central): worker do blog fala pela central (esperando, pausa, sem pulso) (antes do código)"
```

- [ ] **Step 4: Implementar no worker do blog**

Em `backend/app/blog/worker.py`:

a) Docstring, item 2: trocar por `2. (a janela de 24 h, o pulso e as mensagens guardadas agora são da central: app/central/worker.py);` e acrescentar no fim: `Pausado (app/blog/central.py): não coleta, não propõe e não avança; cliques e agendados continuam.`

b) Imports: trocar `from app.blog import janela, roteador` por
```python
from app.blog import central as blog_central
from app.central import config as central_config, janela
```
e trocar `from app.blog.custos import Medidor, texto_custo_guia, texto_resumo_mes` por
```python
from app.blog.custos import Medidor, cotacao, texto_custo_guia, texto_resumo_mes
```

c) Apagar a constante `ACKS`.

d) Em `_mostrar`, trocar as duas chamadas `await roteador.aguardar(self.redis, "ajuste", g.id)` por `await blog_central.marcar_esperando(self.redis, "ajuste", g.id)`.

e) Trocar o método `_cotacao` inteiro por:
```python
    async def _cotacao(self) -> float:
        return await cotacao()
```

f) Em `resumo_de_custos`, trocar `await self.medidor.resumo_mes(anterior)` por `await self.medidor.resumo_mes(anterior, central=False)`.

g) Em `tratar`, trocar o trecho desde `if tipo == "pulso":` até o fim do bloco `if tipo == "data":` por:
```python
        if tipo == "pulso":
            return
        if tipo == "ajuste":
            await blog_central.limpar_esperando(self.redis)
            r = await f.ajustar(gid, texto or "")
            await self.m.texto(("↪️ " if r.ok else "⚠️ ") + r.texto)
            return
        if tipo == "data":
            quando = ler_data(texto or "", self._agora())
            if not quando:
                await blog_central.marcar_esperando(self.redis, "data", gid)
                await self.m.texto("Não entendi a data. Escreva assim: 10/12 09:00 (horário de Brasília).")
                return
            r = await f.agendar(gid, quando)
            if r.ok:
                await blog_central.limpar_esperando(self.redis)
            await self.m.texto(("📅 " if r.ok else "⚠️ ") + r.texto)
            if not r.ok:
                await blog_central.marcar_esperando(self.redis, "ajuste", gid)
            return
```
e, mais abaixo no mesmo método, trocar as duas chamadas restantes `await roteador.aguardar(self.redis, ...)` por `await blog_central.marcar_esperando(self.redis, ...)` (mesmos argumentos).

h) Em `consumir_eventos`, trocar `roteador.FILA` por `blog_central.FILA`.

i) Trocar o método `volta` inteiro por:
```python
    async def volta(self) -> None:
        await self.consumir_eventos()
        await self.resumo_de_custos()
        if not await blog_central.pausado(self.redis):
            await self.selecao_diaria()
            andando = next((g for g in await self.repo.guias() if g.estado in AUTOMATICOS), None)
            if andando:
                g = await self.fluxo.avancar(andando.id)
                if g.estado not in AUTOMATICOS:
                    if self.transcritor:
                        self.transcritor.soltar()
                    await self._mostrar(g)
        for gid in await self.fluxo.verificar_agendados():
            g = await self.fluxo.guia(gid)
            await self.m.texto(f"📣 Publicado como agendado: {g.artigo_url if g else gid}")
```

j) Em `montar`: trocar `admin = roteador.admin()` e o `raise` seguinte por
```python
    admin = central_config.admin()
    if not admin:
        raise RuntimeError("defina CENTRAL_ADMIN_PHONE (ou BLOG_ADMIN_PHONE)")
```
e trocar a criação do mensageiro por
```python
    template = e("CENTRAL_TEMPLATE_JANELA") or e("BLOG_TEMPLATE_JANELA")
    parametros = e("CENTRAL_TEMPLATE_PARAMETROS") or e("BLOG_TEMPLATE_PARAMETROS") or ""
    m = janela.Prefixado(janela.Mensageiro(redis, provider, admin, template, medidor=agente.medidor,
                                           parametros=[x.strip() for x in parametros.split(",") if x.strip()]),
                         blog_central.AGENTE.rotulo)
```
e, na lista `faltando`, trocar `e("BLOG_TEMPLATE_JANELA")` por `template`.

k) Conferir que não sobrou nada do roteador antigo:
Run: `grep -n "roteador\|despejar_pendentes\|pulso_se_preciso" app/blog/worker.py`
Expected: nenhuma linha.

- [ ] **Step 5: Rodar os testes do blog e da central**

Run: `python -m pytest tests/test_blog_worker.py tests/test_blog_post_por_video.py tests/test_blog_whatsapp.py tests/test_central_*.py -q`
Expected: todos passam. Se algum teste antigo do blog esperar a mensagem sem o prefixo "📝 Blog:", lembre que no teste o `Robo` recebe o `Mensageiro` direto (sem `Prefixado`); só o `montar` de produção põe o prefixo.

- [ ] **Step 6: Commit do código**

```bash
git add backend/app/blog/worker.py
git commit -m "feat(central): worker do blog fala pela central (Prefixado, esperando, pausa); pulso e pendentes saem dele"
```

---

### Task 9: Serviço na VPS, documentação e desenho atualizado

**Files:**
- Modify: `backend/docker-compose.yml`, `.github/workflows/deploy.yml`
- Create: `docs/central-whatsapp.md`
- Modify: `docs/blog-automacao.md`, `docs/superpowers/specs/2026-12-11-central-whatsapp-design.md`

- [ ] **Step 1: Serviço no compose**

Em `backend/docker-compose.yml`, logo depois do serviço `worker:` (antes do comentário do robô do blog), acrescentar:
```yaml
  # Central do Rafael no WhatsApp (app/central/worker.py): conversa com os agentes. Fica parada enquanto
  # CENTRAL_ATIVO não for "true" no .env. Mesma imagem da API (sem Chromium nem Whisper).
  central:
    image: canastra-api:latest
    command: python -m app.central.worker
    env_file: .env
    depends_on:
      - redis
    restart: unless-stopped
    networks:
      - canastrainteligencia
    deploy:
      resources:
        limits:
          memory: 384M
          cpus: "0.5"
```

- [ ] **Step 2: Deploy**

Em `.github/workflows/deploy.yml`, depois da linha `sg docker -c "docker service update --force canastra_worker"`, acrescentar:
```yaml
            sg docker -c "docker service update --force canastra_central"
```

- [ ] **Step 3: Documentação da central**

Criar `docs/central-whatsapp.md`:
```markdown
# Central do Rafael no WhatsApp

Desenho: `docs/superpowers/specs/2026-12-11-central-whatsapp-design.md`. Plano: `docs/superpowers/plans/2026-12-11-central-whatsapp.md`.

## Como funciona
- Do número do Rafael, o botão de um agente (`blog:`) vai direto para a fila dele; o resto (texto, áudio) vai para a
  central (`central:eventos`), que responde pelo Gemini com as ferramentas de cada agente. Nada vira lead.
- Consulta responde direto; pausar/retomar executa; publicar/descartar sempre pede o clique num botão.
- A janela de 24 h é da central: um pulso por janela, valendo por todos os agentes; a resposta curta só renova.
- Custo: `blog_custos`, itens `central_gemini` e `central_audio`. "Quanto a central gastou este mês?" responde.

## Ligar um agente novo
1. Criar `backend/app/<agente>/central.py` com `AGENTE = Agente(...)` (ver `app/blog/central.py`).
2. Pôr o módulo em `MODULOS` de `app/central/registro.py`.
3. O agente manda mensagem por `janela.Prefixado(janela.Mensageiro(...), AGENTE.rotulo)`.

## Variáveis do `.env` do backend
| Variável | O que é |
|---|---|
| `CENTRAL_ATIVO=true` | liga a central (texto e áudio do Rafael vão para ela) |
| `CENTRAL_ADMIN_PHONE` | número do Rafael; vazio = `BLOG_ADMIN_PHONE` |
| `CENTRAL_TEMPLATE_JANELA`, `CENTRAL_TEMPLATE_PARAMETROS` | modelo de utilidade para reabrir a janela; vazios = os `BLOG_*` |
| opcionais | `CENTRAL_MODEL` (gemini-3.8-flash), `CENTRAL_CHANNEL_ID` |

## Ordem para ligar (cada passo de produção com o ok do Rafael)
1. Push para `master` com `CENTRAL_ATIVO` ausente: sobe o serviço `canastra_central` parado. Os botões do blog
   continuam indo para o blog; o texto do Rafael vai para a ValerIA, como antes. Enquanto isso, ninguém manda pulso
   nem despeja as mensagens guardadas: fazer o passo 2 em seguida.
2. `CENTRAL_ATIVO=true` no `.env` e `docker service update --force canastra_api canastra_central canastra_blog`.
3. Roteiro de aceitação abaixo, pelo celular do Rafael.

## Roteiro de aceitação (pelo celular do Rafael)
1. "Como está o blog?" por texto e depois por áudio.
2. "Pausa o blog" e depois "retoma".
3. "Publica o post X": vem botão de confirmação, e só o clique publica.
4. Responder 👍 a um pulso: nenhuma resposta, janela renovada.
5. Clicar num botão antigo do blog: funciona como antes.
6. De outro número: a ValerIA de vendas responde normal.
```

- [ ] **Step 4: Atualizar a doc do blog**

Em `docs/blog-automacao.md`, na seção `### WhatsApp`, acrescentar no início:
```markdown
**Desde 11/12/2026 o blog fala pela central** (`docs/central-whatsapp.md`): o desvio do número do Rafael, a janela de
24 h, o pulso e as mensagens guardadas são dela. O texto livre do Rafael passa pela central, que usa as ferramentas do
blog (`app/blog/central.py`); os botões `blog:` continuam indo direto para o robô.
```

- [ ] **Step 5: Registrar no desenho os ajustes do plano**

Em `docs/superpowers/specs/2026-12-11-central-whatsapp-design.md`, acrescentar antes da seção "Fora deste desenho":
```markdown
## Ajustes feitos no plano (11/12/2026)
- Custo por agente pelo prefixo do `item` em `blog_custos` (`central_gemini`, `central_audio`), sem coluna nova.
- Histórico da central: últimas 40 mensagens, sem prazo de validade.
- Sem `agentes_ligados`: a lista vai no contexto de toda chamada. `refazer_esboco` virou `blog_ajustar`.
- A central é um agente do registro (`app/central/agente.py`), com `central_custo_do_mes` e os botões `central:`.
- Com `CENTRAL_ATIVO` desligada, os botões dos agentes continuam funcionando e o texto vai para a ValerIA.
- Sem "aviso não urgente" na v1 (nenhum aviso do blog pode esperar); entra quando um agente precisar.
```

- [ ] **Step 6: Commit**

```bash
git add backend/docker-compose.yml .github/workflows/deploy.yml docs/central-whatsapp.md docs/blog-automacao.md docs/superpowers/specs/2026-12-11-central-whatsapp-design.md
git commit -m "feat(central): serviço central na VPS, documentação e ajustes do plano no desenho"
```

---

### Task 10: Suíte inteira e checagem final

- [ ] **Step 1: Rodar a suíte inteira do backend**

Run: `python -m pytest -q -x`
Expected: tudo passa. Se quebrar teste fora do blog e da central, ver se é por causa desta mudança (import de `app.blog.roteador`, `janela`) antes de mexer.

- [ ] **Step 2: Conferir que nada mais importa o roteador antigo**

Run: `grep -rn "app.blog.roteador\|from app.blog import.*roteador" backend/ docs/ --include=*.py --include=*.md`
Expected: só menções históricas em docs antigos (nenhum import em `.py`).

- [ ] **Step 3: Subir a central localmente sem rede (só montar)**

Run: `python -c "from app.central import registro; registro.validar(registro._carregar()); print([a.id for a in registro._carregar()])"`
Expected: `['central', 'blog']`.

- [ ] **Step 4: Não fazer push nem deploy**

Push para `master` publica na VPS. Parar aqui e mostrar ao Rafael o roteiro de aceitação de `docs/central-whatsapp.md` para aprovação. Push, `.env` e `service update` só com o ok dele, passo a passo.
