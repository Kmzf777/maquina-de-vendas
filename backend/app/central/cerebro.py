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
