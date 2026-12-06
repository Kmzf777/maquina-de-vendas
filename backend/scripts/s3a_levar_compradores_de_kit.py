# backend/scripts/s3a_levar_compradores_de_kit.py
"""S3a, decisões K7 e E17 (acerto 3): leva ao funil "João - Degustação" quem só comprou kit.

Quem entra no lote: lead com venda VÁLIDA de kit desde julho, sem nenhum pedido válido (venda
sem kit) e sem venda válida sem tipo (manual sem item: esses esperam a conferência, K7).
Medido em 05/12/2026: 30 leads (13 private label, 12 sem segmento, 4 atacado, 1 exportação).

O que acontece com cada um, pela MESMA função do caminho ao vivo (`degustacao.apos_venda`):
- card aberto em João - Atacado / Private Label, na Valéria ou em Reposição ("Cliente Ativo"
  de quem só comprou kit, E17): o MESMO card vai para "Kit enviado";
- sem card aberto nesses funis: nasce um em "Kit enviado";
- segmento do card: o do lead; senão o do funil de onde veio; senão o ramo dos botões; senão
  "a definir". Segmento inferido também é gravado no lead que estava sem nenhum.
Nenhuma mensagem sai. O pós-kit é da cadência, que está desligada.

Sem argumento é SIMULAÇÃO: imprime a lista (id curto e primeiro nome) e não grava.
Precisa da migração aplicada (funil criado) e, antes, do acerto 1 OU nada: o tipo é lido de
`sales.tipo` e, na falta, calculado pelos itens.

    scripts/s3a/acerto.sh s3a_levar_compradores_de_kit                       # simulação
    scripts/s3a/acerto.sh s3a_levar_compradores_de_kit --aplicar             # grava (ok do Rafael)
    scripts/s3a/acerto.sh s3a_levar_compradores_de_kit --desfazer <registro> # simula o desfazer
    scripts/s3a/acerto.sh s3a_levar_compradores_de_kit --desfazer <registro> --aplicar

O registro (`--saida`, posto pelo executor) guarda, por lead, o card e onde ele estava. O
desfazer devolve o card movido ao funil, etapa e relógio de antes, e apaga o card criado, mas
SÓ se o card ainda estiver aberto em "Kit enviado": card que o João já andou não é tocado.

SOBRA EM REPOSIÇÃO (medido em 05 e 06/12/2026): 9 dos 30 têm DOIS cards abertos, um no funil do
João e um em Reposição / "Cliente Ativo". Nenhum dos 9 comprou depois do kit. O do João é o que
vai para "Kit enviado"; o de Reposição nasceu sozinho no dia do kit, pela regra antiga, e nunca
foi usado. Decisão E33 do Rafael ("6 A", 06/12/2026): APAGAR, com registro e desfazer. É o padrão
deste acerto; `--sobra manter` desliga. Só é apagada a sobra que está como nasceu (aberta em
"Cliente Ativo", sem valor, sem venda nem orçamento apontando para ela). A linha inteira do card
vai para o registro e o desfazer recria. Na simulação nada é apagado: a lista mostra o que seria.
"""
import argparse
import json

from app.db.supabase import get_supabase
from app.leads import degustacao as dg

DESDE = "2026-07-01T00:00:00-03:00"
_REPOSICAO = (dg.PIPELINE_JOAO_REPOSICAO_ATACADO, dg.PIPELINE_JOAO_REPOSICAO_PL)
MODOS_DA_SOBRA = ("apagar", "manter")


def _valida(venda: dict) -> bool:
    return venda.get("status") != "cancelada"


def selecionar(vendas: list[dict], desde: str = DESDE) -> list[dict]:
    """[{lead_id, sale_id, sold_at}]: um por lead que só comprou kit; a venda é o kit mais recente."""
    por_lead: dict[str, list[dict]] = {}
    for venda in vendas:
        if _valida(venda):
            por_lead.setdefault(venda["lead_id"], []).append(venda)
    saida = []
    for lead_id in sorted(por_lead):
        do_lead = por_lead[lead_id]
        if any(v.get("tipo") != dg.TIPO_KIT for v in do_lead):
            continue            # tem pedido, ou venda sem tipo (espera a conferência)
        recentes = [v for v in do_lead if str(v.get("sold_at") or "")[:10] >= desde[:10]]
        if not recentes:
            continue
        kit = max(recentes, key=lambda v: str(v.get("sold_at") or ""))
        saida.append({"lead_id": lead_id, "sale_id": kit["id"], "sold_at": kit.get("sold_at")})
    return saida


