"""As regras duras do texto, conferidas por código antes de subir para a Shopify e de novo antes de publicar
(no texto que está NA LOJA, porque o Rafael pode ter editado no admin).

Bloqueio: Medeiros (a fazenda é em Pratinha/MG), alegação de saúde, preço, custo interno (CMV), selo de origem
(Pratinha fica fora da DO Canastra do INPI), HTML ativo e qualquer menção a que o texto foi feito por IA (proibido pelo
Rafael em 05/12/2026: o blog nunca diz isso). `[VERIFICAR]` é aviso no rascunho e bloqueio na publicação.
"""
from __future__ import annotations

import html as _html
import re
from typing import NamedTuple

from app.blog.tipos import Rascunho

LIMITE_TITLE = 60
LIMITE_DESCRIPTION = 155


class Problema(NamedTuple):
    tipo: str
    trecho: str


DESCRICAO = {
    "medeiros": "cita Medeiros (a fazenda é em Pratinha/MG)",
    "saude": "tem alegação de saúde",
    "preco": "tem preço",
    "custo": "tem custo interno (CMV)",
    "origem": "encosta selo (IG/DO) na marca: IG ou DO no mesmo parágrafo que Canastra, Pratinha ou a nossa fazenda",
    "html": "tem HTML ativo (script, iframe, style ou evento)",
    "ia": "diz que o texto foi feito por IA (proibido no blog)",
    "estilo": "tem vício de texto de IA (escreva como gente)",
    "concorrente": "cita ou linka marca/loja de café concorrente (não damos palco a concorrente)",
}

_I = re.IGNORECASE
REGRAS: list[tuple[str, re.Pattern]] = [
    ("medeiros", re.compile(r"medeiros", _I)),
    ("saude", re.compile(
        r"emagrec\w*|antioxidante\w*|\bprevine\w*\s+(?:o\s+|a\s+|contra\s+)?(?:c[âa]ncer|diabetes|doen[çc]\w*|infarto|alzheimer|parkinson|envelhecimento|gripe)|preven[çc][ãa]o\s+d[eao]\s+(?:c[âa]ncer|diabetes|doen[çc]\w*)|\bcura(?:r|m)?\b|reduz\w*\s+o\s+risco|"
        r"risco\s+de\s+(?:c[âa]ncer|diabetes|doen[çc]a)|faz\s+bem\s+(?:para|pra|à)\s+(?:a\s+)?sa[úu]de|"
        r"benef[íi]cios?\s+(?:para|pra|à)\s+(?:a\s+)?sa[úu]de|\bsaud[áa]vel\b|colesterol|diabetes|c[âa]ncer|"
        r"press[ãa]o\s+arterial|anti-?inflamat[óo]ri\w*|imunidade|\bacelera\s+o\s+metabolismo", _I)),
    ("preco", re.compile(r"R\$\s*\d|\b\d+(?:[.,]\d+)?\s*reais\b|\bpor\s+apenas\b", _I)),
    ("custo", re.compile(r"\bCMV\b|custo\s+(?:da\s+mercadoria|do\s+produto|de\s+produ[çc][ãa]o)", _I)),
    ("html", re.compile(r"<\s*(?:script|iframe|style|object|embed|form|link|meta)\b|\son[a-z]+\s*=|javascript:", _I)),
    # Vícios de texto de IA (Rafael, 06/12/2026: "conteúdo menos AI slop, com cara de que um humano escreveu").
    ("estilo", re.compile(
        r"no\s+(?:mundo|universo)\s+do\s+caf[ée]|vale\s+(?:ressaltar|destacar|lembrar\s+que)|[ée]\s+importante\s+(?:destacar|ressaltar|notar)|"
        r"mergulh\w*|desvend\w*|jornada|neste\s+artigo|nesse\s+artigo|em\s+suma\b|em\s+conclus[ãa]o|experi[êe]ncia\s+sensorial\s+[úu]nica|"
        r"n[ãa]o\s+[ée]\s+apenas\b|a\s+verdade\s+nua\s+e\s+crua|caf[ée]\s+de\s+verdade|sabor(?:es)?\s+inigual[áa]ve(?:l|is)|explos[ãa]o\s+de\s+sabor(?:es)?|mais\s+do\s+que\s+uma?\s+(?:simples\s+)?bebida|sem\s+mais\s+delongas|"
        r"eleve\s+(?:a\s+)?sua\s+experi[êe]ncia|fascinante|verdadeira\s+obra\s+de\s+arte", _I)),
    # Concorrente (Rafael, 06/12/2026): nunca citar nem linkar marca, loja ou cafeteria de café concorrente, nem como fonte.
    # Nespresso e Melitta ficam de fora da lista de propósito: "cápsula compatível Nespresso" e "coador Melitta" são uso nosso.
    ("concorrente", re.compile(
        r"orfeu|rei\s*do\s*caf[ée]|reidocafe|unique\s*caf[ée]s|uniquecafes|rua\s*do\s*caf[ée]|ruadocafe|moka\s*clube|mokaclube|"
        r"coffee\s*mais|coffeemais|coffee\+\+|tr[êe]s\s+cora[çc][õo]es|3\s*cora[çc][õo]es|3coracoes|caf[ée]\s+pil[ãa]o|cafepilao|"
        r"santa\s+m[ôo]nica|baggio|caf[ée]\s*gera[çc][õo]es|cafegeracoes|jotac[êe]|supernova\s+coffee|lucca\s+caf[ée]s|"
        r"um\s+coffee\s+co|daterra|caf[ée]\s+do\s+ponto|caf[ée]\s+pel[ée]|caf[ée]\s+melitta", _I)),
    # "IA" só em maiúsculas e como palavra inteira (não pega dia, via, Bahia nem IAC, a variedade de café).
    ("ia", re.compile(r"\bIA\b|(?i:intelig[êe]ncia\s+artificial|\bchatgpt\b|\bgemini\b|\bgpt\b|\bllm\b|"
                      r"(?:gerad|escrit|produzid|criad)[oa]s?\s+automaticamente|conte[úu]do\s+gerado)")),
]


