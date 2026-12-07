# backend/scripts/s12_carregar_pendencias.py
"""S12: carrega as pendências do aviso de tela inteira "João, leia" (decisões H5, H27 a H31).

Cada pendência é UMA tela que o João responde com um toque (segmento de um cliente, kit ou
pedido, para onde vai um card de "Já chamado", se dois cadastros são a mesma pessoa, motivo de
um card perdido, se o cliente pediu mesmo para parar). Vão para `public.pendencias_vendedor`.

De onde vem cada tipo:
- calculado aqui, na hora: Praça da Moça (produto ou item da venda), segmento diferente do
  funil de Reposição, vendas sem tipo desde julho, cards Perdido sem motivo;
- lista fechada em `s12_entrada.json` (ids curtos, sem nome): sobra da H4, marca própria,
  "pediu para parar", vendas sem par no Bling e as duas de junho, "Já chamado" que falaram há
  pouco, faixa 3 da fusão.

SIMULAÇÃO por padrão: lê e lista, não grava nada. `--aplicar` insere (só com o ok do Rafael para
este passo, depois de ele ver a simulação). Rodar duas vezes não duplica (único por tipo + alvo).
Desfazer: `--desfazer <lote> [--aplicar]` apaga só as pendências daquele lote ainda abertas.

Na VPS, da raiz do repositório, como os outros acertos (a imagem não leva `backend/scripts`):

    scripts/s12/acerto.sh s12_carregar_pendencias                      # simulação
    scripts/s12/acerto.sh s12_carregar_pendencias --aplicar            # grava
    scripts/s12/acerto.sh s12_carregar_pendencias --desfazer s12-AAAAMMDD-HHMMSS [--aplicar]

Saída: JSON por linha, só com id curto e primeiro nome (nada de telefone, e-mail ou sobrenome).
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DESDE = datetime(2026, 7, 1, 3, 0, tzinfo=timezone.utc)  # 01/07/2026 00h em São Paulo
TIPOS = ("segmento", "confirma_optout", "venda", "ja_chamado", "mesma_pessoa", "motivo_perda")
FUNIL_SEGMENTO = {"João - Reposição Atacado": "atacado", "João - Reposição Private Label": "private_label"}
SUGESTAO_H4 = {"atacado": "atacado", "private label": "private_label", "consumo": "consumo"}
NOME_SEGMENTO = {"atacado": "atacado", "private_label": "private label", "consumo": "consumo",
                 "exportacao": "exportação"}
ENTRADA_PADRAO = Path(__file__).with_name("s12_entrada.json")


# ── utilidades puras ─────────────────────────────────────────────────────────────────
def _quando(valor: Any) -> datetime | None:
    if not valor:
        return None
    try:
        d = datetime.fromisoformat(str(valor).replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _dia(valor: Any) -> str:
    d = _quando(valor)
    return d.astimezone(timezone.utc).strftime("%d/%m") if d else "?"


def _reais(valor: float) -> str:
    inteiro = f"{round(valor):,}".replace(",", ".")
    return f"R$ {inteiro}"


def primeiro_nome(nome: Any) -> str:
    partes = str(nome or "").split()
    return partes[0] if partes else "Cliente"


def _valida(v: dict) -> bool:
    return (v.get("status") or "") != "cancelada"


def _tem_praca(texto: Any) -> bool:
    t = str(texto or "").lower()
    return "praça da moça" in t or "praca da moca" in t


def escolher_vendedor(vendedores: list[dict]) -> str:
    """O João: único vendedor ativo, que atende no CRM e recebe atacado."""
    cand = [v for v in vendedores if v.get("ativo") and v.get("atende_no_crm")
            and "atacado" in (v.get("segmentos") or [])]
    if len(cand) != 1:
        raise SystemExit(f"esperava 1 vendedor de atacado no CRM, achei {len(cand)}")
    return cand[0]["id"]


class Resolver:
    """Acha o id inteiro a partir do id curto (8 caracteres) ou do id inteiro."""

    def __init__(self, ids: list[str]):
        self.ids = ids

    def __call__(self, curto: str, avisos: list[str], o_que: str) -> str | None:
        curto = (curto or "").strip().lower()
        achados = [i for i in self.ids if i.lower() == curto] or [i for i in self.ids if i.lower().startswith(curto)]
        if len(achados) == 1:
            return achados[0]
        avisos.append(f"{o_que} {curto}: {'não achei' if not achados else f'{len(achados)} ids começam assim'}")
        return None


# ── decisão (pura) ───────────────────────────────────────────────────────────────────
def montar(dados: dict, entrada: dict, *, lote: str, agora: str) -> dict:
    """Devolve {pendencias, contagem, avisos}. Não lê nem grava nada."""
    avisos: list[str] = []
    leads = {l["id"]: l for l in dados["leads"]}
    vendas = {v["id"]: v for v in dados["vendas"]}
    funis = {f["id"]: f["name"] for f in dados["funis"]}
    etapas = {e["id"]: e["key"] for e in dados["etapas"]}
    lead_id = Resolver(list(leads))
    venda_id = Resolver(list(vendas))
    card_id = Resolver([c["id"] for c in dados["cards"]])
    cards_por_id = {c["id"]: c for c in dados["cards"]}

    vendas_do_lead: dict[str, list[dict]] = {}
    for v in dados["vendas"]:
        if _valida(v):
            vendas_do_lead.setdefault(v["lead_id"], []).append(v)

    def desde_julho(lid: str) -> list[dict]:
        return [v for v in vendas_do_lead.get(lid, []) if (_quando(v.get("sold_at")) or DESDE) >= DESDE]

    def receita(lid: str) -> float:
        return round(sum(float(v.get("value") or 0) for v in desde_julho(lid)), 2)

    def resumo_compras(lid: str) -> list[str]:
        vs = desde_julho(lid)
        if not vs:
            return ["Nenhuma compra desde julho."]
        primeiro = min(vs, key=lambda v: str(v.get("sold_at")))
        ultimo = max(vs, key=lambda v: str(v.get("sold_at")))
        linhas = [f"{len(vs)} {'pedido' if len(vs) == 1 else 'pedidos'} desde julho "
                  f"({_dia(primeiro.get('sold_at'))} a {_dia(ultimo.get('sold_at'))}) · {_reais(receita(lid))}"]
        produto = (ultimo.get("product") or "").strip()
        if produto:
            linhas.append(f"Último: {produto[:90]}")
        return linhas

    pendencias: dict[tuple[str, str], dict] = {}

    def nova(tipo: str, lid: str, alvo: str, contexto: dict, outro: str | None = None) -> None:
        chave = (tipo, alvo)
        if chave in pendencias:
            return
        pendencias[chave] = {
            "vendedor_id": dados["vendedor_id"], "tipo": tipo, "lead_id": lid, "alvo_id": alvo,
            "outro_lead_id": outro, "contexto": contexto, "valor_ordem": receita(lid),
            "estado": "aberta", "lote": lote,
        }

    # 1. segmento ─────────────────────────────────────────────────────────────────────
    sugestoes: dict[str, tuple[str | None, str]] = {}  # lead → (sugestão, por quê)

    def sugerir(lid: str, sugestao: str | None, motivo: str) -> None:
        sugestoes.setdefault(lid, (sugestao, motivo))

    vendas_praca = {i["sale_id"] for i in dados.get("itens_praca", []) if _tem_praca(i.get("descricao"))}
    for v in dados["vendas"]:
        if _valida(v) and (v["id"] in vendas_praca or _tem_praca(v.get("product"))):
            sugerir(v["lead_id"], "private_label", "Comprou Praça da Moça (decisão 34: private label).")
    for item in entrada.get("segmento", []):
        lid = lead_id(item["lead"], avisos, "lead (H4)")
        if lid:
            sugerir(lid, SUGESTAO_H4.get(str(item.get("sugestao") or "").strip().lower()), "Sobrou da regra automática.")
    for curto in entrada.get("marca_propria", []):
        lid = lead_id(curto, avisos, "lead (marca própria)")
        if lid:
            sugerir(lid, "private_label", "Comprou café com marca própria.")
    funis_do_lead: dict[str, set[str]] = {}
    for c in dados["cards"]:
        seg = FUNIL_SEGMENTO.get(funis.get(c.get("pipeline_id"), ""))
        if seg:
            funis_do_lead.setdefault(c["lead_id"], set()).add(seg)
    for lid, segs in funis_do_lead.items():
        l = leads.get(lid)
        if not l or not l.get("segmento") or len(segs) != 1 or not desde_julho(lid):
            continue
        (seg_funil,) = segs
        if l["segmento"] != seg_funil:
            sugerir(lid, seg_funil, f"O card está na Reposição {NOME_SEGMENTO[seg_funil]}.")

    for lid, (sugestao, motivo) in sugestoes.items():
        l = leads.get(lid)
        if not l or l.get("segmento_fonte") == "manual":
            continue  # já definido à mão: soberano
        atual = l.get("segmento")
        gravado = f"Hoje está gravado como {NOME_SEGMENTO.get(atual, atual)}." if atual else "Hoje está sem segmento."
        nova("segmento", lid, lid, {
            "primeiro_nome": primeiro_nome(l.get("name")),
            "linhas": resumo_compras(lid) + [gravado, motivo],
            "sugestao": sugestao,
            "segmento_na_carga": atual,
        })

    # 2. pediu para parar ─────────────────────────────────────────────────────────────
    for curto in entrada.get("confirma_optout", []):
        lid = lead_id(curto, avisos, "lead (pediu para parar)")
        l = leads.get(lid or "")
        if l and l.get("opt_out"):
            nova("confirma_optout", lid, lid, {
                "primeiro_nome": primeiro_nome(l.get("name")),
                "linhas": resumo_compras(lid) + ["Está marcado para NÃO receber mensagens, com o card na Blacklist."],
            })

    # 3. venda ────────────────────────────────────────────────────────────────────────
    escolhidas: dict[str, bool] = {}  # venda → sem par no Bling
    for v in dados["vendas"]:
        if _valida(v) and not v.get("tipo") and (_quando(v.get("sold_at")) or DESDE) >= DESDE:
            escolhidas[v["id"]] = False
    for item in entrada.get("vendas", []):
        vid = venda_id(item["venda"], avisos, "venda")
        if vid:
            escolhidas[vid] = escolhidas.get(vid, False) or bool(item.get("sem_par_no_bling"))
    for vid, sem_par in escolhidas.items():
        v = vendas[vid]
        if not _valida(v) or v.get("tipo"):
            continue
        l = leads.get(v["lead_id"]) or {}
        texto = " ".join(str(x) for x in (v.get("product"), v.get("notes")) if x).strip()
        linhas = [f"Venda lançada à mão em {_dia(v.get('sold_at'))} · {_reais(float(v.get('value') or 0))}"]
        if texto:
            linhas.append(f"Você escreveu: \"{texto[:120]}\"")
        if sem_par:
            linhas.append("Não achamos esse pedido no Bling.")
        nova("venda", v["lead_id"], vid, {
            "primeiro_nome": primeiro_nome(l.get("name")),
            "linhas": linhas,
            "sugestao": "kit" if "kit" in texto.lower() else None,
        })

    # 4. já chamado ───────────────────────────────────────────────────────────────────
    por_pessoa: dict[str, list[dict]] = {}
    for curto in entrada.get("ja_chamado", []):
        cid = card_id(curto, avisos, "card (já chamado)")
        c = cards_por_id.get(cid or "")
        if c and etapas.get(c.get("stage_id")) == "chamado_reposicao":
            por_pessoa.setdefault(c["lead_id"], []).append(c)
    for lid, cs in por_pessoa.items():
        c = sorted(cs, key=lambda x: (x.get("closed_at") is not None, str(x.get("created_at"))))[0]
        l = leads.get(lid) or {}
        linhas = ["Nunca comprou." if not vendas_do_lead.get(lid) else resumo_compras(lid)[0]]
        if l.get("last_customer_message_at"):
            linhas.append(f"Falou com você em {_dia(l['last_customer_message_at'])}.")
        linhas.append("Está parado em \"Já chamado\" desde a importação de julho.")
        nova("ja_chamado", lid, c["id"], {"primeiro_nome": primeiro_nome(l.get("name")), "linhas": linhas})

    # 5. mesma pessoa ─────────────────────────────────────────────────────────────────
    for par in entrada.get("mesma_pessoa", []):
        fica = lead_id(par[0], avisos, "lead (fusão, fica)")
        dup = lead_id(par[1], avisos, "lead (fusão, repetido)")
        if not fica or not dup:
            continue

        def resumo(lid: str) -> list[str]:
            vs = vendas_do_lead.get(lid, [])
            total = sum(float(v.get("value") or 0) for v in vs)
            return [f"{len(vs)} {'venda' if len(vs) == 1 else 'vendas'} · {_reais(total)}" if vs else "Sem venda."]

        nova("mesma_pessoa", fica, dup, {
            "primeiro_nome": primeiro_nome(leads[fica].get("name")),
            "linhas": resumo(fica) + ["Mesmo telefone e mesmo primeiro nome do outro cadastro."],
            "outro": {"primeiro_nome": primeiro_nome(leads[dup].get("name")), "linhas": resumo(dup)},
        }, outro=dup)

    # 6. motivo da perda ──────────────────────────────────────────────────────────────
    for c in dados["cards"]:
        if etapas.get(c.get("stage_id")) != "fechado_perdido" or c.get("lost_reason") or c.get("lost_reason_code"):
            continue
        l = leads.get(c["lead_id"]) or {}
        nova("motivo_perda", c["lead_id"], c["id"], {
            "primeiro_nome": primeiro_nome(l.get("name")),
            "linhas": [f"Card em {funis.get(c.get('pipeline_id'), 'funil sem nome')}, marcado como Perdido"
                       f" em {_dia(c.get('closed_at'))}, sem motivo."],
        })

    lista = sorted(pendencias.values(), key=lambda p: (-p["valor_ordem"], TIPOS.index(p["tipo"]), p["alvo_id"]))
    contagem: dict[str, int] = {}
    for p in lista:
        contagem[p["tipo"]] = contagem.get(p["tipo"], 0) + 1
    return {"pendencias": lista, "contagem": contagem, "avisos": avisos, "lote": lote, "agora": agora}


# ── banco (só na VPS) ────────────────────────────────────────────────────────────────
def _paginas(consulta, tamanho: int = 1000) -> list[dict]:
    linhas: list[dict] = []
    de = 0
    while True:
        lote = consulta().range(de, de + tamanho - 1).execute().data or []
        linhas.extend(lote)
        if len(lote) < tamanho:
            return linhas
        de += tamanho


def ler_dados(sb) -> dict:
    return {
        "vendedor_id": escolher_vendedor(sb.table("vendedores").select("id, ativo, atende_no_crm, segmentos").execute().data or []),
        "leads": _paginas(lambda: sb.table("leads").select(
            "id, name, segmento, segmento_fonte, opt_out, last_customer_message_at").order("id")),
        "vendas": _paginas(lambda: sb.table("sales").select(
            "id, lead_id, value, sold_at, product, notes, origin, tipo, status").order("id")),
        "itens_praca": _paginas(lambda: sb.table("sale_items").select("sale_id, descricao")
                                .ilike("descricao", "*pra*a da mo*a*").order("id")),
        "cards": _paginas(lambda: sb.table("deals").select(
            "id, lead_id, pipeline_id, stage_id, closed_at, lost_reason, lost_reason_code, created_at").order("id")),
        "funis": sb.table("pipelines").select("id, name").execute().data or [],
        "etapas": _paginas(lambda: sb.table("pipeline_stages").select("id, key").order("id")),
    }


def _curto(i: Any) -> str:
    return str(i or "")[:8]


def _linha_saida(p: dict) -> dict:
    return {"tipo": p["tipo"], "lead": _curto(p["lead_id"]), "alvo": _curto(p["alvo_id"]),
            "nome": p["contexto"].get("primeiro_nome"), "sugestao": p["contexto"].get("sugestao"),
            "valor_ordem": p["valor_ordem"], "linhas": p["contexto"].get("linhas", [])}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--aplicar", action="store_true", help="grava (sem isto: simulação)")
    ap.add_argument("--entrada", default=str(ENTRADA_PADRAO))
    ap.add_argument("--desfazer", metavar="LOTE", help="apaga as pendências ABERTAS deste lote")
    args = ap.parse_args()

    from app.db.supabase import get_supabase  # só na VPS
    sb = get_supabase()
    agora = datetime.now(timezone.utc)

    if args.desfazer:
        abertas = _paginas(lambda: sb.table("pendencias_vendedor").select("id")
                           .eq("lote", args.desfazer).eq("estado", "aberta").order("id"))
        print(json.dumps({"desfazer": args.desfazer, "abertas": len(abertas), "aplicado": args.aplicar}))
        if args.aplicar:
            ids = [a["id"] for a in abertas]
            for i in range(0, len(ids), 100):
                sb.table("pendencias_vendedor").delete().in_("id", ids[i:i + 100]).eq("estado", "aberta").execute()
        return

    entrada = json.loads(Path(args.entrada).read_text(encoding="utf-8"))
    lote = f"s12-{agora.strftime('%Y%m%d-%H%M%S')}"
    r = montar(ler_dados(sb), entrada, lote=lote, agora=agora.isoformat())

    print(json.dumps({"resumo": {"lote": lote, "total": len(r["pendencias"]), "contagem": r["contagem"],
                                 "avisos": r["avisos"], "aplicado": args.aplicar}}, ensure_ascii=False))
    for p in r["pendencias"]:
        print(json.dumps(_linha_saida(p), ensure_ascii=False))
    print(f"# {'GRAVANDO' if args.aplicar else 'SIMULAÇÃO, nada gravado'}: {len(r['pendencias'])} "
          f"pendências {r['contagem']}; avisos: {len(r['avisos'])}", file=sys.stderr)

    if args.aplicar:
        linhas = r["pendencias"]
        for i in range(0, len(linhas), 100):
            sb.table("pendencias_vendedor").upsert(
                linhas[i:i + 100], on_conflict="tipo,alvo_id", ignore_duplicates=True).execute()
        print(json.dumps({"registro": {"lote": lote, "inseridas_ate": len(linhas)}}))


if __name__ == "__main__":
    main()
