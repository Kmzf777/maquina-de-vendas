# backend/scripts/f8_fechar_cards_de_quem_comprou.py
"""F8, decisão 44 (correção do acumulado): card ABERTO de prospecção cujo lead já comprou
vai para "Fechado Ganho", com o valor da venda, e a venda passa a apontar para ele.

Medido em 30/11/2026: 70 cards abertos (João - Atacado / Private Label e 1 na Valéria) são de
leads com venda válida; em 65 a venda é posterior à criação do card, e em 57 há venda ainda
sem card (`sales.deal_id` nulo). São esses 57 que este script fecha: para cada lead, a venda
válida MAIS RECENTE sem card, posterior à criação do card. Os outros ficam para olho humano
(a venda é anterior ao card: pode ser cliente antigo em nova negociação).

Usa a mesma função do caminho ao vivo (`card_comercial.fechar_card_por_venda`): mesma escolha
de card, mesmo valor, mesma idempotência. Nenhuma mensagem sai e a Reposição NÃO é aberta
aqui (o webhook só abre para venda de até 7 dias; estas são antigas).

Sem argumento é SIMULAÇÃO: lista o que faria e não grava.

    python -m scripts.f8_fechar_cards_de_quem_comprou            # simulação
    python -m scripts.f8_fechar_cards_de_quem_comprou --aplicar  # grava (só com o ok do Rafael)
"""
import json
import sys

from app.db.supabase import get_supabase
from app.leads import card_comercial as cc


def candidatos() -> list[dict]:
    """[{lead_id, deal_id, sale_id, valor}] — um por lead."""
    sb = get_supabase()
    etapas = {e["id"]: e.get("key") for e in
              (sb.table("pipeline_stages").select("id, key")
               .in_("pipeline_id", list(cc.FUNIS_PROSPECCAO)).execute().data or [])}
    cards = (sb.table("deals").select("id, lead_id, pipeline_id, stage_id, closed_at, created_at")
             .in_("pipeline_id", list(cc.FUNIS_PROSPECCAO)).is_("closed_at", "null")
             .limit(5000).execute().data or [])
    por_lead: dict[str, list[dict]] = {}
    for c in cards:
        c["etapa_key"] = etapas.get(c.get("stage_id"))
        if cc.card_esta_aberto(c):
            por_lead.setdefault(c["lead_id"], []).append(c)

    saida = []
    lead_ids = sorted(por_lead)
    for i in range(0, len(lead_ids), 100):
        vendas = (sb.table("sales").select("id, lead_id, deal_id, value, status, sold_at")
                  .in_("lead_id", lead_ids[i:i + 100]).is_("deal_id", "null")
                  .neq("status", "cancelada").execute().data or [])
        por_lead_venda: dict[str, list[dict]] = {}
        for v in vendas:
            por_lead_venda.setdefault(v["lead_id"], []).append(v)
        for lead_id, vs in por_lead_venda.items():
            card = cc.escolher_card_aberto(por_lead[lead_id], cc.FUNIS_PROSPECCAO)
            depois = [v for v in vs if str(v.get("sold_at") or "") >= str(card.get("created_at") or "")]
            if not depois:
                continue
            venda = max(depois, key=lambda v: str(v.get("sold_at") or ""))
            saida.append({"lead_id": lead_id, "deal_id": card["id"], "sale_id": venda["id"],
                          "valor": float(venda.get("value") or 0)})
    return saida


def main() -> None:
    aplicar = "--aplicar" in sys.argv[1:]
    lote = candidatos()
    print("APLICANDO" if aplicar else "SIMULACAO (nada foi gravado)")
    print(f"cards a fechar como Ganho: {len(lote)}; valor somado: R$ {sum(x['valor'] for x in lote):.2f}")
    resultados = []
    for item in lote:
        if aplicar:
            r = cc.fechar_card_por_venda(item["sale_id"])
            resultados.append({**item, **r})
        else:
            resultados.append(item)
    print(json.dumps(resultados, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
