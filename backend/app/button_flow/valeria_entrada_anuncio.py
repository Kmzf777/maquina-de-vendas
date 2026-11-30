"""Pular o menu quando o anúncio já disse o ramo (decisão 18, 30/11/2026).

Irmão de `valeria_entrada_lp`: lá a `origem` do formulário escolhe a tela de entrada;
aqui quem escolhe é o anúncio de clique-para-WhatsApp (`leads.meta_ad_id`, gravado pelo
webhook a partir do `referral.source_id`) ou a frase pronta que o anúncio põe na
primeira mensagem.

Os dois mapas vêm do ambiente, em JSON, e nascem VAZIOS: sem eles nada muda e todo lead
de anúncio continua entrando pelo menu (N0). Quem preenche é quem sabe quais anúncios
estão no ar (Tati, frente F6):

  VALERIA_ENTRADA_POR_ANUNCIO = {"120212345678901234": "N1", "120298765432109876": "P1"}
  VALERIA_ENTRADA_POR_FRASE   = {"olá! quero saber do café no atacado": "N1"}

Só `N1` (atacado) e `P1` (marca própria) são aceitos: são as duas telas que têm
abertura própria em `valeria_entrada_lp.ABERTURA_POR_ENTRADA`.
"""
from __future__ import annotations

import json
import logging
import os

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
    frase = normalizar(texto or "").strip(" .!")
    if frase:
        for chave, no in _mapa(ENV_FRASE).items():
            if normalizar(chave).strip(" .!") == frase:
                return no
    return None