def _primeiro_nome(nome: str | None) -> str:
    partes = (nome or "").split()
    return partes[0] if partes else ""


def plano(lead: dict, cards: list[dict], ramo: str | None) -> dict:
    """O que o acerto fará com o lead, sem gravar. Mesma decisão de `degustacao._entrar`."""
    card = dg.card_para_mover(cards)
    # Card aberto de Reposição que NÃO é o movido: "cliente ativo" falso que fica para trás.
    # O acerto só aponta; não fecha nem apaga (decisão pendente do Rafael).
    sobra = [c["id"] for c in cards
             if c.get("pipeline_id") in _REPOSICAO and dg.card_esta_aberto(c)
             and c["id"] != (card or {}).get("id")]
    base = {"lead_id": lead.get("id"), "primeiro_nome": _primeiro_nome(lead.get("name")),
            "sobra_em_reposicao": sobra}
    na_degustacao = dg.card_aberto_na_degustacao(cards)
    if na_degustacao:
        return {**base, "acao": "ja_na_degustacao", "deal_id": na_degustacao["id"],
                "segmento": None, "antes": None, "grava_segmento_no_lead": False}
    segmento = (dg.segmento_inferido(lead, (card or {}).get("pipeline_id"), None)
                or dg.segmento_inferido(lead, None, ramo))
    grava = bool(segmento) and not (lead.get("segmento") or "").strip()
    if card:
        antes = {k: card.get(k) for k in ("pipeline_id", "stage_id", "category", "entered_stage_at")}
        return {**base, "acao": "mover", "deal_id": card["id"], "segmento": segmento,
                "antes": antes, "grava_segmento_no_lead": grava}
    return {**base, "acao": "criar", "deal_id": None, "segmento": segmento, "antes": None,
            "grava_segmento_no_lead": grava}


def modo_da_sobra(argv: list[str]) -> str:
    """`apagar` (padrão, decisão E33 do Rafael) ou `manter`, só quando pedido com `--sobra manter`."""
    if "--sobra" in argv:
        valor = argv[argv.index("--sobra") + 1] if argv.index("--sobra") + 1 < len(argv) else ""
        if valor in MODOS_DA_SOBRA:
            return valor
    return "apagar"


def sobra_apagavel(card: dict, *, vendas_ligadas: int, orcamentos_ligados: int) -> bool:
    """A sobra só é apagada se estiver como nasceu: aberta em Reposição / "Cliente Ativo", sem
    valor e sem venda nem orçamento apontando para ela. Qualquer sinal de uso: fica."""
    return (card.get("pipeline_id") in _REPOSICAO and card.get("etapa_key") == "novo"
            and not card.get("closed_at") and not float(card.get("value") or 0)
            and vendas_ligadas == 0 and orcamentos_ligados == 0)


def passo_de_desfazer_sobra(linha: dict, existe: bool) -> dict:
    """Recria o card apagado (a linha inteira foi guardada no registro), se ele não existir."""
    if existe:
        return {"acao": "manter", "linha": None}
    return {"acao": "recriar", "linha": linha}


def passo_de_desfazer(reg: dict, agora: dict | None, segmento_do_lead: str | None) -> dict:
    """`devolver` (card movido), `apagar` (card criado) ou `manter` (o João já andou o card)."""
    intacto = bool(agora) and agora.get("pipeline_id") == dg.PIPELINE_DEGUSTACAO \
        and agora.get("etapa_key") == dg.ETAPA_KIT_ENVIADO and not agora.get("closed_at")
    limpar = bool(reg.get("grava_segmento_no_lead")) and segmento_do_lead == reg.get("segmento")
    if not intacto or reg.get("acao") not in ("mover", "criar"):
        return {"acao": "manter", "deal_id": reg.get("deal_id"), "campos": None,
                "limpar_segmento_do_lead": False}
    if reg["acao"] == "mover":
        return {"acao": "devolver", "deal_id": reg["deal_id"], "campos": reg["antes"],
                "limpar_segmento_do_lead": limpar}
    return {"acao": "apagar", "deal_id": reg["deal_id"], "campos": None,
            "limpar_segmento_do_lead": limpar}


