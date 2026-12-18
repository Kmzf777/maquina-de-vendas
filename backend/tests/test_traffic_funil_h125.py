"""H125 (Rafael, 18/12/2026): funil da Tati no /trafego.

- "Qualificados" (a coluna `closer`) continua = repasse da Valéria ao vendedor, ou comprou;
- coluna nova `oportunidades`: lead bom marcado OU card em "Proposta Enviada", o que vier primeiro;
  quem comprou também conta (funil cumulativo, como o closer);
- venda do Mercado Livre e do TikTok Shop sai da linha do comprador ("Bling") e vai para uma linha
  própria; a loja vem do evento do Bling (`bling_webhook_events.payload->data->loja->id`);
- a venda nunca é dividida: entra inteira numa linha só.

O banco falso FILTRA (gte/lte/in_/eq/like), como o de `test_traffic_periodo.py`.
"""
from datetime import datetime, timezone

import app.campaigns.traffic_report as tr
from app.campaigns.traffic_report import (
    build_campaign_report, build_report_summary, merge_period_report,
)


# --- puro ------------------------------------------------------------------------------------

def _l(id, **kw):
    base = {"id": id, "gclid": "", "fbclid": "", "ctwa_clid": "", "utm_source": "", "utm_medium": "",
            "utm_campaign": "", "traffic_type": "", "origem_cadastro": "inbound"}
    base.update(kw)
    return base


def test_oportunidades_conta_marcados_e_quem_comprou():
    leads = [_l("a", gclid="g", utm_campaign="x", utm_medium="cpc"),
             _l("b", gclid="g", utm_campaign="x", utm_medium="cpc"),
             _l("c", gclid="g", utm_campaign="x", utm_medium="cpc"),
             _l("d", gclid="g", utm_campaign="x", utm_medium="cpc")]
    sales = {"c": {"count": 1, "value": 100.0, "frete": 0.0}}
    rep = build_campaign_report(leads, {"a", "b", "c"}, {"a", "b"}, sales, "lead", "30d",
                                oportunidade_ids={"a"})
    row = rep["rows"][0]
    # a: lead bom; c: comprou (cumulativo); b: só repasse; d: nada
    assert (row["closer"], row["oportunidades"], row["clientes"]) == (3, 2, 1)
    assert rep["total"]["oportunidades"] == 2
    assert rep["channel_subtotals"]["Google Ads"]["oportunidades"] == 2


def test_oportunidades_sem_o_conjunto_conta_so_quem_comprou():
    leads = [_l("a"), _l("b")]
    rep = build_campaign_report(leads, set(), set(), {"b": {"count": 1, "value": 10.0}}, "lead", "30d")
    assert rep["total"]["oportunidades"] == 1


def test_periodo_leva_oportunidades_do_topo():
    lead_rep = {"rows": [{"channel": "Google Ads", "campaign": "X", "leads": 5, "conversas": 4,
                          "closer": 3, "oportunidades": 2, "investimento": 10.0}]}
    sale_rep = {"rows": [{"channel": "Google Ads", "campaign": "X", "clientes": 1, "pedidos": 1,
                          "receita": 50.0, "frete": 0.0, "oportunidades": 9, "investimento": 10.0}]}
    per = merge_period_report(lead_rep, sale_rep, "30d")
    assert per["rows"][0]["oportunidades"] == 2  # vem da turma do período, não do modo venda
    assert per["total"]["oportunidades"] == 2
    assert per["channel_subtotals"]["Google Ads"]["oportunidades"] == 2


def test_resumo_tem_oportunidades_taxa_e_custo():
    total = {"leads": 100, "conversas": 50, "closer": 10, "oportunidades": 4, "clientes": 2,
             "pedidos": 2, "receita": 0.0, "investimento": 80.0}
    subs = {"Google Ads": dict(total)}
    s = build_report_summary({"rows": [], "total": total, "channel_subtotals": subs}, [], {})
    f = s["funnel"]
    assert f["oportunidades"] == 4
    assert f["taxa_oportunidade"] == 0.4
    assert f["taxa_cliente"] == 0.2  # continua clientes ÷ closer (sem mudar o que já existe)
    assert s["cost"]["custo_oportunidade"] == 20.0
    assert s["channels"][0]["oportunidades"] == 4


