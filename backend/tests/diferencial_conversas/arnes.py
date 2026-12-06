"""Arnês do teste diferencial das conversas (decisão P7 do Rafael, 04/12/2026). SEM REDE.

Toca as 7 conversas do roteiro do testador (`conversas.json`) contra uma árvore do backend e
grava o que o lead receberia. Roda igual em `origin/master` e na árvore nova: a referência de
produção sai de `origin/master`, e o teste `tests/test_diferencial_conversas_2026_12_05.py`
exige que a árvore atual envie EXATAMENTE o mesmo.

O caminho é o de produção, de ponta a ponta:

    payload de webhook da Meta  →  POST /webhook/meta (endpoint real)
    →  buffer (Redis falso, `fakeredis`)  →  `process_buffered_messages`
    →  ValerIA de botões  →  provedor falso do repositório (`whatsapp/mock_provider.py`)

O que é de mentira, e só isso:
- o banco: um PostgREST em memória (`_Banco`), semeado com um canal, um perfil de botões, os
  funis de produção (mesmos UUIDs fixos no código) e os vendedores;
- o Redis: `fakeredis`;
- o WhatsApp: `get_provider` devolve o `MockProvider` do repositório, que grava cada envio em
  `REHEARSAL_LOG_PATH`. O `REHEARSAL_MODE` fica DESLIGADO: ligado, o código pularia o aviso
  pós-repasse e outras partes do caminho de produção;
- o Gemini: `generate` levanta erro (nenhuma chamada de IA sai);
- o relógio do buffer: o temporizador não corre; o arnês descarrega o buffer no fim de cada
  passo. Quantas mensagens entram no mesmo passo é o roteiro que diz.

Uso:

    python tests/diferencial_conversas/arnes.py <pasta do backend> <arquivo de saída .json>

A pasta do backend pode ser outra árvore (worktree de `origin/master`). Este arquivo não importa
nada da árvore onde mora.
"""
from __future__ import annotations

import asyncio
import copy
import json
import os
import re
import subprocess
import sys
import tempfile
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

AQUI = Path(__file__).resolve().parent
PNID = "PNID-ARNES"
CANAL = "00000000-0000-4000-a000-00000000ca01"
PERFIL = "00000000-0000-4000-a000-00000000bf01"
JOAO = "1c3c78ed-ef47-4dca-9a63-2052f28e8fd6"

# Chaves que mudam o comportamento da ValerIA e do repasse: o arnês roda com o PADRÃO de produção
# (todas ausentes), mais as duas que produção tem ligadas (`docker service inspect`, 04/12/2026).
AMBIENTE = {
    "SUPABASE_URL": "http://supabase.invalid", "SUPABASE_SERVICE_KEY": "invalid",
    "SUPABASE_SERVICE_ROLE_KEY": "invalid", "SUPABASE_JWT_SECRET": "test-jwt-secret-32-chars-minimum!",
    "REDIS_URL": "redis://redis.invalid:6379", "GEMINI_API_KEY": "test-key",
    "HTTP_PROXY": "http://proxy.invalid:9", "HTTPS_PROXY": "http://proxy.invalid:9",
    "ALL_PROXY": "http://proxy.invalid:9", "NO_PROXY": "",
    "REHEARSAL_MODE": "false", "HUMAN_REACTION_JITTER": "off", "LLM_PARKING": "off",
    "PREFLIGHT_TEMPLATE": "off", "AI_PHONE_NUMBER_ID": "", "META_WABA_ID": "",
    "VALERIA_BOTOES_ENABLED": "on", "VALERIA_REPASSE_AUTO_ENABLED": "on",
}
PREFIXOS_LIMPOS = ("VALERIA_", "CONVERSIONS_", "RECUPERACAO_", "ALERT_", "BUFFER_", "IS_DEV_ENV",
                   "DEV_", "LP_", "FOLLOWUP_", "FOLLOW_UP_")

