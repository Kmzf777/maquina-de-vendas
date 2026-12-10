# backend/scripts/f8_fechar_cards_de_quem_comprou.py
"""F8, decisão 44 (correção do acumulado): card ABERTO de prospecção cujo lead já comprou
vai para "Fechado Ganho", com o valor da venda, e a venda passa a apontar para ele.

Medido em 30/11/2026: 70 cards abertos (João - Atacado / Private Label e 1 na Valéria) são de
leads com venda válida; em 65 a venda é posterior à criação do card, e em 57 há venda ainda
sem card (`sales.deal_id` nulo). São esses 57 que este script fecha: para cada lead, a venda
válida MAIS RECENTE sem card, posterior à criação do card. Os outros ficam para olho humano
(a venda é anterior ao card: pode ser cliente antigo em nova negociação).

Venda que tenha kit degustação não conta (decisões G1 e E2 do Rafael, 04 e 05/12/2026:
"qualquer venda que tenha um kit degustação"). Se o lead tem uma venda com kit e outra sem, o
card fecha pela venda sem kit.

Usa a mesma função do caminho ao vivo (`card_comercial.fechar_card_por_venda`): mesma escolha
de card, mesmo valor, mesma idempotência. Nenhuma mensagem sai e a Reposição NÃO é aberta
aqui (o webhook só abre para venda de até 7 dias; estas são antigas).

Sem argumento é SIMULAÇÃO: lista o que faria e não grava. A lista impressa traz o card e a
venda de cada lead: guarde-a, é com ela que se desfaz (a etapa anterior de cada card fica em
`lead_events.metadata.de_key`).

Onde roda: a imagem da API NÃO leva esta pasta. Na VPS, pelo executor, que guarda a saída:

    scripts/f8/acerto.sh f8_fechar_cards_de_quem_comprou            # simulação
    scripts/f8/acerto.sh f8_fechar_cards_de_quem_comprou --aplicar  # grava (só com o ok do Rafael)
"""
import json
import sys

from app.db.supabase import get_supabase
from app.follow_up.kit import venda_e_kit
from app.leads import card_comercial as cc


PAGINA = 1000   # teto do PostgREST em produção (PGRST_DB_MAX_ROWS): peça o que pedir, vêm 1.000
BLOCO = 100     # ids por `.in_()`: mantém a URL curta


def _todas(consulta_de) -> list[dict]:
    """Todas as linhas de uma consulta, página a página. `consulta_de` monta a consulta do zero
    (com `.order(...)` estável) a cada página.

    Achado em produção em 06/12/2026: a leitura dos cards abertos era uma consulta só, com
    `.limit(5000)`. A API do banco corta em 1.000 linhas; com 2.365 cards abertos o script
    enxergava menos da metade e a simulação achou 4 cards em vez de 28."""
    linhas: list[dict] = []
    inicio = 0
    while True:
        pagina = consulta_de().range(inicio, inicio + PAGINA - 1).execute().data or []
        linhas.extend(pagina)
        if len(pagina) < PAGINA:
            return linhas
        inicio += PAGINA


def _vendas_com_kit(sb, sale_ids: list[str]) -> set[str]:
    """Das vendas dadas, as que têm ALGUM item de kit degustação (lê `sale_items`)."""
    if not sale_ids:
        return set()
    itens: list[dict] = []
    for i in range(0, len(sale_ids), BLOCO):
        bloco = sale_ids[i:i + BLOCO]
        itens += _todas(lambda: sb.table("sale_items").select("id, sale_id, bling_product_id")
                        .in_("sale_id", bloco).order("id"))
    por_venda: dict[str, list[dict]] = {}
    for item in itens:
        por_venda.setdefault(item["sale_id"], []).append(item)
    return {sale_id for sale_id in sale_ids if venda_e_kit(por_venda.get(sale_id))}


def candidatos() -> list[dict]:
    """[{lead_id, deal_id, sale_id, valor}] — um por lead."""
    sb = get_supabase()
    etapas = {e["id"]: e.get("key") for e in
              (sb.table("pipeline_stages").select("id, key")
               .in_("pipeline_id", list(cc.FUNIS_PROSPECCAO)).execute().data or [])}
    cards = _todas(lambda: sb.table("deals")
                   .select("id, lead_id, pipeline_id, stage_id, closed_at, created_at")
                   .in_("pipeline_id", list(cc.FUNIS_PROSPECCAO)).is_("closed_at", "null")
                   .order("id"))
    por_lead: dict[str, list[dict]] = {}
    for c in cards:
        c["etapa_key"] = etapas.get(c.get("stage_id"))
        if cc.card_esta_aberto(c):
            por_lead.setdefault(c["lead_id"], []).append(c)

    saida = []
    lead_ids = sorted(por_lead)
    for i in range(0, len(lead_ids), BLOCO):
        bloco = lead_ids[i:i + BLOCO]
        vendas = _todas(lambda: sb.table("sales")
                        .select("id, lead_id, deal_id, value, status, sold_at")
                        .in_("lead_id", bloco).is_("deal_id", "null")
                        .neq("status", "cancelada").order("id"))
        de_kit = _vendas_com_kit(sb, [v["id"] for v in vendas])
        por_lead_venda: dict[str, list[dict]] = {}
        for v in vendas:
            if v["id"] in de_kit:
                continue        # G1 e E2: venda com kit não fecha card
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


def _exceto(argv: list[str]) -> set[str]:
    """Ids de venda de `--exceto a,b,c` (ou `--exceto=a,b,c`)."""
    for n, arg in enumerate(argv):
        if arg == "--exceto" and n + 1 < len(argv):
            return {x.strip() for x in argv[n + 1].split(",") if x.strip()}
        if arg.startswith("--exceto="):
            return {x.strip() for x in arg.split("=", 1)[1].split(",") if x.strip()}
    return set()


def main() -> None:
    aplicar = "--aplicar" in sys.argv[1:]
    exceto = _exceto(sys.argv[1:])
    todos = candidatos()
    # `--exceto <ids de venda>`: vendas que ficam para olho humano (kit que os quatro ids não
    # reconhecem, venda de R$ 0). Id que não está na lista é erro de digitação: para tudo.
    desconhecidos = exceto - {x["sale_id"] for x in todos}
    if desconhecidos:
        raise SystemExit(f"--exceto com venda fora da lista: {sorted(desconhecidos)}. Nada foi feito.")
    lote = [x for x in todos if x["sale_id"] not in exceto]
    print("APLICANDO" if aplicar else "SIMULACAO (nada foi gravado)")
    print(f"cards a fechar como Ganho: {len(lote)}; valor somado: R$ {sum(x['valor'] for x in lote):.2f}")
    if exceto:
        print(f"deixadas de fora por --exceto: {len(exceto)}")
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
