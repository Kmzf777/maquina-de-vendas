"""NPS de 0 a 10 (decisões "novo" e N45; S17, 07/12/2026). PURO: nada aqui lê ou grava banco.

Uma pergunta, um template: `nps_semestral` (aprovado como marketing em 07/12) serve à 1ª
compra e à volta semestral, porque o texto não cita semestre nem pedido. A nota é DIGITADA.

Leitura da nota: conservadora de propósito. Só vira nota a mensagem que, tirada a cortesia
("bom dia", "obrigado", "nota"), é o número sozinho, "9/10" ou "8 de 10". Qualquer outra
coisa ("comprei 10 kg", "nota 9 mas o frete demorou") NÃO vira nota e vai para o João ler:
uma nota inventada estraga a medida; uma mensagem a mais para o João não estraga nada.

Kit: a pergunta própria do kit é o `joao_kit_serviu` do pós-kit (Serviu / Mais ou menos /
Não serviu). `faixa_do_kit` traduz o clique.
"""
from __future__ import annotations

import re
import unicodedata

TEMPLATE_NPS = "nps_semestral"
TEMPLATE_KIT = "joao_kit_serviu"

_NUMEROS_ESCRITOS: dict[str, int] = {
    "zero": 0, "um": 1, "uma": 1, "dois": 2, "duas": 2, "tres": 3, "quatro": 4, "cinco": 5,
    "seis": 6, "sete": 7, "oito": 8, "nove": 9, "dez": 10,
}

# Palavras que podem cercar a nota sem mudar o que ela é. Removidas em qualquer posição,
# mas o que SOBRA tem de ser só a nota (e "/10" ou "de 10").
_CORTESIA: frozenset[str] = frozenset({
    "ola", "oi", "bom", "boa", "dia", "tarde", "noite", "obrigado", "obrigada", "obg",
    "valeu", "joao", "nota", "minha", "dou", "eu", "e",
})

_FAIXAS_KIT: dict[str, str] = {
    "serviu": "serviu",
    "mais ou menos": "mais_ou_menos",
    "nao serviu": "nao_serviu",
}

_RESPOSTA_BAIXA = (
    "Obrigado pela sinceridade, {nome}. O que mais pesou para essa nota?\n\n"
    "Eu vou ler pessoalmente e te dou um retorno."
)
_RESPOSTA_MEDIA = "Obrigado, {nome}! O que faltou para ser um 10?"
_RESPOSTA_ALTA = "Que bom saber disso, {nome}! Obrigado."


def _sem_acento(texto: str) -> str:
    t = unicodedata.normalize("NFKD", texto.lower())
    return "".join(c for c in t if not unicodedata.combining(c))


def _numero(token: str) -> int | None:
    if token.isdigit():
        n = int(token)
        return n if 0 <= n <= 10 and len(token) <= 2 else None
    return _NUMEROS_ESCRITOS.get(token)


def ler_nota(texto: str | None) -> int | None:
    """A nota de 0 a 10 que a mensagem É, ou None. Nunca levanta."""
    if not isinstance(texto, str) or not texto.strip():
        return None
    t = _sem_acento(texto).replace("/", " / ")
    t = re.sub(r"[^\w\s/-]", " ", t)
    tokens = [tk for tk in t.split() if tk not in _CORTESIA]
    if not tokens:
        return None
    nota = _numero(tokens[0])
    if nota is None:
        return None
    if tokens[1:] in ([], ["/", "10"], ["de", "10"]):
        return nota
    return None


def faixa(nota: int) -> str:
    """detrator (0–6), neutro (7–8), promotor (9–10)."""
    if not isinstance(nota, int) or not 0 <= nota <= 10:
        raise ValueError(f"nota fora de 0 a 10: {nota!r}")
    if nota <= 6:
        return "detrator"
    if nota <= 8:
        return "neutro"
    return "promotor"


def avisa_joao(nota: int) -> bool:
    """Nota de 0 a 6 abre aviso ao João no mesmo dia."""
    return faixa(nota) == "detrator"


def espera_comentario(nota: int) -> bool:
    """0 a 8 ganham uma pergunta de volta; a próxima mensagem é o comentário."""
    return faixa(nota) != "promotor"


def resposta(nota: int, nome: str = "") -> str:
    """O texto livre que responde à nota (dentro da janela de 24 h que a resposta abriu)."""
    modelo = {"detrator": _RESPOSTA_BAIXA, "neutro": _RESPOSTA_MEDIA,
              "promotor": _RESPOSTA_ALTA}[faixa(nota)]
    nome = (nome or "").strip()
    if not nome:
        return modelo.replace(", {nome}", "")
    return modelo.format(nome=nome)


def calcular(notas: list[int]) -> int | None:
    """NPS = % de promotores − % de detratores, arredondado. Sem notas, None."""
    if not notas:
        return None
    faixas = [faixa(n) for n in notas]
    saldo = faixas.count("promotor") - faixas.count("detrator")
    return round(100 * saldo / len(notas))


def faixa_do_kit(rotulo: str | None) -> str | None:
    """Clique do `joao_kit_serviu` → serviu / mais_ou_menos / nao_serviu; outro texto, None."""
    if not isinstance(rotulo, str):
        return None
    t = " ".join(re.sub(r"[^\w\s]", " ", _sem_acento(rotulo)).split())
    return _FAIXAS_KIT.get(t)
