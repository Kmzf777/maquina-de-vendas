"""S4 — a IA de texto livre não oferece Canela de 500 g (POLITICA-B2B.md versão 3.1, F5).

A versão 3.1 (06/12/2026) diz: Canela só em 250 g, moído; a de 500 g não existe. O resumo
`conteudo/politica_b2b.md`, que entra inteiro no prompt da IA, ainda dizia "250 g e 500 g"
para a Canela. Nenhum teste chama o modelo.
"""
from __future__ import annotations

import re

from app.button_flow import valeria_texto_livre as texto_livre


def _linhas_da_canela(texto: str) -> list[str]:
    return [l for l in texto.splitlines() if "canela" in l.lower()]


def test_resumo_e_da_versao_3_1():
    assert "versão 3.1" in texto_livre.politica().lower()


def test_canela_so_em_250_g():
    linhas = _linhas_da_canela(texto_livre.politica())
    assert linhas, "o resumo não fala da Canela"
    assert any("250 g" in l for l in linhas)
    assert not any("500 g" in l for l in linhas), linhas


def test_regra_geral_de_tamanho_nao_poe_500_g_na_canela():
    for linha in texto_livre.politica().splitlines():
        if linha.lower().startswith("- tamanhos"):
            assert not re.search(r"500 g para os três", linha), linha
