"""Os temas de guia (pilares e clusters da pesquisa de concorrência,
Canastra-Content-Creator/research_notes/SEO e GEO site Shopify/concorrencia-blogs.md §4.2).

Classificação por palavra: a legenda e a transcrição são curtas e diretas, e palavra dá um resultado que o
Rafael entende e corrige. As chaves são comparadas sem acento e em minúsculas.
"""
from __future__ import annotations

import re
import unicodedata
from typing import NamedTuple

PILARES = ("preparo", "cafe-especial", "da-fazenda-a-xicara", "formatos-praticos", "presentes", "receitas")


class Tema(NamedTuple):
    id: str
    pilar: str
    nome: str
    palavra_chave: str
    chaves: tuple[str, ...]


TEMAS: tuple[Tema, ...] = (
    Tema('cafe-coado', 'preparo', 'Como fazer café coado', 'como fazer café coado', ('coado', 'coar', 'passar um cafe', 'passar cafe', 'filtro de papel', 'filtro de pano', 'coador', 'melitta',)),
    Tema('proporcao-cafe-agua', 'preparo', 'Proporção de café e água', 'proporção café e água', ('proporcao', 'quantas gramas', 'gramas de cafe', 'ml de agua', '1:15', '1:16', 'medida do cafe', 'quanto cafe',)),
    Tema('moagem', 'preparo', 'Moagem do café para cada método', 'moagem do café', ('moagem', 'moer', 'moido fino', 'moido grosso', 'moedor',)),
    Tema('v60', 'preparo', 'Hario V60 passo a passo', 'como usar V60', ('v60', 'hario', 'pour over', 'pour-over',)),
    Tema('prensa-francesa', 'preparo', 'Prensa francesa', 'como fazer café na prensa francesa', ('prensa francesa', 'french press', 'prensa',)),
    Tema('cafeteira-italiana', 'preparo', 'Cafeteira italiana (moka)', 'como usar cafeteira italiana', ('cafeteira italiana', 'moka', 'italiana',)),
    Tema('cold-brew', 'preparo', 'Cold brew em casa', 'como fazer cold brew', ('cold brew', 'cafe gelado', 'extracao a frio',)),
    Tema('cafe-amargo', 'preparo', 'Por que meu café fica amargo?', 'café amargo o que fazer', ('amargo', 'amargor', 'queimado', 'adstringente', 'agua fervendo', 'temperatura da agua',)),
    Tema('especial-gourmet', 'cafe-especial', 'Café especial × gourmet × tradicional', 'diferença café gourmet e especial', ('gourmet', 'cafe especial', 'cafe tradicional', 'cafe de mercado', 'cafe comum', 'extraforte',)),
    Tema('pontuacao-sca', 'cafe-especial', 'Pontuação SCA', 'pontuação café especial SCA', ('sca', 'pontuacao', 'pontos', 'q-grader', 'q grader', 'cupping', 'prova de xicara',)),
    Tema('graos-ou-moido', 'cafe-especial', 'Café em grãos ou moído', 'café em grãos ou moído', ('em graos', 'grao ou moido', 'graos ou moido', 'cafe moido', 'comprar em grao',)),
    Tema('torra', 'cafe-especial', 'Torra clara, média ou escura', 'tipos de torra de café', ('torra', 'torrado', 'torrefacao', 'torrar', 'ponto de torra',)),
    Tema('armazenar', 'cafe-especial', 'Como armazenar café', 'como armazenar café', ('armazenar', 'guardar o cafe', 'validade', 'geladeira', 'pote', 'valvula',)),
    Tema('rotulo', 'cafe-especial', 'Como ler o rótulo do café', 'como escolher café especial', ('rotulo', 'embalagem', 'data de torra', 'como escolher',)),
    Tema('colheita-fazenda', 'da-fazenda-a-xicara', 'Colheita na fazenda em Pratinha', 'colheita do café', ('colheita', 'safra', 'fazenda', 'lavoura', 'pe de cafe', 'cafezal', 'pratinha',)),
    Tema('processos', 'da-fazenda-a-xicara', 'Processos: natural, cereja descascado, fermentado', 'processo natural café', ('natural', 'cereja descascado', 'fermentado', 'fermentacao', 'secagem', 'terreiro', 'processo',)),
    Tema('variedades', 'da-fazenda-a-xicara', 'Variedades de café', 'café bourbon amarelo', ('bourbon', 'catuai', 'mundo novo', 'variedade', 'arara', 'topazio',)),
    Tema('microlote', 'da-fazenda-a-xicara', 'O que é microlote', 'o que é café microlote', ('microlote', 'micro lote', 'lote',)),
    Tema('serra-da-canastra', 'da-fazenda-a-xicara', 'Café da região da Serra da Canastra', 'café serra da canastra', ('serra da canastra', 'regiao', 'altitude', 'terroir', 'clima',)),
    Tema('drip-coffee', 'formatos-praticos', 'Como usar drip coffee', 'como usar drip coffee', ('drip', 'sache', 'coador individual',)),
    Tema('capsulas', 'formatos-praticos', 'Cápsula compatível Nespresso', 'cápsula compatível nespresso café especial', ('capsula', 'nespresso', 'compativel',)),
    Tema('cafe-com-canela', 'formatos-praticos', 'Café com canela', 'café com canela', ('canela',)),
    Tema('kit-presente', 'presentes', 'Kit de café para presente', 'kit café presente', ('presente', 'kit', 'natal', 'amigo secreto', 'dia dos pais', 'dia das maes', 'cesta', 'brinde',)),
    Tema('receitas', 'receitas', 'Receitas com café', 'receitas com café', ('receita', 'affogato', 'drink', 'sobremesa', 'bolo', 'tiramisu', 'leite', 'cappuccino',)),
)


def tema_por_id(id_: str) -> Tema | None:
    return next((t for t in TEMAS if t.id == id_), None)


def sem_acento(s: str) -> str:
    return unicodedata.normalize("NFD", s).encode("ascii", "ignore").decode().lower()


def classificar_tema(texto: str) -> str | None:
    """O tema com mais palavras-chave no texto; empate fica com o primeiro da lista. Nenhuma: None."""
    t = " " + re.sub(r"[^a-z0-9:]+", " ", sem_acento(texto)) + " "
    melhor: tuple[str, int] | None = None
    for tema in TEMAS:
        pontos = sum(1 for c in tema.chaves if f" {c} " in t or f" {c}s " in t)
        if pontos and (melhor is None or pontos > melhor[1]):
            melhor = (tema.id, pontos)
    return melhor[0] if melhor else None