# ── banco ────────────────────────────────────────────────────────────────────────────
def _leads_com_venda_recente(sb) -> list[str]:
    """Leads com alguma venda desde julho. Lido em páginas (teto de 1.000 linhas do PostgREST)."""
    from scripts.s3a_tipo_das_vendas import _paginado
    recentes = _paginado(lambda: sb.table("sales").select("id, lead_id").gte("sold_at", DESDE)
                         .order("id"))
    return sorted({v["lead_id"] for v in recentes if v.get("lead_id")})


def _vendas_com_tipo(sb) -> list[dict]:
    """Todas as vendas dos leads que têm ALGUMA venda desde julho, com `tipo` resolvido."""
    from scripts.s3a_tipo_das_vendas import _itens, _paginado
    lead_ids = _leads_com_venda_recente(sb)
    vendas: list[dict] = []
    for i in range(0, len(lead_ids), 50):
        parte = lead_ids[i:i + 50]
        vendas.extend(_paginado(lambda: sb.table("sales").select("*").in_("lead_id", parte).order("id")))
    faltam = [v["id"] for v in vendas if v.get("tipo") not in (dg.TIPO_KIT, dg.TIPO_PEDIDO)]
    itens = _itens(sb, faltam)
    return [v if v.get("tipo") in (dg.TIPO_KIT, dg.TIPO_PEDIDO)
            else {**v, "tipo": dg.tipo_da_venda(itens.get(v["id"]))} for v in vendas]


def _cards(lead_id: str) -> list[dict]:
    sb = get_supabase()
    cards = dg._cards_do_lead(lead_id)
    relogio = {c["id"]: c.get("entered_stage_at") for c in
               (sb.table("deals").select("id, entered_stage_at").eq("lead_id", lead_id)
                .limit(200).execute().data or [])}
    return [{**c, "entered_stage_at": relogio.get(c["id"])} for c in cards]


def _lead(sb, lead_id: str) -> dict:
    res = sb.table("leads").select("id, name, segmento, stage").eq("id", lead_id).limit(1).execute().data
    return res[0] if res else {"id": lead_id}


def _apagar_sobras(sb, lead_id: str, sobra_ids: list[str], aplicar: bool) -> list[dict]:
    """Apaga as sobras apagáveis e devolve as LINHAS INTEIRAS apagadas (para o desfazer)."""
    apagadas = []
    cards = {c["id"]: c for c in dg._cards_do_lead(lead_id)}
    for deal_id in sobra_ids:
        vendas = len(sb.table("sales").select("id").eq("deal_id", deal_id).limit(1).execute().data or [])
        orcs = len(sb.table("quotes").select("id").eq("deal_id", deal_id).limit(1).execute().data or [])
        if not sobra_apagavel(cards.get(deal_id) or {}, vendas_ligadas=vendas, orcamentos_ligados=orcs):
            continue
        linha = (sb.table("deals").select("*").eq("id", deal_id).limit(1).execute().data or [None])[0]
        if not linha:
            continue
        if aplicar:
            sb.table("deals").delete().eq("id", deal_id).execute()
        apagadas.append(linha)
    return apagadas


