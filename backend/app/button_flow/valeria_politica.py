"""Números da política comercial que o fluxo de botões da ValerIA diz ao lead.

Um lugar só. A fonte é `Canastra-Content-Creator/produtos/POLITICA-B2B.md` (frente F1
da investigação do CRM, 30/11/2026); aqui ficam apenas os valores que entram em tela,
como marcadores (`{minimo}`, `{frete}`, `{prazo_pl}`, `{faixa_pl}`, `{lote_pl}`,
`{quando}`). Marcador sem valor some com a linha inteira (`valeria_runner._resolver`),
então valor pendente nunca vira número inventado.

Decisões do Rafael (DECISOES.md, 30/11/2026):
  5. pedido mínimo do atacado: R$ 500 em todos os canais;
  6. frete: "a partir de R$ 55, calculado pelo João conforme a região e o volume";
  7. prazo do private label: 15 dias úteis, podendo variar;
  27. horário do João: 10h às 16h, de segunda a sexta.

Private label (decisão 17): lote mínimo de 100 unidades (POLITICA-B2B.md §3). O preço
"a partir de" sai do catálogo no envio (`valeria_runner.faixa_pl_do_catalogo`); dá para
fixar os dois sem deploy por `VALERIA_POLITICA_FAIXA_PL` e `VALERIA_POLITICA_LOTE_PL`.
"""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone

PEDIDO_MINIMO = "R$ 500"
FRETE = "a partir de R$ 55, calculado pelo João conforme a região e o volume do pedido"
PRAZO_PL = "15 dias úteis"
FAIXA_PL = ""                 # vazio = menor preço de 250 g do catálogo (private label)
LOTE_PL = "100 unidades"      # POLITICA-B2B.md §3; Microlote também (Rodada 2, N27)

# Horário em que o João responde (decisão 27). Feriado não é tratado.
JOAO_ABRE = 10
JOAO_FECHA = 16
_TZ_BR = timezone(timedelta(hours=-3))


def _env(nome: str, padrao: str) -> str:
    return (os.getenv(nome) or "").strip() or padrao


def faixa_pl() -> str:
    return _env("VALERIA_POLITICA_FAIXA_PL", FAIXA_PL)


def lote_pl() -> str:
    return _env("VALERIA_POLITICA_LOTE_PL", LOTE_PL)


def joao_atende_agora(agora: datetime | None = None) -> bool:
    local = (agora or datetime.now(timezone.utc)).astimezone(_TZ_BR)
    return local.isoweekday() <= 5 and JOAO_ABRE <= local.hour < JOAO_FECHA


def quando_o_vendedor_chama(agora: datetime | None = None) -> str:
    """Frase verdadeira sobre quando o João responde, pelo horário do repasse.

    Era "ele te responde em instantes" para todo mundo: 44% dos repasses dos botões
    saíam fora do horário e a mediana até o contato era de 17,7 h (F2, achado 6).
    TEXTO PROVISÓRIO: a redação final vem da F4 e precisa do ok do Rafael.
    """
    local = (agora or datetime.now(timezone.utc)).astimezone(_TZ_BR)
    dia = local.isoweekday()          # 1 = segunda ... 7 = domingo
    if dia <= 5 and JOAO_ABRE <= local.hour < JOAO_FECHA:
        return "ele te chama em alguns minutos"
    if dia <= 5 and local.hour < JOAO_ABRE:
        return f"ele te chama hoje a partir das {JOAO_ABRE}h"
    if dia <= 4:
        return f"ele te chama amanhã a partir das {JOAO_ABRE}h"
    return f"ele te chama na segunda a partir das {JOAO_ABRE}h"


def contexto(agora: datetime | None = None) -> dict:
    """Marcadores de política para `_resolver`. Vazio = a linha do marcador é cortada."""
    return {
        "minimo": PEDIDO_MINIMO,
        "frete": FRETE,
        "prazo_pl": PRAZO_PL,
        "faixa_pl": faixa_pl(),
        "lote_pl": lote_pl(),
        "quando": quando_o_vendedor_chama(agora),
    }
