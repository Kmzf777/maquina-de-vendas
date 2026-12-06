# backend/scripts/s3a_lista_manuais_kit.py
"""S3a, decisão K5 (acerto 2): lista das vendas manuais com "kit" no texto, para o João marcar.

SÓ LEITURA: não grava nada, com ou sem argumento. Venda manual antiga não tem item, então o
sistema não sabe se foi kit degustação ou pedido. O João abre cada uma no painel de vendas
(Editar) e marca o tipo; a marcação dele vira `tipo_fonte = vendedor`.

Medido em 05/12/2026: 139 vendas manuais desde julho, todas sem item; 22 com "kit" no texto.

Saída em CSV, só com id curto e primeiro nome (nada de telefone, e-mail ou sobrenome):

    scripts/s3a/acerto.sh s3a_lista_manuais_kit
    scripts/s3a/acerto.sh s3a_lista_manuais_kit --todas    # as manuais sem item, com ou sem "kit"
"""
import argparse
import csv
import sys

from app.db.supabase import get_supabase

DESDE = "2026-07-01T00:00:00-03:00"
COLUNAS = ("venda", "lead", "primeiro_nome", "data", "valor", "produto", "observacao",
           "vendedor", "tipo")


def tem_kit_no_texto(venda: dict) -> bool:
    texto = f"{venda.get('product') or ''} {venda.get('notes') or ''}".lower()
    return "kit" in texto


def _primeiro_nome(nome: str | None) -> str:
    partes = (nome or "").split()
    return partes[0] if partes else ""


def linha(venda: dict, lead: dict | None) -> dict:
    return {
        "venda": str(venda.get("id") or "")[:8],
        "lead": str(venda.get("lead_id") or "")[:8],
        "primeiro_nome": _primeiro_nome((lead or {}).get("name")),
        "data": str(venda.get("sold_at") or "")[:10],
        "valor": venda.get("value"),
        "produto": venda.get("product") or "",
        "observacao": venda.get("notes") or "",
        "vendedor": venda.get("sold_by") or "",
        "tipo": venda.get("tipo") or "",
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--desde", default=DESDE)
    ap.add_argument("--todas", action="store_true")
    args = ap.parse_args()

    sb = get_supabase()
    vendas = (sb.table("sales").select("*").eq("origin", "manual").gte("sold_at", args.desde)
              .order("sold_at").limit(5000).execute().data or [])
    ids = [v["id"] for v in vendas]
    com_item: set[str] = set()
    for i in range(0, len(ids), 100):
        com_item |= {x["sale_id"] for x in (sb.table("sale_items").select("sale_id")
                                            .in_("sale_id", ids[i:i + 100]).execute().data or [])}
    sem_item = [v for v in vendas if v["id"] not in com_item]
    escolhidas = sem_item if args.todas else [v for v in sem_item if tem_kit_no_texto(v)]

    leads: dict[str, dict] = {}
    lead_ids = sorted({v["lead_id"] for v in escolhidas})
    for i in range(0, len(lead_ids), 100):
        for lead in (sb.table("leads").select("id, name")
                     .in_("id", lead_ids[i:i + 100]).execute().data or []):
            leads[lead["id"]] = lead

    print(f"# SO LEITURA. manuais desde {args.desde[:10]}: {len(vendas)}; sem item: {len(sem_item)}; "
          f"na lista: {len(escolhidas)}", file=sys.stderr)
    saida = csv.DictWriter(sys.stdout, fieldnames=COLUNAS, lineterminator="\n")
    saida.writeheader()
    for venda in escolhidas:
        saida.writerow(linha(venda, leads.get(venda["lead_id"])))


if __name__ == "__main__":
    main()