def test_canal_de_loja_vence_o_rastreio():
    assert tr.lead_channel(_l("x#Mercado Livre", origem_cadastro="bling_import",
                              _canal_loja="Mercado Livre")) == "Mercado Livre"
    assert tr.motivo_sem_rastreio(_l("x", origem_cadastro="", _canal_loja="TikTok Shop")) is None


def test_separar_vendas_de_loja_puro():
    leads = [{"id": "L1", "name": "Comprador", "origem_cadastro": "bling_import"},
             {"id": "L2", "name": "Só ML", "origem_cadastro": "bling_import"}]
    sales = {"L1": {"count": 1, "value": 500.0, "frete": 0.0, "first_sold_at": "a", "last_sold_at": "a"},
             "L1#Mercado Livre": {"count": 2, "value": 80.0, "frete": 0.0, "first_sold_at": "b", "last_sold_at": "b"},
             "L2#TikTok Shop": {"count": 1, "value": 40.0, "frete": 0.0, "first_sold_at": "c", "last_sold_at": "c"}}
    out = tr.separar_vendas_de_loja(leads, sales)
    por_id = {l["id"]: l for l in out}
    assert set(por_id) == {"L1", "L1#Mercado Livre", "L2#TikTok Shop"}  # L2 não fica sem venda
    assert por_id["L1#Mercado Livre"]["_canal_loja"] == "Mercado Livre"
    assert por_id["L2#TikTok Shop"]["name"] == "Só ML"


# --- com o banco falso -----------------------------------------------------------------------

