"""/trafego por coorte (S15, decisões A5 e H43 de 2026-12).

Coorte = leads que ENTRARAM no período (leads.created_at, dia de Brasília; sem importados, D1) e o
que eles fizeram até 90 dias depois de entrar: repasse, orçamento, kit, pedido, recompra e receita.
É a resposta a "quanto esta campanha trouxe", que a visão do período não dá: lá a venda de qualquer
cliente que comprou no período é dividida pelo gasto do período (campanha pausada fica com gasto
pequeno e retorno enorme; venda lançada à mão e importada do Bling soma duas vezes; cliente antigo
que clicou num anúncio entra como resultado). Números e definições em
`Canastra-Content-Creator/relatorios/crm-investigacao-2026-11-30/S15-desenho-trafego-coorte.md`.

Fora da conta:
- venda cancelada (status ou situação do Bling "cancelado"/"devolução");
- venda manual/CRM que repete um pedido do Bling do mesmo lead (até 15 dias e 12% de diferença:
  até setembro o João lançava à mão e o Bling importava a mesma venda);
- cliente antigo: `ja_era_cliente = true` ou venda válida antes do dia da entrada. Sai de Leads e do
  retorno e aparece contado à parte (`clientes_antigos`).

A campanha de cada lead sai da mesma regra da tabela por campanha (`resolver_campanha`), com o
mesmo gasto, nas duas atribuições (padrão: a última, H47). A tabela por campanha (traffic_report) não muda (H43).
Segmento: `leads.segmento` de agora; o gatilho da S5 já impede o automático de vencer o manual.
"""
from __future__ import annotations

import logging
import re
from datetime import date, datetime, timedelta
from typing import Any

from app.campaigns import traffic_report as tr
from app.db.supabase import get_supabase
from app.leads.segmento import normalizar_segmento
from app.utils.receita_venda import frete_da_venda, receita_da_venda

logger = logging.getLogger(__name__)

JANELA_DIAS = 90
# Pedido de marca própria leva até 60 dias (ANALISES-REUNIAO-03-12, estudo 3): antes disso a coorte
# ainda vai crescer, e a tela mostra o selo "cedo para julgar por venda".
IDADE_MINIMA_DIAS = 60
# Primeiro dia de gasto gravado em ad_spend (respostas da Tati, 02/12/2026). Coorte que começa
# antes disso tem gasto parcial e retorno maior do que foi.
GASTO_DESDE = {"Google Ads": "2026-07-10", "Meta Ads": "2026-07-18"}
# H47 (Rafael, 07/12/2026): última origem, como a tabela de hoje; a primeira fica no seletor.
ATRIBUICAO_PADRAO = "ultima"
SEGMENTOS_COORTE = ("atacado", "private_label", "consumo", "exportacao", "sem_segmento")

_REPETIDA_DIAS = 15
_REPETIDA_TOLERANCIA = 0.12
_ORIGENS_MANUAIS = frozenset({"manual", "crm"})
_SITUACAO_CANCELADA = re.compile(r"(^cancelad|devolu)", re.IGNORECASE)
_SALE_COLS = "id, lead_id, value, freight, sold_at, status, origin, tipo, bling_situacao_nome"

_CONTAGENS = ("leads", "clientes_antigos", "repasse", "orcamento", "compradores", "compradores_kit",
              "compradores_pedido", "compradores_sem_tipo", "vendas", "vendas_repetidas")
_VALORES = ("receita_kit", "receita_pedido", "receita_sem_tipo", "receita_primeira_compra",
            "receita_recompra", "receita", "frete")


# --- Regras puras de venda ----------------------------------------------------------------

def venda_valida(venda: dict[str, Any]) -> bool:
    """Não cancelada pelo status do CRM nem pela situação do Bling."""
    if tr._cancelada(venda):
        return False
    return not _SITUACAO_CANCELADA.search(str(venda.get("bling_situacao_nome") or "").strip())


def _dia(venda: dict[str, Any]) -> date | None:
    return tr._local_day(venda.get("sold_at"))


def _valor(venda: dict[str, Any]) -> float:
    try:
        return float(venda.get("value") or 0.0)
    except (TypeError, ValueError):
        return 0.0


def venda_repetida(venda: dict[str, Any], todas: list[dict[str, Any]]) -> bool:
    """Venda manual/CRM que repete uma venda do Bling do mesmo lead (mesma regra da análise de
    03/12): Bling válida a até 15 dias e com valor a até 12% (mínimo R$ 1). A do Bling fica."""
    if str(venda.get("origin") or "").lower() not in _ORIGENS_MANUAIS:
        return False
    dia, valor = _dia(venda), _valor(venda)
    if dia is None:
        return False
    tolerancia = max(_REPETIDA_TOLERANCIA * valor, 1.0)
    for b in todas:
        if b is venda or b.get("id") == venda.get("id"):
            continue
        if str(b.get("origin") or "").lower() != "bling" or b.get("lead_id") != venda.get("lead_id"):
            continue
        if not venda_valida(b):
            continue
        dia_b = _dia(b)
        if dia_b is None or abs((dia_b - dia).days) > _REPETIDA_DIAS:
            continue
        if abs(_valor(b) - valor) <= tolerancia:
            return True
    return False


