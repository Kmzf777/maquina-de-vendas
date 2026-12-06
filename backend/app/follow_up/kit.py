"""O que é "kit de degustação" (spec 2026-10-06, P6.2; refeito pela decisão KIT de 04/12/2026). PURO.

Decisão do Rafael (04/12/2026): kit é identificado SÓ pelo id do produto no Bling. Descrição
não decide. Em 06/12/2026 ele incluiu o "Kit degustação personalizado".

- conta `default`:    `16637692216` (KIT DEGUSTAÇÃO 1°) e `16658150270` (KIT DEGUSTAÇÃO 2);
- conta `secundaria`: `16697411791` (Kit Degustação 1), `16701798396` (Kit Degustação 2) e
  `16719862354` (Kit degustação personalizado).

Ficam de fora por escolha dele: `16536419853` e `9256328993` (sem venda desde julho).
Consequência conhecida: item lançado à mão no CRM, sem id de produto, nunca é kit, mesmo com
"Kit Degustação" na descrição.

A mesma lista vive em `frontend/src/components/sales/kits.ts` (um teste confere que são iguais)
e na função do banco `fn_bling_produto_e_kit` (migração da degustação, sessão S3a).

Uma pergunta só, `venda_e_kit`: a venda tem ALGUM item de kit? É ela que o follow-up do João
usa e é ela que decide o card. Decisões G1 (04/12) e E2 (05/12/2026), palavras do Rafael:
"qualquer venda que tenha um kit degustação" não fecha o card como Ganho nem abre a Reposição,
mesmo com outro produto no mesmo pedido. A venda é gravada do mesmo jeito.
"""
from __future__ import annotations

from typing import Any, Iterable, Mapping

SKUS_KIT: Mapping[str, frozenset[int]] = {
    "default": frozenset({16637692216, 16658150270}),
    "secundaria": frozenset({16697411791, 16701798396, 16719862354}),
}
SKUS_KIT_TODOS: frozenset[int] = frozenset().union(*SKUS_KIT.values())


def _sku(valor: Any) -> int | None:
    try:
        return int(str(valor).strip())
    except (TypeError, ValueError):
        return None


def item_e_kit(item: Mapping[str, Any]) -> bool:
    """Este item de venda é kit de degustação? Só o id do produto no Bling decide."""
    return _sku(item.get("bling_product_id")) in SKUS_KIT_TODOS


def venda_e_kit(itens: Iterable[Mapping[str, Any]] | None) -> bool:
    """A venda tem ALGUM item de kit? Venda sem itens não é kit."""
    return any(item_e_kit(item) for item in (itens or ()))
