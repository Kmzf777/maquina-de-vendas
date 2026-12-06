# backend/scripts/s3a_tipo_das_vendas.py
"""S3a, decisão K5 (acerto 1): grava o tipo (kit ou pedido) nas vendas desde julho que TÊM item.

A migração 20261205_s3a cria `sales.tipo` e o gatilho dos itens passa a preencher sozinho, mas
só para venda nova ou alterada. Este acerto classifica as que já existem: `kit` se algum item
é um dos ids do kit degustação (`follow_up/kit.py`), `pedido` se há itens e nenhum é kit (mesma regra do
gatilho e de `app/leads/degustacao.tipo_da_venda`).

Fica de fora: venda sem item (as manuais: ver `s3a_lista_manuais_kit`), venda que já tem tipo e
venda corrigida pelo vendedor. Não move card, não envia mensagem, não mexe em evento.

Sem argumento é SIMULAÇÃO: conta e não grava. Precisa da migração aplicada.

    scripts/s3a/acerto.sh s3a_tipo_das_vendas                       # simulação
    scripts/s3a/acerto.sh s3a_tipo_das_vendas --aplicar             # grava (só com o ok do Rafael)
    scripts/s3a/acerto.sh s3a_tipo_das_vendas --desfazer <registro> # volta o que o lote gravou

O registro (`--saida`, posto pelo executor) guarda uma linha por venda gravada. O desfazer só
limpa a venda que continua como o lote deixou (mesmo tipo, fonte `itens`): correção posterior do
vendedor ou mudança de item não é apagada.
"""
import argparse
import json
from collections import Counter

from app.db.supabase import get_supabase
from app.leads.degustacao import tipo_da_venda

DESDE = "2026-07-01T00:00:00-03:00"


def classificar(vendas: list[dict], itens_por_venda: dict[str, list[dict]]) -> list[dict]:
    """[{id, tipo}] das vendas sem tipo que têm item. Ordem de entrada preservada."""
    lote = []
    for venda in vendas:
        if venda.get("tipo") or venda.get("tipo_fonte") == "vendedor":
            continue
        tipo = tipo_da_venda(itens_por_venda.get(venda["id"]))
        if tipo:
            lote.append({"id": venda["id"], "tipo": tipo})
    return lote


def a_desfazer(registro: list[dict], agora: dict[str, dict]) -> list[str]:
    """Ids do registro que continuam exatamente como o lote deixou."""
    return [r["id"] for r in registro
            if (agora.get(r["id"]) or {}).get("tipo") == r["tipo"]
            and (agora.get(r["id"]) or {}).get("tipo_fonte") == "itens"]


def _paginado(consulta, tamanho: int = 1000) -> list[dict]:
    linhas, inicio = [], 0
    while True:
        pagina = consulta().range(inicio, inicio + tamanho - 1).execute().data or []
        linhas.extend(pagina)
        if len(pagina) < tamanho:
            return linhas
        inicio += tamanho


def _vendas(sb, desde: str) -> list[dict]:
    return _paginado(lambda: sb.table("sales").select("id, tipo, tipo_fonte, sold_at")
                     .gte("sold_at", desde).order("sold_at").order("id"))


def _itens(sb, sale_ids: list[str]) -> dict[str, list[dict]]:
    """Itens das vendas, lidos em páginas: o PostgREST devolve no máximo 1.000 linhas por pedido
    (`.limit` maior não vence o teto), e item faltando viraria venda de kit classificada como pedido."""
    por_venda: dict[str, list[dict]] = {}
    for i in range(0, len(sale_ids), 100):
        parte = sale_ids[i:i + 100]
        for item in _paginado(lambda: sb.table("sale_items").select("sale_id, bling_product_id, id")
                              .in_("sale_id", parte).order("id")):
            por_venda.setdefault(item["sale_id"], []).append(item)
    return por_venda


def _ler_registro(caminho: str) -> list[dict]:
    with open(caminho, encoding="utf-8") as f:
        return [json.loads(linha) for linha in f if linha.strip()]


def desfazer(caminho: str, aplicar: bool) -> None:
    sb = get_supabase()
    registro = _ler_registro(caminho)
    agora: dict[str, dict] = {}
    ids = [r["id"] for r in registro]
    for i in range(0, len(ids), 100):
        for linha in (sb.table("sales").select("id, tipo, tipo_fonte")
                      .in_("id", ids[i:i + 100]).execute().data or []):
            agora[linha["id"]] = linha
    voltar = a_desfazer(registro, agora)
    print("DESFAZENDO" if aplicar else "SIMULACAO DO DESFAZER (nada foi gravado)")
    print(f"no registro: {len(registro)}; voltam a ficar sem tipo: {len(voltar)}; "
          f"mantidas (mudaram depois do lote): {len(registro) - len(voltar)}")
    if aplicar:
        for i in range(0, len(voltar), 100):
            (sb.table("sales").update({"tipo": None, "tipo_fonte": None})
             .in_("id", voltar[i:i + 100]).eq("tipo_fonte", "itens").execute())


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--aplicar", action="store_true")
    ap.add_argument("--desde", default=DESDE)
    ap.add_argument("--saida", help="arquivo .jsonl do registro (uma linha por venda gravada)")
    ap.add_argument("--desfazer", metavar="REGISTRO")
    args = ap.parse_args()
    if args.desfazer:
        desfazer(args.desfazer, args.aplicar)
        return

    sb = get_supabase()
    vendas = _vendas(sb, args.desde)
    sem_tipo = [v for v in vendas if not v.get("tipo")]
    lote = classificar(vendas, _itens(sb, [v["id"] for v in sem_tipo]))
    conta = Counter(x["tipo"] for x in lote)
    print("APLICANDO" if args.aplicar else "SIMULACAO (nada foi gravado)")
    print(f"vendas desde {args.desde[:10]}: {len(vendas)}; sem tipo: {len(sem_tipo)}; "
          f"a gravar: {len(lote)} (kit {conta['kit']}, pedido {conta['pedido']}); "
          f"sem item, ficam sem tipo: {len(sem_tipo) - len(lote)}")
    if not args.aplicar:
        return
    saida = open(args.saida, "a", encoding="utf-8") if args.saida else None
    try:
        for tipo in ("kit", "pedido"):
            ids = [x["id"] for x in lote if x["tipo"] == tipo]
            for i in range(0, len(ids), 100):
                parte = ids[i:i + 100]
                # `is_("tipo", "null")`: nunca passa por cima de tipo gravado no meio do caminho.
                feitas = (sb.table("sales").update({"tipo": tipo, "tipo_fonte": "itens"})
                          .in_("id", parte).is_("tipo", "null").execute().data or [])
                for linha in feitas:
                    if saida:
                        saida.write(json.dumps({"id": linha["id"], "tipo": tipo}) + "\n")
    finally:
        if saida:
            saida.close()
    print("gravado. Registro para o desfazer:", args.saida or "(sem --saida: não há registro)")


if __name__ == "__main__":
    main()