def desfazer(caminho: str, aplicar: bool) -> None:
    sb = get_supabase()
    with open(caminho, encoding="utf-8") as f:
        registro = [json.loads(linha) for linha in f if linha.strip()]
    print("DESFAZENDO" if aplicar else "SIMULACAO DO DESFAZER (nada foi gravado)")
    for reg in registro:
        for linha in reg.get("sobras_apagadas") or []:
            existe = bool(sb.table("deals").select("id").eq("id", linha["id"]).limit(1).execute().data)
            passo_sobra = passo_de_desfazer_sobra(linha, existe)
            print(json.dumps({"lead": reg["lead_id"][:8], "sobra": linha["id"][:8],
                              "acao": passo_sobra["acao"]}, ensure_ascii=False))
            if aplicar and passo_sobra["acao"] == "recriar":
                sb.table("deals").insert(passo_sobra["linha"]).execute()
        agora = None
        if reg.get("deal_id"):
            agora = next((c for c in dg._cards_do_lead(reg["lead_id"]) if c["id"] == reg["deal_id"]), None)
        passo = passo_de_desfazer(reg, agora, _lead(sb, reg["lead_id"]).get("segmento"))
        print(json.dumps({"lead": reg["lead_id"][:8], **{k: passo[k] for k in ("acao", "deal_id")},
                          "limpar_segmento_do_lead": passo["limpar_segmento_do_lead"]}, ensure_ascii=False))
        if not aplicar:
            continue
        if passo["acao"] == "devolver":
            sb.table("deals").update(passo["campos"]).eq("id", passo["deal_id"]).execute()
        elif passo["acao"] == "apagar":
            sb.table("deals").delete().eq("id", passo["deal_id"]).execute()
        if passo["limpar_segmento_do_lead"]:
            (sb.table("leads").update({"segmento": None}).eq("id", reg["lead_id"])
             .eq("segmento", reg["segmento"]).execute())


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--aplicar", action="store_true")
    ap.add_argument("--saida", help="arquivo .jsonl do registro (uma linha por lead)")
    ap.add_argument("--desfazer", metavar="REGISTRO")
    ap.add_argument("--sobra", choices=MODOS_DA_SOBRA, default="apagar",
                    help="o que fazer com o card de Reposição que sobra (padrão: apagar, E33)")
    args = ap.parse_args()
    if args.desfazer:
        desfazer(args.desfazer, args.aplicar)
        return

    sb = get_supabase()
    if not dg._etapa_id(dg.PIPELINE_DEGUSTACAO, dg.ETAPA_KIT_ENVIADO):
        print("AVISO: o funil João - Degustação ainda não existe (migração 20261205_s3a). "
              "A simulação segue; --aplicar não gravaria nada.")
    lote = selecionar(_vendas_com_tipo(sb))
    print("APLICANDO" if args.aplicar else "SIMULACAO (nada foi gravado)")
    print(f"leads que só compraram kit desde {DESDE[:10]}: {len(lote)}")
    saida = open(args.saida, "a", encoding="utf-8") if (args.aplicar and args.saida) else None
    try:
        for item in lote:
            lead = _lead(sb, item["lead_id"])
            p = plano(lead, _cards(item["lead_id"]), dg._ramo_dos_botoes(item["lead_id"]))
            p["sale_id"] = item["sale_id"]
            if args.sobra == "apagar" and p["sobra_em_reposicao"] and p["acao"] in ("mover", "criar"):
                # Na simulação nada é apagado: a lista mostra o que SERIA apagado.
                p["sobras_apagadas"] = _apagar_sobras(sb, item["lead_id"], p["sobra_em_reposicao"],
                                                      args.aplicar)
            if args.aplicar and p["acao"] in ("mover", "criar"):
                r = dg.apos_venda(item["sale_id"])
                p["resultado"] = r["acao"]
                p["deal_id"] = r.get("deal_id") or p["deal_id"]
                if saida:
                    saida.write(json.dumps(p, ensure_ascii=False) + "\n")
            print(json.dumps({"lead": item["lead_id"][:8], "nome": p["primeiro_nome"],
                              "acao": p["acao"], "card": (p["deal_id"] or "")[:8],
                              "segmento": p["segmento"] or "a definir",
                              "kit_em": str(item["sold_at"])[:10],
                              "sobra_em_reposicao": [d[:8] for d in p["sobra_em_reposicao"]],
                              "sobra_apagada": [d["id"][:8] for d in p.get("sobras_apagadas", [])],
                              **({"resultado": p["resultado"]} if "resultado" in p else {})},
                             ensure_ascii=False))
    finally:
        if saida:
            saida.close()


if __name__ == "__main__":
    main()
