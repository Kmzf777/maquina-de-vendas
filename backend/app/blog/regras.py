"""As regras duras do texto, conferidas por código antes de subir para a Shopify e de novo antes de publicar
(no texto que está NA LOJA, porque o Rafael pode ter editado no admin).

Bloqueio: Medeiros (a fazenda é em Pratinha/MG), alegação de saúde, preço, custo interno (CMV), selo de origem
(Pratinha fica fora da DO Canastra do INPI) e HTML ativo. `[VERIFICAR]` é aviso no rascunho e bloqueio na publicação.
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
    "origem": "trata a Serra da Canastra como selo (DO/IG)",
    "html": "tem HTML ativo (script, iframe, style ou evento)",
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
    ("origem", re.compile(
        r"denomina[çc][ãa]o\s+de\s+origem|indica[çc][ãa]o\s+geogr[áa]fica|\b(?:DO|IG)\s+(?:da\s+)?(?:Serra\s+da\s+)?Canastra\b|"
        r"selo\s+(?:de\s+origem\s+)?(?:da\s+)?(?:Serra\s+da\s+)?Canastra", _I)),
    ("html", re.compile(r"<\s*(?:script|iframe|style|object|embed|form|link|meta)\b|\son[a-z]+\s*=|javascript:", _I)),
]


def _sem_tags(h: str) -> str:
    return _html.unescape(re.sub(r"<[^>]*>", " ", h))


def problemas_do_texto(h: str) -> list[Problema]:
    r: list[Problema] = []
    for tipo, rx in REGRAS:
        alvo = h if tipo == "html" else _sem_tags(h)
        m = rx.search(alvo)
        if m:
            trecho = re.sub(r"\s+", " ", alvo[max(0, m.start() - 30): m.end() + 30]).strip()
            r.append(Problema(tipo, trecho))
    return r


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
    campos = [("título", r.titulo), ("title_tag", r.title_tag), ("description_tag", r.description_tag),
              ("resumo", r.resumo_html), ("corpo", r.corpo_html), ("alt da imagem", r.alt_imagem)]
    for nome, texto in campos:
        bloqueios += [f"{nome} {descrever(p)}" for p in problemas_do_texto(texto)]
    n = sum(contar_verificar(t) for _, t in campos)
    if n:
        avisos.append(f"{n} {'trecho' if n == 1 else 'trechos'} [VERIFICAR] para o Rafael conferir antes de publicar")
    return bloqueios, avisos


_REDE = {"youtube": "YouTube", "instagram": "Instagram", "tiktok": "TikTok"}


def linha_transparencia(autor: str, videos: list[tuple[str, str]], data_iso: str) -> str:
    """A linha fixa de transparência (o Google pede dizer ao leitor como a automação foi usada)."""
    links = ", ".join(f'<a href="{_html.escape(u)}">{_REDE.get(rede, rede)} {i}</a>' for i, (u, rede) in enumerate(videos, 1))
    data = "/".join(reversed(data_iso[:10].split("-")))
    return (f"<p data-transparencia><em>Este guia foi escrito a partir dos vídeos do Café Canastra ({links}), "
            f"com ajuda de IA na pesquisa e na organização do texto, e revisado por {_html.escape(autor)} em {data}.</em></p>")


def montar_corpo(corpo_html: str, autor: str, videos: list[tuple[str, str]], data_iso: str) -> str:
    limpo = re.sub(r"\s*<p data-transparencia>[\s\S]*?</p>\s*$", "", corpo_html)
    return f"{limpo}\n{linha_transparencia(autor, videos, data_iso)}"
