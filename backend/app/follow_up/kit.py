"""O que é "kit de degustação" (spec 2026-10-06, P6.2; refeito pela decisão KIT de 04/12/2026). PURO.

Decisão do Rafael (04/12/2026): kit é identificado SÓ pelo id do produto no Bling, e só por
estes quatro. Descrição não decide.

- conta `default`:    `16637692216` (KIT DEGUSTAÇÃO 1°) e `16658150270` (KIT DEGUSTAÇÃO 2);
- conta `secundaria`: `16697411791` (Kit Degustação 1) e `16701798396` (Kit Degustação 2).

Ficam de fora por escolha dele: `16536419853` e `9256328993` (sem venda desde julho) e
`16719862354` ("personalizado"). Consequência conhecida: item lançado à mão no CRM, sem id de
produto, nunca é kit, mesmo com "Kit Degustação" na descrição.

Duas perguntas diferentes:
- `venda_e_kit`: a venda tem ALGUM item de kit (é o que o follow-up do João pergunta);
- `venda_so_de_kit`: a venda é SÓ de kit. É a que decide o card (decisão G1): venda só de kit
  não fecha o card como Ganho nem abre a Reposição; kit junto com outro produto é pedido de
  verdade (K1: o lead sai da degustação "no primeiro pedido com item que não seja kit").
"""
from __future__ import annotations

from typing import Any, Iterable, Mapping

SKUS_KIT: Mapping[str, frozenset[int]] = {
    "default": frozenset({16637692216, 16658150270}),
    "secundaria": frozenset({16697411791, 16701798396}),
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


def venda_so_de_kit(itens: Iterable[Mapping[str, Any]] | None) -> bool:
    """TODOS os itens da venda são kit? Venda sem itens não é kit."""
    itens = list(itens or ())
    return bool(itens) and all(item_e_kit(item) for item in itens)