# Funis de produção (UUIDs fixos em `leads/card_comercial.py` e nos scripts) e as etapas que o
# código procura por `key`.
FUNIS = {
    "9706a14a-3d9a-413b-bceb-26838fc2cc45": "João - Atacado",
    "24fb6ce8-6b7b-4612-970d-8debb8c041b7": "João - Private Label",
    "79e35e6b-01d1-482a-bdf0-64c733ff1ca4": "João - Reposição Atacado",
    "9c027143-72f6-42d6-861f-a494ba5bbb4f": "João - Reposição Private Label",
    "bda5a3c1-d12b-4df8-bf94-f0e1b9bb0bdb": "Valeria - Atacado",
    "4b70553e-a111-4679-8fa1-e79c12b3c17b": "Valeria - Private Label",
    "a9487d77-ae93-42fe-89b8-9747d5e9cdf4": "Valeria - Consumo",
    "b2f9c31d-8a47-4e26-95c0-3d7a1f6e8b09": "Arthur - Exportação",
    "00000000-0000-4000-a000-0000000b1ac1": "Blacklist",
}
ETAPAS = ("entrada", "novo", "respondeu", "em_conversa", "qualificado", "proposta_enviada",
          "em_atencao", "fechado_ganho", "fechado_perdido", "descadastrado")

PADROES = {
    "leads": {"ai_enabled": True, "human_control": False, "opt_out": False, "status": "active",
              "metadata": {}, "stage": "secretaria", "segmento": None, "assigned_to": None,
              "channel": "evolution", "ja_era_cliente": None, "name": None},
    "conversations": {"status": "active", "flow_state": None, "followup_enabled": True,
                      "unread_count": 0, "agent_profile_id": None},
    "deals": {"closed_at": None, "value": 0, "assigned_to": None},
    "messages": {"metadata": None},
}
# Embutidos do PostgREST que o código pede no `select` ("tabela(colunas)"): coluna que aponta.
ESTRANGEIRAS = {
    ("channels", "agent_profiles"): "agent_profile_id",
    ("conversations", "channels"): "channel_id",
    ("conversations", "leads"): "lead_id",
    ("conversations", "agent_profiles"): "agent_profile_id",
    ("deals", "pipeline_stages"): "stage_id",
    ("deals", "pipelines"): "pipeline_id",
    ("deals", "leads"): "lead_id",
    ("pipeline_stages", "pipelines"): "pipeline_id",
    ("messages", "conversations"): "conversation_id",
}


# ═══════════════════════════════════════════════════════════════════════════════════
# Banco em memória (o suficiente do cliente supabase-py)
# ═══════════════════════════════════════════════════════════════════════════════════
class _Banco:
    def __init__(self):
        self.tabelas: dict[str, list[dict]] = {}
        self._n = 0
        self._relogio = datetime.now(timezone.utc) - timedelta(minutes=5)

    def novo_id(self) -> str:
        self._n += 1
        return str(uuid.UUID(int=(0xA5 << 120) | self._n, version=4))

    def agora(self) -> str:
        # Relógio próprio: cada gravação fica 1 ms depois da anterior, sem passar do agora real.
        self._relogio = max(self._relogio + timedelta(milliseconds=1),
                            datetime.now(timezone.utc) - timedelta(minutes=5))
        return self._relogio.isoformat()

    def table(self, nome: str) -> "_Consulta":
        return _Consulta(self, nome)

    def rpc(self, nome: str, _params=None) -> "_Rpc":
        return _Rpc()

    @property
    def storage(self):
        balde = MagicMock()
        balde.get_public_url.side_effect = lambda caminho: f"https://armazenamento.invalid/{caminho}"
        balde.upload.return_value = MagicMock()
        balde.list.return_value = []
        return SimpleNamespace(from_=lambda _nome: balde)


class _Rpc:
    def execute(self):
        return SimpleNamespace(data=[], count=0)

    def __getattr__(self, _nome):
        return lambda *a, **k: self


def _valor(linha: dict, coluna: str):
    """Lê `coluna`, aceitando caminho JSON do PostgREST (`a->b->>c`)."""
    partes = re.split(r"->>?", coluna)
    atual = linha.get(partes[0])
    for p in partes[1:]:
        atual = atual.get(p) if isinstance(atual, dict) else None
    return atual