def tipo_da_venda(venda: dict[str, Any]) -> str:
    """kit | pedido (`sales.tipo`) | sem_tipo (149 manuais até 24/09 que o João vai marcar)."""
    t = str(venda.get("tipo") or "").strip().lower()
    return t if t in ("kit", "pedido") else "sem_tipo"


def segmento_da_coorte(lead: dict[str, Any]) -> str:
    return normalizar_segmento(lead.get("segmento")) or "sem_segmento"


def vendas_do_lead(lead: dict[str, Any], vendas: list[dict[str, Any]],
                   janela_dias: int = JANELA_DIAS) -> dict[str, Any]:
    """{cliente_antigo, repetidas, vendas}. `vendas` = as da janela, em ordem, sem canceladas e sem
    repetidas, cada uma com receita (sem frete, D7), tipo e se é a primeira compra. Puro."""
    validas = [v for v in vendas if venda_valida(v)]
    entrada = tr._local_day(lead.get("created_at"))
    antes = any((_dia(v) is not None and entrada is not None and _dia(v) < entrada) for v in validas)
    antigo = lead.get("ja_era_cliente") is True or antes

    def _na_janela(v: dict[str, Any]) -> bool:
        d = _dia(v)
        return entrada is not None and d is not None and 0 <= (d - entrada).days <= janela_dias

    repetidas = [v for v in validas if _na_janela(v) and venda_repetida(v, validas)]
    ids_rep = {id(v) for v in repetidas}
    na_janela = sorted((v for v in validas if _na_janela(v) and id(v) not in ids_rep),
                       key=lambda v: (str(v.get("sold_at") or ""), str(v.get("id") or "")))
    out = [{"id": v.get("id"), "sold_at": v.get("sold_at"), "receita": receita_da_venda(v),
            "frete": frete_da_venda(v), "tipo": tipo_da_venda(v), "primeira": i == 0}
           for i, v in enumerate(na_janela)]
    return {"cliente_antigo": antigo, "repetidas": len(repetidas), "vendas": out}


# --- Agregação (pura) ---------------------------------------------------------------------

def _zeros() -> dict[str, Any]:
    acc: dict[str, Any] = {k: 0 for k in _CONTAGENS}
    acc.update({k: 0.0 for k in _VALORES})
    acc["maior_pedido"] = 0.0
    return acc


def _somar_lead(acc: dict[str, Any], info: dict[str, Any], repassou: bool, orcou: bool) -> None:
    if info["cliente_antigo"]:
        acc["clientes_antigos"] += 1
        return
    acc["leads"] += 1
    acc["repasse"] += int(repassou)
    acc["orcamento"] += int(orcou)
    vendas = info["vendas"]
    acc["vendas_repetidas"] += info["repetidas"]
    if not vendas:
        return
    acc["compradores"] += 1
    tipos = {v["tipo"] for v in vendas}
    acc["compradores_kit"] += int("kit" in tipos)
    acc["compradores_pedido"] += int("pedido" in tipos)
    acc["compradores_sem_tipo"] += int("sem_tipo" in tipos)
    for v in vendas:
        r = v["receita"]
        acc["vendas"] += 1
        acc["receita_" + v["tipo"]] = round(acc["receita_" + v["tipo"]] + r, 2)
        chave = "receita_primeira_compra" if v["primeira"] else "receita_recompra"
        acc[chave] = round(acc[chave] + r, 2)
        acc["receita"] = round(acc["receita"] + r, 2)
        acc["frete"] = round(acc["frete"] + v["frete"], 2)
        acc["maior_pedido"] = max(acc["maior_pedido"], r)


def _retorno(receita: float, maior: float, investimento: float) -> tuple[float | None, float | None]:
    if not investimento:
        return None, None
    return round(receita / investimento, 2), round((receita - maior) / investimento, 2)


def _fechar(acc: dict[str, Any]) -> dict[str, Any]:
    for k in _VALORES + ("maior_pedido",):
        acc[k] = round(float(acc[k]), 2)
    if "investimento" in acc:
        acc["investimento"] = round(float(acc["investimento"]), 2)
        acc["roas"], acc["roas_sem_maior_pedido"] = _retorno(
            acc["receita"], acc["maior_pedido"], acc["investimento"])
    return acc


