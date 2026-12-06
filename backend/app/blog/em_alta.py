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
    # Rafael, 06/12/2026: o mundo de fora que mexe com o café, e gente famosa que dê para ligar ao café.
    "macro-agro": "agro e economia que mexem com o café: guerra, dólar, frete, fertilizante, juros, commodities e o efeito no preço",
    "cultura-pop": "famoso, série, filme ou viral que dê para ligar ao café ou ao jeito mineiro de tomar café",
}
# Fora sempre: alegação de saúde (proibida no blog), política partidária, celebridade sem ligação com café, o que não é
# café, e notícia que gira em torno de outra marca, fazenda, produtor ou cafeteria (seria propaganda do concorrente).
MIN_RELEVANCIA = 7
INTERVALO = timedelta(days=7)


@dataclass
class Candidato:
    assunto: str
    resumo: str
    categoria: str
    relevancia: int
    fontes: list[str] = field(default_factory=list)
    concorrente: bool = False  # a notícia é sobre outra marca/fazenda/produtor/cafeteria


def _chave(s: str) -> str:
    s = unicodedata.normalize("NFD", s).encode("ascii", "ignore").decode().lower()
    return " ".join(w for w in re.findall(r"[a-z0-9]+", s) if len(w) > 3)


def _parecido(a: str, b: str) -> bool:
    ka, kb = set(_chave(a).split()), set(_chave(b).split())
    return bool(ka and kb) and len(ka & kb) / min(len(ka), len(kb)) >= 0.6


def filtrar_em_alta(candidatos: list[Candidato], ja_cobertos: list[str], min_relevancia: int = MIN_RELEVANCIA) -> list[Candidato]:
    r: list[Candidato] = []
    for c in candidatos:
        if c.concorrente or c.categoria not in CATEGORIAS or c.relevancia < min_relevancia or not c.fontes:
            continue
        if any(_parecido(c.assunto, x) for x in [*ja_cobertos, *(y.assunto for y in r)]):
            continue
        r.append(c)
    return sorted(r, key=lambda c: c.relevancia, reverse=True)


def precisa_em_alta(guias: list[Guia], agora: datetime, intervalo: timedelta = INTERVALO) -> bool:
    ultimos = [datetime.fromisoformat(g.criado_em) for g in guias if g.tipo == "em_alta"]
    return not ultimos or agora - max(ultimos) >= intervalo


PROMPT_BUSCA = """Pesquise no Google (Brasil, pt-BR) o que está em alta NOS ÚLTIMOS 7 DIAS e que dá para comentar num blog
de uma marca de café especial de fazenda (Minas Gerais). Vale:
- o mundo do café: safra, clima e geada, mercado e exportação, preço da saca, bebidas da moda, métodos, feiras;
- o mundo de fora que mexe com o café: guerra, dólar, frete, fertilizante, commodities, e como isso chega ao preço do café;
- gente famosa, série, filme ou viral que dê para ligar ao café ou ao jeito mineiro de tomar café.
NÃO traga: estudos de saúde/benefícios do café, política partidária, nada sem ligação com café, e notícia que gira em torno
de OUTRA marca, fazenda, produtor ou cafeteria (prêmio de um concorrente, lançamento de outra marca).
Liste de 6 a 10 assuntos, cada um com 2 a 3 linhas do que aconteceu, por que tem a ver com café, e os links das fontes."""

PROMPT_EXTRAIR = """Transforme a pesquisa abaixo em JSON. Para cada assunto:
{"assunto": "título curto", "resumo": "2 linhas", "categoria": uma de [%s, "saude", "outro"],
 "relevancia": 0-10 (quanto interessa a quem toma café especial e dá para a Canastra comentar com propriedade),
 "concorrente": true se a notícia é sobre outra marca, fazenda, produtor ou cafeteria específica; senão false,
 "fontes": [só as fontes que tratam desse assunto, a mais direta primeiro; nunca site de marca ou loja de café concorrente]}
Devolva só JSON: {"candidatos": [...]}.

Pesquisa:
""" % ", ".join(f'"{c}"' for c in CATEGORIAS)