def _sem_tags(h: str) -> str:
    return _html.unescape(re.sub(r"<[^>]*>", " ", h))


# Selo de origem (decisão do Rafael, 06/12/2026): falar de IG/DO de outras regiões (Cerrado Mineiro, a pesquisa da USP)
# pode; o que não pode é encostar selo na marca — IG/DO no MESMO parágrafo que Canastra, Pratinha ou "nossa fazenda".
_SELO = re.compile(r"(?i:denomina[çc][ãa]o\s+de\s+origem|indica[çc][ãa]o\s+geogr[áa]fica|indica[çc][ãa]o\s+de\s+proced[êe]ncia|"
                   r"selo\s+de\s+origem)|\b(?:DO|IG)\b")
_MARCA = re.compile(r"canastra|pratinha|nossa\s+fazenda|nossas?\s+lavouras?|nossos?\s+caf[ée]s?|\bsomos\b", _I)
_BLOCO = re.compile(r"</(?:p|li|h[1-6]|div|td|th|blockquote)>", _I)


def _trecho(alvo: str, ini: int, fim: int) -> str:
    return re.sub(r"\s+", " ", alvo[max(0, ini - 30): fim + 30]).strip()


def problemas_do_texto(h: str) -> list[Problema]:
    r: list[Problema] = []
    for tipo, rx in REGRAS:
        alvo = h if tipo in ("html", "concorrente") else _sem_tags(h)
        m = rx.search(alvo)
        if m:
            r.append(Problema(tipo, _trecho(alvo, m.start(), m.end())))
    for bloco in _BLOCO.split(h):
        texto = _sem_tags(bloco)
        m = _SELO.search(texto)
        if m and _MARCA.search(texto):
            r.append(Problema("origem", _trecho(texto, m.start(), m.end())))
            break
    return r


# Chamada para ação (decisão do Rafael, 06/12/2026): todo post termina com <p class="cta"> e um link de produto.
_CTA = re.compile(r'<p[^>]*class="cta"[^>]*>(?:(?!</p>)[\s\S])*?href="/products/[a-z0-9-]+"', _I)