def _somar_linhas(destino: dict[str, Any], linha: dict[str, Any]) -> None:
    for k in _CONTAGENS:
        destino[k] += linha[k]
    for k in _VALORES + ("investimento",):
        destino[k] = round(destino[k] + linha[k], 2)
    destino["maior_pedido"] = max(destino["maior_pedido"], linha["maior_pedido"])


def build_cohort_report(leads: list[dict[str, Any]], vendas_por_lead: dict[str, list[dict[str, Any]]],
                        repasse_ids: set[str], orcamento_ids: set[str],
                        spend_by_channel: dict[str, Any] | None = None,
                        campaign_id_by_lead: dict[str, str] | None = None,
                        janela_dias: int = JANELA_DIAS) -> dict[str, Any]:
    """Linhas (canal, campanha) da coorte, cada uma com `segmentos`. Puro.

    Como a tabela por campanha: o gasto entra por CAMPANHA, uma vez só, e campanha que gastou sem
    lead vira linha zerada (some do relatório = retorno inflado). Retorno = receita ÷ gasto da
    campanha; "sem o maior pedido" tira a maior venda da linha. O total soma só canal pago."""
    spend_by_channel = spend_by_channel or {}
    campaign_id_by_lead = campaign_id_by_lead or {}
    campaigns_by_channel = {ch: tr._index_campaigns(sp) for ch, sp in spend_by_channel.items()}
    groups: dict[tuple[str, str], dict[str, Any]] = {}
    row_by_campaign: dict[tuple[str, str], dict[str, Any]] = {}
    cache: dict[tuple[str, str, str], str | None] = {}

    def _linha(channel: str, label: str) -> dict[str, Any]:
        return {"channel": channel, "campaign": label, **_zeros(), "investimento": 0.0, "segmentos": {}}

    for lead in leads:
        lid = lead.get("id")
        channel, key, label, cid = tr.resolver_campanha(lead, campaigns_by_channel,
                                                        campaign_id_by_lead, cache)
        row = groups.get(key)
        if row is None:
            row = groups[key] = _linha(channel, label)
            if cid:
                row_by_campaign[(channel, cid)] = row
        info = vendas_do_lead(lead, vendas_por_lead.get(lid) or [], janela_dias)
        seg = row["segmentos"].setdefault(segmento_da_coorte(lead), _zeros())
        for acc in (row, seg):
            _somar_lead(acc, info, lid in repasse_ids, lid in orcamento_ids)

    for channel, campaigns in campaigns_by_channel.items():
        for cid, c in campaigns.items():
            row = row_by_campaign.get((channel, cid))
            if row is None:
                row = groups[(channel, "id:" + cid)] = _linha(channel, c["name"])
                row_by_campaign[(channel, cid)] = row
            row["investimento"] = round(float(c["cost"]), 2)

    rows = list(groups.values())
    subtotals: dict[str, dict[str, Any]] = {}
    total = {**_zeros(), "investimento": 0.0}
    pago = {**_zeros(), "investimento": 0.0}
    for row in rows:
        row["segmentos"] = {s: _fechar(row["segmentos"][s]) for s in SEGMENTOS_COORTE
                            if s in row["segmentos"]}
        _fechar(row)
        sub = subtotals.setdefault(row["channel"], {**_zeros(), "investimento": 0.0})
        _somar_linhas(sub, row)
        _somar_linhas(total, row)
        if row["channel"] in campaigns_by_channel:
            _somar_linhas(pago, row)
    for sub in subtotals.values():
        _fechar(sub)
    _fechar(total)
    # Retorno do total: receita de canal pago ÷ gasto (como a tabela por campanha).
    total["roas"], total["roas_sem_maior_pedido"] = _retorno(
        pago["receita"], pago["maior_pedido"], total["investimento"])
    rows.sort(key=lambda r: (r["channel"], r["campaign"].startswith(tr._UNATTRIBUTED),
                             -r["receita"], -r["investimento"], -r["leads"]))
    return {"rows": rows, "total": total, "channel_subtotals": subtotals}


# --- Janela e cabeçalho -------------------------------------------------------------------

def _data(v: str | None) -> date | None:
    v = (v or "").strip()
    return date.fromisoformat(v) if tr._DATE_RE.match(v) else None


def janela_da_coorte(period: str, date_from: str | None, date_to: str | None,
                     hoje: date) -> tuple[date | None, date]:
    """(primeiro dia, último dia) de entrada. Datas explícitas vencem o período; "all" = desde o
    começo. O último dia nunca passa de hoje."""
    de, ate = _data(date_from), _data(date_to)
    if de or ate:
        return de, min(ate or hoje, hoje)
    dias = tr._PERIOD_DAYS.get(period)
    return (hoje - timedelta(days=dias - 1) if dias else None), hoje


