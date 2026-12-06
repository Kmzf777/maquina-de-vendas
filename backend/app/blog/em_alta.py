"""Trilha "em alta" (decisão do Rafael, 06/12/2026): comentar algo que está em alta, mas só do mundo do café.

O agente procura notícias e tendências da última semana (busca do Google) e devolve candidatos com categoria,
relevância e fontes. O filtro daqui só deixa passar o que é do mundo do café, relevante, com fonte e ainda não
coberto. No máximo uma proposta de "em alta" por semana; o Rafael aprova pelo WhatsApp, igual aos guias.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from app.blog.tipos import Guia

CATEGORIAS = {
    "safra-clima": "safra, colheita, clima, geada, seca e chuva nas lavouras",
    "mercado": "mercado do café: exportação, preço da saca, consumo no Brasil",
    "cafeterias-tendencias": "cafeterias, bebidas da moda, tendências de consumo",
    "metodos-bebidas": "métodos de preparo e equipamentos",
    "eventos-concursos": "feiras, concursos (Cup of Excellence, Semana Internacional do Café), prêmios",
    "ciencia-cultivo": "pesquisa agronômica, variedades, sustentabilidade, certificações",
    "cultura": "história e cultura do café, Minas Gerais e a região da Serra da Canastra",
}
# Fora sempre: alegação de saúde (proibida no blog), política, celebridade sem ligação com café, o que não é café.
MIN_RELEVANCIA = 7
INTERVALO = timedelta(days=7)


@dataclass
class Candidato:
    assunto: str
    resumo: str
    categoria: str
    relevancia: int
    fontes: list[str] = field(default_factory=list)


def _chave(s: str) -> str:
    s = unicodedata.normalize("NFD", s).encode("ascii", "ignore").decode().lower()
    return " ".join(w for w in re.findall(r"[a-z0-9]+", s) if len(w) > 3)


def _parecido(a: str, b: str) -> bool:
    ka, kb = set(_chave(a).split()), set(_chave(b).split())
    return bool(ka and kb) and len(ka & kb) / min(len(ka), len(kb)) >= 0.6


def filtrar_em_alta(candidatos: list[Candidato], ja_cobertos: list[str], min_relevancia: int = MIN_RELEVANCIA) -> list[Candidato]:
    r: list[Candidato] = []
    for c in candidatos:
        if c.categoria not in CATEGORIAS or c.relevancia < min_relevancia or not c.fontes:
            continue
        if any(_parecido(c.assunto, x) for x in [*ja_cobertos, *(y.assunto for y in r)]):
            continue
        r.append(c)
    return sorted(r, key=lambda c: c.relevancia, reverse=True)


def precisa_em_alta(guias: list[Guia], agora: datetime, intervalo: timedelta = INTERVALO) -> bool:
    ultimos = [datetime.fromisoformat(g.criado_em) for g in guias if g.tipo == "em_alta"]
    return not ultimos or agora - max(ultimos) >= intervalo


PROMPT_BUSCA = """Pesquise no Google (Brasil, pt-BR) as notícias e tendências DOS ÚLTIMOS 7 DIAS do mundo do café que
interessariam a quem toma café especial no Brasil. Exemplos: safra e clima nas lavouras, mercado e exportação, preço da
saca, cafeterias e bebidas da moda, métodos de preparo, feiras e concursos, pesquisa e variedades, cultura do café em
Minas Gerais. NÃO traga: estudos de saúde/benefícios do café, política, celebridades, nada que não seja café.
Liste de 5 a 10 assuntos, cada um com 2 a 3 linhas do que aconteceu e os links das fontes."""

PROMPT_EXTRAIR = """Transforme a pesquisa abaixo em JSON. Para cada assunto:
{"assunto": "título curto", "resumo": "2 linhas", "categoria": uma de [%s, "saude", "outro"],
 "relevancia": 0-10 (quanto interessa a quem toma café especial e combina com uma marca de café de fazenda),
 "fontes": ["urls citadas na pesquisa"]}
Devolva só JSON: {"candidatos": [...]}.

Pesquisa:
""" % ", ".join(f'"{c}"' for c in CATEGORIAS)