def _txt(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    return "" if v is None else str(v)


def _compara(op: str, atual, esperado) -> bool:
    if op == "eq":
        return atual == esperado or (atual is not None and _txt(atual) == _txt(esperado))
    if op == "neq":
        return not _compara("eq", atual, esperado)
    if op == "is":
        alvo = _txt(esperado).lower()
        if alvo in ("null", ""):
            return atual is None
        return _txt(atual).lower() == alvo
    if op == "in":
        return any(_compara("eq", atual, e) for e in esperado)
    if op in ("gt", "gte", "lt", "lte"):
        if atual is None or esperado is None:
            return False
        a, b = _txt(atual), _txt(esperado)
        try:
            a, b = float(a), float(b)
        except ValueError:
            pass
        return {"gt": a > b, "gte": a >= b, "lt": a < b, "lte": a <= b}[op]
    if op in ("like", "ilike"):
        padrao = "^" + ".*".join(re.escape(p) for p in _txt(esperado).replace("*", "%").split("%")) + "$"
        return re.match(padrao, _txt(atual), re.S | (re.I if op == "ilike" else 0)) is not None
    if op in ("cs", "contains"):
        if isinstance(atual, dict) and isinstance(esperado, dict):
            return all(atual.get(k) == v for k, v in esperado.items())
        if isinstance(atual, list):
            return all(e in atual for e in (esperado if isinstance(esperado, list) else [esperado]))
        return False
    return True   # operador desconhecido: não filtra


def _ou(linha: dict, expressao: str) -> bool:
    """`or_("a.eq.1,b.is.null")`: o bastante para as formas simples do repositório."""
    for termo in re.split(r",(?![^()]*\))", expressao):
        nega = False
        partes = termo.strip().split(".")
        if len(partes) < 3:
            return True
        coluna, op, resto = partes[0], partes[1], ".".join(partes[2:])
        if op == "not":
            nega, op, resto = True, partes[2], ".".join(partes[3:])
        esperado = resto.strip("()").split(",") if op == "in" else resto
        if _compara(op, _valor(linha, coluna), esperado) != nega:
            return True
    return False


class _Consulta:
    def __init__(self, banco: _Banco, tabela: str):
        self.b, self.t = banco, tabela
        self.filtros: list = []
        self.acao, self.carga, self.conflito = "select", None, None
        self.colunas, self.contar = "*", None
        self.um, self.talvez_um = False, False
        self.ordem: list[tuple[str, bool]] = []
        self.limite = None
        self.faixa = None
        self._nega = False

    # ── escrita ──
    def insert(self, carga, **_k):
        self.acao, self.carga = "insert", carga
        return self

    def update(self, carga, **_k):
        self.acao, self.carga = "update", carga
        return self

    def upsert(self, carga, on_conflict=None, ignore_duplicates=False, **_k):
        self.acao, self.carga = "upsert", carga
        self.conflito = (on_conflict, ignore_duplicates)
        return self

    def delete(self, **_k):
        self.acao = "delete"
        return self

    # ── leitura ──
    def select(self, colunas="*", count=None, **_k):
        self.colunas, self.contar = colunas, count
        return self

    def _f(self, op, coluna, esperado):
        self.filtros.append((op, coluna, esperado, self._nega))
        self._nega = False
        return self

    def eq(self, c, v): return self._f("eq", c, v)
    def neq(self, c, v): return self._f("neq", c, v)
    def gt(self, c, v): return self._f("gt", c, v)
    def gte(self, c, v): return self._f("gte", c, v)
    def lt(self, c, v): return self._f("lt", c, v)
    def lte(self, c, v): return self._f("lte", c, v)
    def in_(self, c, v): return self._f("in", c, list(v))
    def is_(self, c, v): return self._f("is", c, v)
    def like(self, c, v): return self._f("like", c, v)
    def ilike(self, c, v): return self._f("ilike", c, v)
    def contains(self, c, v): return self._f("cs", c, v)

    def filter(self, c, op, v):
        return self._f(op, c, v)

    def match(self, criterios: dict):
        for c, v in criterios.items():
            self._f("eq", c, v)
        return self

    def or_(self, expressao, **_k):
        self.filtros.append(("or", expressao, None, False))
        return self

    @property
    def not_(self):
        self._nega = True
        return self

    def order(self, coluna, desc=False, **_k):
        self.ordem.append((coluna, bool(desc)))
        return self

    def limit(self, n, **_k):
        self.limite = n
        return self

    def range(self, inicio, fim, **_k):
        self.faixa = (inicio, fim)
        return self

    def single(self):
        self.um = True
        return self

    def maybe_single(self):
        self.talvez_um = True
        return self

    def __getattr__(self, _nome):          # qualquer outro encadeável: não faz nada
        return lambda *a, **k: self

    # ──
    def _casa(self, linha: dict) -> bool:
        for op, coluna, esperado, nega in self.filtros:
            ok = _ou(linha, coluna) if op == "or" else _compara(op, _valor(linha, coluna), esperado)
            if ok == nega:
                return False
        return True

    def _embutir(self, linha: dict) -> dict:
        saida = copy.deepcopy(linha)
        for nome in re.findall(r"([a-z_]+)\s*(?:!\w+)?\(", self.colunas or ""):
            if nome in saida:
                continue
            coluna = ESTRANGEIRAS.get((self.t, nome))
            alvo = None
            if coluna and linha.get(coluna):
                alvo = next((copy.deepcopy(l) for l in self.b.tabelas.get(nome, [])
                             if l.get("id") == linha[coluna]), None)
            saida[nome] = alvo
        return saida

    def _nova(self, carga: dict) -> dict:
        nova = {**copy.deepcopy(PADROES.get(self.t, {})), **copy.deepcopy(carga)}
        nova.setdefault("id", self.b.novo_id())
        agora = self.b.agora()
        nova.setdefault("created_at", agora)
        nova.setdefault("updated_at", agora)
        return nova

    def execute(self):
        linhas = self.b.tabelas.setdefault(self.t, [])
        if self.acao == "insert":
            novas = [self._nova(c) for c in (self.carga if isinstance(self.carga, list) else [self.carga])]
            linhas.extend(novas)
            dados = [copy.deepcopy(n) for n in novas]
        elif self.acao == "upsert":
            chaves = [c.strip() for c in (self.conflito[0] or "id").split(",")]
            dados = []
            for carga in (self.carga if isinstance(self.carga, list) else [self.carga]):
                atual = next((l for l in linhas if all(c in carga and l.get(c) == carga[c] for c in chaves)), None)
                if atual is None:
                    nova = self._nova(carga)
                    linhas.append(nova)
                    dados.append(copy.deepcopy(nova))
                elif not self.conflito[1]:
                    atual.update(copy.deepcopy(carga))
                    dados.append(copy.deepcopy(atual))
        elif self.acao == "update":
            dados = []
            for l in linhas:
                if self._casa(l):
                    l.update(copy.deepcopy(self.carga))
                    dados.append(copy.deepcopy(l))
        elif self.acao == "delete":
            dados = [copy.deepcopy(l) for l in linhas if self._casa(l)]
            linhas[:] = [l for l in linhas if not self._casa(l)]
        else:
            achadas = [l for l in linhas if self._casa(l)]
            for coluna, desc in reversed(self.ordem):
                achadas.sort(key=lambda l: (_valor(l, coluna) is not None, _txt(_valor(l, coluna))), reverse=desc)
            total = len(achadas)
            if self.faixa:
                achadas = achadas[self.faixa[0]:self.faixa[1] + 1]
            if self.limite is not None:
                achadas = achadas[:self.limite]
            dados = [self._embutir(l) for l in achadas]
            if self.um or self.talvez_um:
                if not dados:
                    if self.talvez_um:
                        return None
                    raise RuntimeError(f"PGRST116: nenhuma linha em {self.t}")
                return SimpleNamespace(data=dados[0], count=total)
            return SimpleNamespace(data=dados, count=total if self.contar else None)
        if self.um or self.talvez_um:
            return SimpleNamespace(data=dados[0] if dados else None, count=len(dados))
        return SimpleNamespace(data=dados, count=len(dados))


def _semear(banco: _Banco) -> None:
    t = banco.tabelas
    perfil = {"id": PERFIL, "name": "ValerIA botões", "kind": "button_flow", "flow_id": "valeria_botoes_v1",
              "stages": {}, "is_active": True}
    t["agent_profiles"] = [perfil]
    t["channels"] = [{"id": CANAL, "name": "ValerIA", "provider": "meta_cloud", "mode": "ai", "is_active": True,
                      "phone": "5534900000000", "agent_profile_id": PERFIL,
                      "provider_config": {"phone_number_id": PNID, "access_token": "x", "waba_id": "WABA-ARNES"}}]
    t["pipelines"] = [{"id": i, "name": n, "is_active": True, "created_at": "2026-01-01T00:00:00+00:00"}
                      for i, n in FUNIS.items()]
    t["pipeline_stages"] = [
        {"id": str(uuid.uuid5(uuid.NAMESPACE_OID, f"{funil}:{chave}")), "pipeline_id": funil, "key": chave,
         "label": chave.replace("_", " ").title(), "order_index": ordem, "is_protected": chave.startswith("fechado")}
        for funil in FUNIS for ordem, chave in enumerate(ETAPAS)]
    t["vendedores"] = [
        {"id": JOAO, "nome": "João Brás", "name": "João Brás", "email": "joao@cafecanastra.com",
         "telefone": "5534990000001", "phone": "5534990000001", "ativo": True, "is_active": True},
        {"id": "00000000-0000-4000-a000-0000000a2702", "nome": "Arthur", "name": "Arthur",
         "email": "arthur@cafecanastra.com", "telefone": "5534990000002", "phone": "5534990000002",
         "ativo": True, "is_active": True},
    ]
    for vazia in ("leads", "conversations", "messages", "deals", "lead_events", "lead_notes",
                  "valeria_flow_content", "follow_up_jobs", "system_alerts", "products"):
        t.setdefault(vazia, [])


# ═══════════════════════════════════════════════════════════════════════════════════
# Payloads de webhook da Meta
# ═══════════════════════════════════════════════════════════════════════════════════
def _payload(telefone: str, mensagem: dict, wamid: str) -> dict:
    return {"object": "whatsapp_business_account", "entry": [{"id": "WABA-ARNES", "changes": [{
        "field": "messages", "value": {
            "messaging_product": "whatsapp",
            "metadata": {"display_phone_number": "5534900000000", "phone_number_id": PNID},
            "contacts": [{"profile": {"name": "Lead de Teste"}, "wa_id": telefone}],
            "messages": [{"from": telefone, "id": wamid, "timestamp": str(int(datetime.now().timestamp())),
                          **mensagem}]}}]}]}


def _mensagem_de_texto(texto: str) -> dict:
    return {"type": "text", "text": {"body": texto}}


def _mensagem_de_clique(rotulo: str, enviados: list[dict]) -> dict | None:
    """O toque num botão ou numa linha de lista da ÚLTIMA tela que ofereceu esse rótulo, como a
    Meta entrega (`button_reply` / `list_reply`). None se nenhuma tela ofereceu o rótulo."""
    for envio in reversed(enviados):
        for par in envio.get("buttons") or []:
            if par[1] == rotulo:
                return {"type": "interactive", "interactive": {
                    "type": "button_reply", "button_reply": {"id": par[0], "title": par[1]}}}
        for linha in envio.get("rows") or []:
            if linha[1] == rotulo:
                return {"type": "interactive", "interactive": {
                    "type": "list_reply", "list_reply": {"id": linha[0], "title": linha[1],
                                                        "description": linha[2] if len(linha) > 2 else ""}}}
    return None


# ═══════════════════════════════════════════════════════════════════════════════════
# A execução
# ═══════════════════════════════════════════════════════════════════════════════════
ENVIOS = ("send_text", "send_image", "send_image_base64", "send_audio", "send_template", "send_contact",
          "send_interactive_buttons", "send_interactive_list", "send_interactive_carousel")


def _ler_envios(caminho: Path, a_partir_de: int) -> tuple[list[dict], int]:
    if not caminho.exists():
        return [], a_partir_de
    linhas = caminho.read_text(encoding="utf-8").splitlines()
    novos = []
    for linha in linhas[a_partir_de:]:
        e = json.loads(linha)
        if e.get("method") in ENVIOS:
            e.pop("timestamp", None)
            novos.append(e)
    return novos, len(linhas)


def _trocar_em_todos_os_modulos(original, novo) -> None:
    """Os módulos importam por nome (`from x import f`): troca toda referência a `original`."""
    for nome, modulo in list(sys.modules.items()):
        if not nome.startswith("app") or modulo is None:
            continue
        for atributo, valor in list(vars(modulo).items()):
            if valor is original:
                setattr(modulo, atributo, novo)


async def _assentar() -> None:
    """Deixa terminar o que o turno disparou em segundo plano (`create_task`, `to_thread`)."""
    eu = asyncio.current_task()
    for _ in range(200):
        pendentes = [t for t in asyncio.all_tasks() if t is not eu and not t.done()]
        if not pendentes:
            return
        await asyncio.wait(pendentes, timeout=0.05)


async def rodar(backend: Path) -> dict:
    registro = Path(tempfile.mkdtemp(prefix="arnes-conversas-")) / "envios.jsonl"
    for k in list(os.environ):
        if k.startswith(PREFIXOS_LIMPOS):
            del os.environ[k]
    os.environ.update(AMBIENTE)
    os.environ["REHEARSAL_LOG_PATH"] = str(registro)
    sys.path.insert(0, str(backend))

    import fakeredis
    import fakeredis.aioredis
    import redis as redis_sincrono
    import redis.asyncio as redis_assincrono
    servidor = fakeredis.FakeServer()
    r = fakeredis.aioredis.FakeRedis(server=servidor, decode_responses=True)
    redis_assincrono.from_url = lambda *a, **k: fakeredis.aioredis.FakeRedis(server=servidor, decode_responses=True)
    redis_assincrono.Redis.from_url = classmethod(lambda cls, *a, **k: fakeredis.aioredis.FakeRedis(server=servidor, decode_responses=True))
    redis_sincrono.from_url = lambda *a, **k: fakeredis.FakeRedis(server=servidor, decode_responses=True)

    banco = _Banco()
    _semear(banco)
    import app.db.supabase as modulo_banco
    modulo_banco.create_client = lambda *_a, **_k: banco

    import httpx
    from app.main import app as aplicacao
    import app.agent.gemini_client as gemini
    import app.buffer.manager as buffer

    # O provedor falso do repositório, sem ligar o REHEARSAL_MODE: em modo ensaio o código pula
    # o aviso pós-repasse e o contato automático do vendedor, e o que se quer aqui é o caminho de
    # produção inteiro. Só a saída para o WhatsApp é trocada.
    import app.whatsapp.registry as registro_de_provedores
    from app.whatsapp.mock_provider import MockProvider
    _trocar_em_todos_os_modulos(registro_de_provedores.get_provider,
                                lambda canal: MockProvider((canal or {}).get("provider_config", {})))

    async def _sem_ia(*_a, **_k):
        raise RuntimeError("arnês diferencial: nenhuma chamada de IA sai")
    for nome in ("generate", "generate_content", "generate_json"):
        if hasattr(gemini, nome):
            _trocar_em_todos_os_modulos(getattr(gemini, nome), _sem_ia)

    # O sono real só atrasaria: tudo que dorme no caminho (digitando, pausa entre bolhas) passa a
    # devolver o controle na hora. A ordem dos envios não muda.
    sono_real = asyncio.sleep

    async def _sem_sono(_segundos=0, resultado=None):
        await sono_real(0)
        return resultado
    asyncio.sleep = _sem_sono

    descarregar = buffer._wait_and_flush

    async def _temporizador_parado(*_a, **_k):
        return None
    buffer._wait_and_flush = _temporizador_parado

    aplicacao.state.redis = r
    await r.set("config:buffer_enabled", "1")
    conversas = json.loads((AQUI / "conversas.json").read_text(encoding="utf-8"))["conversas"]
    saida: dict = {}
    lidas = 0
    seq = 0
    transporte = httpx.ASGITransport(app=aplicacao)
    async with httpx.AsyncClient(transport=transporte, base_url="http://arnes.invalid") as cliente:
        for conversa in conversas:
            telefone = conversa["telefone"]
            enviados: list[dict] = []
            passos = []
            for passo in conversa["passos"]:
                problemas = []
                for entrada in passo["lead"]:
                    if "texto" in entrada:
                        mensagem = _mensagem_de_texto(entrada["texto"])
                    else:
                        mensagem = _mensagem_de_clique(entrada["toque"], enviados)
                        if mensagem is None:
                            problemas.append(f"rótulo não oferecido: {entrada['toque']}")
                            continue
                    seq += 1
                    resposta = await cliente.post("/webhook/meta", json=_payload(telefone, mensagem, f"wamid.ARNES{seq:05d}"))
                    if resposta.status_code != 200:
                        problemas.append(f"webhook devolveu {resposta.status_code}")
                await _assentar()
                # Fim do passo: o temporizador do buffer "vence" e o turno roda, como em produção.
                await r.delete(f"buffer:{telefone}:{CANAL}:lock")
                await descarregar(r, telefone, CANAL)
                await _assentar()
                # A trava por lead é liberada por um script Lua, que o `fakeredis` só roda com o
                # pacote `lupa`. Sem isto o turno seguinte esperaria a trava vencer (90 s).
                for chave in await r.keys("lock:*"):
                    await r.delete(chave)
                novos, lidas = _ler_envios(registro, lidas)
                enviados.extend(novos)
                passos.append({"lead": passo["lead"], "enviado": novos, **({"problemas": problemas} if problemas else {})})
            saida[conversa["nome"]] = {"passos": passos, "estado": _estado(banco, telefone)}
    asyncio.sleep = sono_real
    return saida


def _estado(banco: _Banco, telefone: str) -> dict:
    """O que ficou gravado para o lead. NÃO entra na comparação de texto: é a diferença esperada
    (card, segmento, responsável, nota) e serve para os testes de estado da árvore nova."""
    t = banco.tabelas
    lead = next((l for l in t["leads"] if telefone[-8:] in _txt(l.get("phone"))), None)
    if not lead:
        return {"lead": None}
    funis = {p["id"]: p["name"] for p in t["pipelines"]}
    etapas = {e["id"]: e["key"] for e in t["pipeline_stages"]}
    conversa = next((c for c in t["conversations"] if c.get("lead_id") == lead["id"]), {})
    estado_fluxo = conversa.get("flow_state") or {}
    return {
        "lead": {k: lead.get(k) for k in ("segmento", "stage", "assigned_to", "ai_enabled", "human_control", "opt_out")},
        "repassado": isinstance((lead.get("metadata") or {}).get("handoff"), dict),
        "no_do_fluxo": estado_fluxo.get("node") if isinstance(estado_fluxo, dict) else None,
        "cards": sorted([{"funil": funis.get(d.get("pipeline_id")), "etapa": etapas.get(d.get("stage_id")),
                          "titulo": d.get("title"), "responsavel": d.get("assigned_to")}
                         for d in t["deals"] if d.get("lead_id") == lead["id"]], key=lambda c: _txt(c["funil"])),
        "jobs_agendados": sorted(_txt(j.get("job_type") or j.get("type")) for j in t.get("follow_up_jobs", [])
                                 if j.get("lead_id") == lead["id"]),
        "eventos": sorted({e.get("event_type") for e in t.get("lead_events", []) if e.get("lead_id") == lead["id"]} - {None}),
    }


def main() -> None:
    backend, destino = Path(sys.argv[1]).resolve(), Path(sys.argv[2])
    import logging
    logging.disable(logging.CRITICAL if "--log" not in sys.argv else logging.NOTSET)
    conversas = asyncio.run(rodar(backend))
    commit = subprocess.run(["git", "-C", str(backend), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    destino.write_text(json.dumps({"commit": commit, "conversas": conversas}, ensure_ascii=False, indent=1),
                       encoding="utf-8")
    print(f"conversas de {commit[:8]} gravadas em {destino}")


if __name__ == "__main__":
    main()