def tem_chamada(corpo_html: str) -> bool:
    return bool(_CTA.search(corpo_html or ""))


# Direito autoral (Lei 9.610/98, 10/12/2026): o texto não copia frase das páginas que o robô leu na pesquisa. Citação
# curta entre aspas, com a fonte, pode (art. 46, III); o que se confere é o texto fora das aspas.
MIN_PALAVRAS_COPIA = 12
_ASPAS = re.compile(r'"[^"]{0,300}"|“[^”]{0,300}”|«[^»]{0,300}»')


def _palavras(t: str) -> list[str]:
    import unicodedata
    t = unicodedata.normalize("NFD", t).encode("ascii", "ignore").decode().lower()
    return re.findall(r"[a-z0-9]+", t)


def trechos_copiados(corpo_html: str, fontes: list[tuple[str, str]], n: int = MIN_PALAVRAS_COPIA) -> list[str]:
    """Os trechos de n+ palavras seguidas iguais a uma página lida (url, texto), um por página."""
    texto = _palavras(_ASPAS.sub(" ", _sem_tags(corpo_html or "")))
    if len(texto) < n:
        return []
    achados = []
    for url, fonte in fontes:
        p = _palavras(fonte or "")
        janelas = {tuple(p[i:i + n]) for i in range(len(p) - n + 1)}
        for i in range(len(texto) - n + 1):
            if tuple(texto[i:i + n]) in janelas:
                achados.append(f'copia de {url} o trecho "{" ".join(texto[i:i + n])}…" (reescreva com palavras próprias ou cite curto entre aspas)')
                break
    return achados


def contar_verificar(texto: str) -> int:
    return len(re.findall(r"\[\s*verificar\b[^\]]*\]", texto or "", _I))


def descrever(p: Problema) -> str:
    return f'{DESCRICAO[p.tipo]}: "{p.trecho}"'


_HANDLE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


def validar_rascunho(r: Rascunho) -> tuple[list[str], list[str]]:
    bloqueios: list[str] = []
    avisos: list[str] = []
    if not r.titulo.strip():
        bloqueios.append("título vazio")
    if not _HANDLE.match(r.handle) or len(r.handle) > 80:
        bloqueios.append(f'handle inválido: "{r.handle}" (só minúsculas, números e hífen)')
    if not r.title_tag.strip() or len(r.title_tag) > LIMITE_TITLE:
        bloqueios.append(f"title_tag com {len(r.title_tag)} caracteres (máx. {LIMITE_TITLE})")
    if not r.description_tag.strip() or len(r.description_tag) > LIMITE_DESCRIPTION:
        bloqueios.append(f"description_tag com {len(r.description_tag)} caracteres (máx. {LIMITE_DESCRIPTION})")
    if not r.corpo_html.strip():
        bloqueios.append("corpo vazio")
    elif not tem_chamada(r.corpo_html):
        bloqueios.append('falta a chamada para ação no fim: um <p class="cta"> com o café que combina e o link /products/<handle>')
    campos = [("título", r.titulo), ("title_tag", r.title_tag), ("description_tag", r.description_tag),
              ("resumo", r.resumo_html), ("corpo", r.corpo_html), ("alt da imagem", r.alt_imagem)]
    for nome, texto in campos:
        bloqueios += [f"{nome} {descrever(p)}" for p in problemas_do_texto(texto)]
    n = sum(contar_verificar(t) for _, t in campos)
    if n:
        avisos.append(f"{n} {'trecho' if n == 1 else 'trechos'} [VERIFICAR] para o Rafael conferir antes de publicar")
    return bloqueios, avisos


def montar_corpo(corpo_html: str, autor: str = "", videos: list[tuple[str, str]] | None = None, data_iso: str = "") -> str:
    """O corpo que vai para a loja. Nenhuma linha sobre IA (proibido pelo Rafael, 05/12/2026); a de versões antigas sai."""
    return re.sub(r"\s*<p data-transparencia>[\s\S]*?</p>\s*$", "", corpo_html)
