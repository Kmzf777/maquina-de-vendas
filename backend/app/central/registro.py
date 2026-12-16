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
MODULOS = ["app.central.agente", "app.blog.central", "app.feed.central"]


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
    # (redis, media_id, mime) -> True se o agente ficou com a imagem que o dono mandou (o feed guarda os prints de referência)
    imagem: Callable[[Any, str, str | None], Awaitable[bool]] | None = None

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