def _cmp_val(v):
    if isinstance(v, str) and len(v) > 10 and v[4] == "-":
        dt = datetime.fromisoformat(v.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    return v


class _Q:
    def __init__(self, rows):
        self._rows = list(rows)
        self._f = []
        self._range = None

    def select(self, *a, **k): return self
    def order(self, *a, **k): return self

    def gte(self, col, v):
        self._f.append(lambda r: r.get(col) is not None and _cmp_val(r[col]) >= _cmp_val(v)); return self

    def lte(self, col, v):
        self._f.append(lambda r: r.get(col) is not None and _cmp_val(r[col]) <= _cmp_val(v)); return self

    def in_(self, col, vs):
        s = {str(x) for x in vs}; self._f.append(lambda r: str(r.get(col)) in s); return self

    def eq(self, col, v):
        self._f.append(lambda r: r.get(col) == v); return self

    def like(self, col, padrao):
        p = padrao.rstrip("%"); self._f.append(lambda r: str(r.get(col) or "").startswith(p)); return self

    def range(self, a, b):
        self._range = (a, b); return self

    def execute(self):
        rows = [r for r in self._rows if all(f(r) for f in self._f)]
        if self._range:
            rows = rows[self._range[0]:self._range[1] + 1]
        return type("R", (), {"data": rows})()


class _SB:
    def __init__(self, t): self.t = t
    def table(self, n): return _Q(self.t.get(n, []))
    def rpc(self, *a, **k): return _Q([])


def _lead(id, created, **kw):
    base = {"id": id, "name": id, "phone": "", "created_at": created, "gclid": "", "gbraid": "",
            "wbraid": "", "fbclid": "", "ctwa_clid": "", "utm_source": "", "utm_medium": "",
            "utm_campaign": "", "traffic_type": "", "origem_cadastro": "", "segmento": None,
            "stage": None, "meta_ad_id": ""}
    base.update(kw)
    return base


def _venda(id, lead, valor, dia, conta="default", pedido=None, **kw):
    r = {"id": id, "lead_id": lead, "value": valor, "freight": 0, "sold_at": f"2026-12-{dia}T15:00:00Z",
         "status": "registrada", "bling_account": conta, "bling_order_id": pedido}
    r.update(kw)
    return r


def _evento_bling(pedido, loja, conta="default", tipo="order.created"):
    return {"event_id": f"{conta}-{pedido}-{tipo}", "account": conta, "event": tipo,
            "payload->data->>id": str(pedido), "pedido": str(pedido), "loja": str(loja)}


G = dict(gclid="g1", utm_campaign="atacado", utm_medium="cpc")

TABLES = {
    "leads": [
        _lead("A", "2026-12-10T15:00:00Z", **G),   # repasse + lead bom
        _lead("B", "2026-12-10T15:00:00Z", **G),   # repasse + card em Proposta Enviada
        _lead("C", "2026-12-11T15:00:00Z", **G),   # repasse, lead bom desmarcado e só isso
        _lead("D", "2026-12-11T15:00:00Z", **G),   # repasse e comprou (inteira, uma linha)
        _lead("E", "2026-12-12T15:00:00Z", **G),   # nada
        # compradores importados do Bling
        _lead("M", "2026-08-01T15:00:00Z", origem_cadastro="bling_import"),  # 2 pedidos no ML
        _lead("T", "2026-08-01T15:00:00Z", origem_cadastro="bling_import"),  # 1 TikTok + 1 B2B
        _lead("X", "2026-08-01T15:00:00Z", origem_cadastro="bling_import"),  # B2B sem loja
    ],
    "conversations": [],
    "lead_events": [
        {"id": "r1", "lead_id": "A", "event_type": "repasse", "occurred_at": "2026-12-10T16:00:00Z"},
        {"id": "r2", "lead_id": "B", "event_type": "repasse", "occurred_at": "2026-12-10T16:00:00Z"},
        {"id": "r3", "lead_id": "C", "event_type": "repasse", "occurred_at": "2026-12-11T16:00:00Z"},
        {"id": "r4", "lead_id": "D", "event_type": "repasse", "occurred_at": "2026-12-11T16:00:00Z"},
        {"id": "b1", "lead_id": "A", "event_type": "lead_bom", "new_value": "marcado",
         "occurred_at": "2026-12-12T10:00:00Z"},
        {"id": "b2", "lead_id": "C", "event_type": "lead_bom", "new_value": "desmarcado",
         "occurred_at": "2026-12-12T10:00:00Z"},
        {"id": "p1", "lead_id": "B", "event_type": "etapa", "metadata->>para_key": "proposta_enviada",
         "occurred_at": "2026-12-13T10:00:00Z"},
        {"id": "p2", "lead_id": "E", "event_type": "etapa", "metadata->>para_key": "conversa",
         "occurred_at": "2026-12-13T10:00:00Z"},
    ],
    "sales": [
        _venda("s1", "D", 516.6, "15", conta="secundaria", pedido=3940),
        _venda("s2", "M", 60.0, "12", pedido=901),
        _venda("s3", "M", 40.0, "13", pedido=902),
        _venda("s4", "T", 30.0, "13", pedido=903),
        _venda("s5", "T", 1000.0, "14", pedido=904),
        _venda("s6", "X", 2000.0, "14", pedido=905),
    ],
    "bling_webhook_events": [
        _evento_bling(901, 204107774), _evento_bling(901, 204107774, tipo="order.updated"),
        _evento_bling(902, 204107774),
        _evento_bling(903, 206371741),
        _evento_bling(904, 0), _evento_bling(905, 0),
        _evento_bling(3940, 0, conta="secundaria"),
        # mesmo número de pedido na OUTRA conta, de outra loja: não pode contaminar
        _evento_bling(905, 204107774, conta="secundaria"),
    ],
    "ad_spend": [{"id": 1, "platform": "google", "campaign_id": "111", "campaign_name": "Atacado",
                  "cost": 100.0, "date": "2026-12-10"}],
    "meta_ad_campaigns": [],
}


def _rodar(monkeypatch, mode="periodo"):
    monkeypatch.setattr(tr, "get_supabase", lambda: _SB(TABLES))
    return tr.traffic_report(mode=mode, date_from="2026-12-10", date_to="2026-12-16")


def _linhas(rep):
    return {(r["channel"], r["campaign"]): r for r in rep["rows"]}


def test_periodo_oportunidade_criada(monkeypatch):
    rep = _rodar(monkeypatch)
    atacado = _linhas(rep)[("Google Ads", "Atacado")]
    # closer (Qualificados) = A, B, C, D; oportunidade = A (lead bom), B (proposta), D (comprou)
    assert (atacado["leads"], atacado["closer"], atacado["oportunidades"]) == (5, 4, 3)
    assert rep["total"]["oportunidades"] == 3
    assert rep["summary"]["funnel"]["oportunidades"] == 3


def test_marketplace_em_linha_propria(monkeypatch):
    rep = _rodar(monkeypatch)
    linhas = _linhas(rep)
    ml = linhas[("Mercado Livre", "(sem campanha)")]
    tk = linhas[("TikTok Shop", "(sem campanha)")]
    bling = linhas[("Bling", "(sem campanha)")]
    assert (ml["clientes"], ml["pedidos"], ml["receita"]) == (1, 2, 100.0)
    assert (tk["clientes"], tk["pedidos"], tk["receita"]) == (1, 1, 30.0)
    # a venda B2B do mesmo comprador do TikTok fica no Bling; o pedido 905 da conta 2 não confunde
    assert (bling["clientes"], bling["pedidos"], bling["receita"]) == (2, 2, 3000.0)
    assert (ml["leads"], ml["closer"], ml["investimento"]) == (0, 0, 0.0)
    assert ("Sem rastreio", "(sem campanha)") not in linhas
    # nada some nem duplica
    assert rep["total"]["pedidos"] == 6
    assert rep["total"]["receita"] == round(516.6 + 100 + 30 + 1000 + 2000, 2)
    canais = {c["channel"] for c in rep["summary"]["channels"]}
    assert {"Mercado Livre", "TikTok Shop"} <= canais


def test_venda_conta_inteira_numa_linha_so(monkeypatch):
    rep = _rodar(monkeypatch)
    com_venda = [r for r in rep["rows"] if r["receita"] and r["channel"] == "Google Ads"]
    assert len(com_venda) == 1
    assert (com_venda[0]["pedidos"], com_venda[0]["receita"]) == (1, 516.6)
    for r in rep["rows"]:
        assert isinstance(r["pedidos"], int) and isinstance(r["clientes"], int)


def test_sem_evento_do_bling_a_venda_fica_onde_estava(monkeypatch):
    tabelas = {**TABLES, "bling_webhook_events": []}
    monkeypatch.setattr(tr, "get_supabase", lambda: _SB(tabelas))
    rep = tr.traffic_report(mode="periodo", date_from="2026-12-10", date_to="2026-12-16")
    linhas = _linhas(rep)
    assert ("Mercado Livre", "(sem campanha)") not in linhas
    assert linhas[("Bling", "(sem campanha)")]["pedidos"] == 5


def test_modo_lead_puro_nao_separa_lojas(monkeypatch):
    rep = _rodar(monkeypatch, "lead")
    assert not any(r["channel"] in ("Mercado Livre", "TikTok Shop") for r in rep["rows"])


# --- H133 (Rafael, 18/12/2026, "Todas A"): o site também sai do "Bling" ------------------------

def test_site_em_linha_propria(monkeypatch):
    tabelas = {**TABLES,
               "leads": TABLES["leads"] + [_lead("S", "2026-08-01T15:00:00Z", origem_cadastro="bling_import")],
               "sales": TABLES["sales"] + [_venda("s7", "S", 40.0, "14", pedido=906),
                                           _venda("s8", "S", 25.0, "15", pedido=907)],
               "bling_webhook_events": TABLES["bling_webhook_events"] + [
                   _evento_bling(906, 206391884), _evento_bling(907, 204102655)]}
    monkeypatch.setattr(tr, "get_supabase", lambda: _SB(tabelas))
    rep = tr.traffic_report(mode="periodo", date_from="2026-12-10", date_to="2026-12-16")
    linhas = _linhas(rep)
    shop = linhas[("Site (Shopify)", "(sem campanha)")]
    tray = linhas[("Site (Tray)", "(sem campanha)")]
    assert (shop["pedidos"], shop["receita"]) == (1, 40.0)
    assert (tray["pedidos"], tray["receita"]) == (1, 25.0)
    assert linhas[("Bling", "(sem campanha)")]["pedidos"] == 2  # só o B2B importado
    assert rep["total"]["pedidos"] == 8