def cabecalho_da_coorte(de: date | None, ate: date, hoje: date,
                        janela_dias: int = JANELA_DIAS) -> dict[str, Any]:
    idade = (hoje - ate).days
    return {"de": de.isoformat() if de else None, "ate": ate.isoformat(), "janela_dias": janela_dias,
            "idade_dias": idade, "cedo_para_julgar": idade < IDADE_MINIMA_DIAS,
            "gasto_desde": dict(GASTO_DESDE)}


def _relatorio_vazio(coorte: dict[str, Any], erro: bool) -> dict[str, Any]:
    vazio = {"rows": [], "total": {**_zeros(), "investimento": 0.0, "roas": None,
                                   "roas_sem_maior_pedido": None}, "channel_subtotals": {}}
    return {"coorte": coorte, "atribuicao": ATRIBUICAO_PADRAO,
            "por_atribuicao": {a: vazio for a in tr.ATRIBUICOES}, "erro": erro}


# --- I/O (fail-soft, em páginas) ----------------------------------------------------------

def _vendas_por_lead(sb, lead_ids: list[str]) -> dict[str, list[dict[str, Any]]]:
    """Todas as vendas dos leads (de qualquer data: a anterior à entrada diz "cliente antigo")."""
    out: dict[str, list[dict[str, Any]]] = {}
    for chunk in tr._chunks(lead_ids):
        for r in tr._fetch_all(lambda c=chunk: sb.table("sales").select(_SALE_COLS).in_("lead_id", c)):
            if r.get("lead_id"):
                out.setdefault(r["lead_id"], []).append(r)
    return out


def _orcamento_ids(sb, lead_ids: list[str]) -> set[str]:
    out: set[str] = set()
    for chunk in tr._chunks(lead_ids):
        rows = tr._fetch_all(lambda c=chunk: sb.table("quotes").select("id, lead_id").in_("lead_id", c))
        out.update(r["lead_id"] for r in rows if r.get("lead_id"))
    return out


def _ultima_venda_na_janela(leads: list[dict[str, Any]], vendas: dict[str, list[dict[str, Any]]],
                            janela_dias: int) -> dict[str, dict[str, Any]]:
    """Corte da última origem (o mesmo papel do `sales` de `_atribuir_leads`): a última venda
    que conta na coorte."""
    out: dict[str, dict[str, Any]] = {}
    for l in leads:
        info = vendas_do_lead(l, vendas.get(l.get("id")) or [], janela_dias)
        if info["vendas"]:
            out[l["id"]] = {"last_sold_at": info["vendas"][-1]["sold_at"]}
    return out


def traffic_cohort(period: str = "30d", date_from: str | None = None, date_to: str | None = None,
                   hoje: date | None = None, janela_dias: int = JANELA_DIAS) -> dict[str, Any]:
    """Relatório da coorte nas duas atribuições (a tela troca sem nova consulta). Fail-soft:
    erro → relatório vazio com `erro: true`."""
    hoje = hoje or datetime.now(tr._TZ).date()
    de, ate = janela_da_coorte(period, date_from, date_to, hoje)
    coorte = cabecalho_da_coorte(de, ate, hoje, janela_dias)
    try:
        sb = get_supabase()
        lo = tr._day_start(de) if de else None
        hi = tr._day_end(ate)
        spend = tr._spend_by_channel(sb, lo, hi)
        leads = tr._fetch_leads(sb, "lead", lo, hi, incluir_clientes=True)
        ids = [l["id"] for l in leads if l.get("id")]
        vendas = _vendas_por_lead(sb, ids) if ids else {}
        repasse = tr._closer_ids(sb, ids) if ids else set()
        orcamento = _orcamento_ids(sb, ids) if ids else set()
        corte = _ultima_venda_na_janela(leads, vendas, janela_dias)
        por = (tr._atribuir_leads(sb, tr._com_contexto(sb, leads), tr.ATRIBUICOES, "lead", lo, hi,
                                  sales=corte)
               if ids else {a: [] for a in tr.ATRIBUICOES})
        partes = {a: build_cohort_report(ls, vendas, repasse, orcamento, spend_by_channel=spend,
                                         campaign_id_by_lead=tr._meta_campaign_by_lead(sb, ls),
                                         janela_dias=janela_dias)
                  for a, ls in por.items()}
        return {"coorte": coorte, "atribuicao": ATRIBUICAO_PADRAO, "por_atribuicao": partes,
                "erro": False}
    except Exception as exc:
        logger.error("traffic_cohort(%s, %s, %s) falhou: %s", period, date_from, date_to, exc,
                     exc_info=True)
        return _relatorio_vazio(coorte, erro=True)
