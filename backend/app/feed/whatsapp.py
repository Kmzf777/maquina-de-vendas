"""As mensagens do agente de feed no WhatsApp (corpo + botões). Puro.

Limites da Meta para mensagem interativa: até 3 botões, título até 20 caracteres, corpo até 1024.
Id do botão: `feed:<op>:<post>`; o roteador da central desvia esses cliques antes da ValerIA.
"""
from __future__ import annotations

from app.feed.tipos import Post

PREFIXO = "feed:"
OPS = ("publicar", "agendar", "descartar")
LIMITE_CORPO = 1000   # 1024 da Meta menos o prefixo "🖼️ Feed: " que a central põe
_LINHA = {"consumo": "quem toma café", "empresas": "cafeteria e marca própria"}


def botao_id(op: str, post_id: str) -> str:
    return f"{PREFIXO}{op}:{post_id}"


def ler_botao(payload: str | None) -> tuple[str, str] | None:
    if not payload or not payload.startswith(PREFIXO):
        return None
    partes = payload[len(PREFIXO):].split(":", 1)
    if len(partes) != 2 or partes[0] not in OPS or not partes[1]:
        return None
    return partes[0], partes[1]


def nome_do_post(p: Post) -> str:
    """Toda mensagem diz de qual post fala (lição do blog, 06/12/2026)."""
    return f"o post “{p.titulo}”"


def _laudo(p: Post) -> str:
    reprovadas = p.laudo.get("reprovadas") or []
    verificar = int(p.laudo.get("verificar") or 0)
    partes = []
    if reprovadas:
        partes.append(f"⚠️ Lâminas reprovadas na conferência: {', '.join(str(x) for x in reprovadas)}.")
    if verificar:
        partes.append(f"⚠️ {verificar} {'trecho' if verificar == 1 else 'trechos'} [VERIFICAR] sem fonte.")
    return " ".join(partes) or "Conferência automática: sem pendência."


def msg_previa(p: Post) -> tuple[str, list[tuple[str, str]]]:
    n = len(p.laminas)
    cabeca = (f"Prévia de {nome_do_post(p)} (versão {p.versao}): {n} {'lâmina' if n == 1 else 'lâminas'}"
              f"{', ' + p.tipo if p.tipo else ''}, para {_LINHA.get(p.linha, p.linha)}.\n{_laudo(p)}\n\nLegenda:\n")
    rodape = "\n\nPara ajustar, escreva ou mande áudio dizendo o que mudar."
    sobra = LIMITE_CORPO - len(cabeca) - len(rodape)
    legenda = p.legenda.strip() or "(sem legenda ainda)"
    if len(legenda) > sobra:
        legenda = legenda[: max(sobra - 1, 0)] + "…"
    botoes = [(botao_id("publicar", p.id), "Publicar"), (botao_id("agendar", p.id), "Agendar"),
              (botao_id("descartar", p.id), "Descartar")]
    return cabeca + legenda + rodape, botoes
