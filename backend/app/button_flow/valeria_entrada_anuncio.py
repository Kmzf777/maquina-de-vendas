"""Pular o menu quando o anúncio já disse o ramo (decisão 18, 30/11/2026).

Irmão de `valeria_entrada_lp`: lá a `origem` do formulário escolhe a tela de entrada;
aqui quem escolhe é o anúncio de clique-para-WhatsApp (`leads.meta_ad_id`, gravado pelo
webhook a partir do `referral.source_id`) ou a frase pronta que o anúncio põe na
primeira mensagem.

Os dois mapas vêm do ambiente, em JSON, e nascem VAZIOS: sem eles nada muda e todo lead
de anúncio continua entrando pelo menu (N0). Quem preenche é quem sabe quais anúncios
estão no ar (Tati, frente F6):

  VALERIA_ENTRADA_POR_ANUNCIO = {"120212345678901234": "N1", "120298765432109876": "P1"}
  VALERIA_ENTRADA_POR_FRASE   = {"Oi! Quero o café de vocês pra revender": "N1",
                                 "Oi! Quero café com a minha marca": "P1"}

A frase casa por COMEÇO (sem diferenciar maiúsculas, acentos, pontuação e espaços).

Só `N1` (atacado) e `P1` (marca própria) são aceitos: são as duas telas que têm
abertura própria em `valeria_entrada_lp.ABERTURA_POR_ENTRADA`.
"""
from __future__ import annotations

import json
import logging
import os
import re

from app.button_flow import valeria_entrada_lp as entrada_lp
from app.button_flow.engine import normalizar

logger = logging.getLogger(__name__)

ENV_ANUNCIO = "VALERIA_ENTRADA_POR_ANUNCIO"
ENV_FRASE = "VALERIA_ENTRADA_POR_FRASE"


def _mapa(nome_env: str) -> dict[str, str]:
    bruto = (os.getenv(nome_env) or "").strip()
    if not bruto:
        return {}
    try:
        dados = json.loads(bruto)
    except ValueError:
        logger.warning("[VALERIA BOTOES] %s não é JSON válido: ignorado", nome_env)
        return {}
    if not isinstance(dados, dict):
        return {}
    return {str(k).strip(): str(v).strip() for k, v in dados.items()
            if str(v).strip() in entrada_lp.ABERTURA_POR_ENTRADA}


def entrada_do_anuncio(lead: dict | None, texto: str | None) -> str | None:
    """Nó de entrada para este primeiro contato, ou None para o menu."""
    ad_id = str((lead or {}).get("meta_ad_id") or "").strip()
    if ad_id:
        no = _mapa(ENV_ANUNCIO).get(ad_id)
        if no:
            return no
    frase = _limpa(texto)
    if frase:
        # COMEÇA COM, e a chave mais longa primeiro: as frases dos anúncios terminam
        # abertas ("... pra revender. Meu negócio é") e o lead completa ou apaga o fim
        # antes de enviar, então igualdade nunca casaria. Ponha no mapa só o trecho
        # fixo ("Oi! Quero o café de vocês pra revender").
        pares = sorted(((_limpa(c), no) for c, no in _mapa(ENV_FRASE).items()),
                       key=lambda par: -len(par[0]))
        for chave, no in pares:
            if len(chave) >= MIN_CHARS_FRASE and frase.startswith(chave):
                return no
    return None


# Chave curta demais casaria com qualquer "oi": abaixo disto a frase é ignorada.
MIN_CHARS_FRASE = 12


def _limpa(texto: str | None) -> str:
    """Minúsculas, sem acento, sem pontuação e com um espaço só entre as palavras."""
    return " ".join(re.findall(r"[a-z0-9]+", normalizar(texto or "")))
