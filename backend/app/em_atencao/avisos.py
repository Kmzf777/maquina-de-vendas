"""Avisos do pop-up "foram para Em atenção" (S16b; H79, resposta 13 A).

Uma linha em `avisos_em_atencao` por cliente, origem e episódio (o dia do último pedido): o mesmo
cliente só volta a gerar aviso depois de comprar de novo e parar de novo. Quem lê é a tela
(`frontend/src/lib/aviso-em-atencao.ts`); quem viu fica em `avisos_em_atencao_vistos`.

Contrato com a régua (S3b): depois de mover o card para "Em atenção", chamar
`registrar_aviso_em_atencao(sb, lead_id, deal_id, "regua", episodio=<último pedido>)`.
"""
from __future__ import annotations

from typing import Any

ORIGENS = frozenset({"regua", "alerta"})


def registrar_aviso_em_atencao(
    sb: Any,
    lead_id: str,
    deal_id: str | None,
    origem: str,
    *,
    episodio: str,
    precisa_card: bool = False,
    contexto: dict | None = None,
) -> None:
    """Grava o aviso; repetir não duplica (conflito em lead_id, origem e episódio é ignorado)."""
    if origem not in ORIGENS:
        raise ValueError(f"origem inválida: {origem!r}")
    sb.table("avisos_em_atencao").upsert(
        {
            "lead_id": lead_id,
            "deal_id": deal_id,
            "origem": origem,
            "episodio": episodio,
            "precisa_card": precisa_card,
            "contexto": contexto or {},
        },
        on_conflict="lead_id,origem,episodio",
        ignore_duplicates=True,
    ).execute()
