"""/trafego por coorte (S15, decisões A5 e H43, 07/12/2026).

Coorte = leads que ENTRARAM no período (created_at, dia de Brasília) e o que eles fizeram até 90
dias depois: repasse, orçamento, kit, pedido, recompra e receita. Fora da conta: venda cancelada,
venda manual que repete um pedido do Bling, e cliente antigo (marcado ou com venda antes da
entrada), que aparece contado à parte. Segmento dentro da campanha (o de agora: o manual já vence
o automático no banco). A tabela por campanha de hoje (traffic_report) não muda.

O banco falso FILTRA de verdade (gte/lte/in_/eq/range), como em test_traffic_periodo.
"""
from datetime import date, datetime, timezone

import pytest

import app.campaigns.traffic_coorte as tc
import app.campaigns.traffic_report as tr


def _cmp_val(v):
    if isinstance(v, str) and len(v) > 10 and v[4] == "-":
        dt = datetime.fromisoformat(v.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    return v


class _Q:
    def __init__(self, rows, log=None, nome=""):
        self._rows = list(rows)
        self._f = []
        self._range = None
        self._log = log
        self._nome = nome

    def select(self, *a, **k): return self
    def order(self, *a, **k): return self

    def gte(self, col, v):
        self._f.append(lambda r: r.get(col) is not None and _cmp_val(r[col]) >= _cmp_val(v)); return self

    def lte(self, col, v):
        self._f.append(lambda r: r.get(col) is not None and _cmp_val(r[col]) <= _cmp_val(v)); return self

    def in_(self, col, vs):
        s = set(vs); self._f.append(lambda r: r.get(col) in s); return self

    def eq(self, col, v):
        self._f.append(lambda r: r.get(col) == v); return self

    def range(self, a, b):
        self._range = (a, b); return self

    def execute(self):
        rows = [r for r in self._rows if all(f(r) for f in self._f)]
        if self._range:
            rows = rows[self._range[0]:self._range[1] + 1]
        else:
            rows = rows[:1000]  # o PostgREST corta em 1.000 sem avisar
        if self._log is not None:
            self._log.append((self._nome, len(rows)))
        return type("R", (), {"data": rows})()


class _SB:
    def __init__(self, t):
        self.t = t
        self.log = []

    def table(self, n): return _Q(self.t.get(n, []), self.log, n)
    def rpc(self, *a, **k): return _Q([])


def _lead(id, created, **kw):
    base = {"id": id, "name": id, "phone": "", "created_at": created, "gclid": "", "gbraid": "",
            "wbraid": "", "fbclid": "", "ctwa_clid": "", "utm_source": "", "utm_medium": "",
            "utm_campaign": "", "traffic_type": "", "origem_cadastro": "", "segmento": None,
            "stage": None, "meta_ad_id": "", "ja_era_cliente": None}
    base.update(kw)
    return base


def _g(utm):
    return {"gclid": "g-" + utm, "utm_source": "google", "utm_medium": "cpc", "utm_campaign": utm}


def _venda(id, lead, valor, dia, tipo=None, origin="bling", frete=0.0, status="registrada", **kw):
    v = {"id": id, "lead_id": lead, "value": valor, "freight": frete, "sold_at": dia + "T15:00:00Z",
         "status": status, "origin": origin, "tipo": tipo, "bling_situacao_nome": None}
    v.update(kw)
    return v


TABLES = {
    "leads": [
        # Terceirização: um kit (e uma venda fora dos 90 dias) e um pedido com recompra
        _lead("K", "2026-09-05T15:00:00Z", segmento="atacado", **_g("terceirizacao")),
        _lead("P", "2026-09-10T15:00:00Z", segmento="private_label", **_g("terceirizacao")),
        # Atacado: reclassificado à mão para private label (o maior pedido, com cópia manual)
        _lead("R", "2026-09-12T15:00:00Z", segmento="private_label", segmento_fonte="manual",
              **_g("atacado_lp")),
        # Atacado: venda manual sem tipo
        _lead("S", "2026-09-15T15:00:00Z", **_g("atacado_lp")),
        # Atacado: cliente antigo pela venda anterior à entrada, e cliente antigo marcado
        _lead("X", "2026-09-16T15:00:00Z", **_g("atacado_lp")),
        _lead("Y", "2026-09-17T15:00:00Z", ja_era_cliente=True, **_g("atacado_lp")),
        # Atacado: só venda cancelada (pelo status e pela situação do Bling)
        _lead("C1", "2026-09-18T15:00:00Z", **_g("atacado_lp")),
        # Meta PL pelo anúncio: repasse e orçamento, nenhuma venda
        _lead("M", "2026-09-20T15:00:00Z", segmento="consumo", meta_ad_id="ad3"),
        # importado do Bling: não é lead de marketing
        _lead("I", "2026-09-21T15:00:00Z", origem_cadastro="bling_import", **_g("terceirizacao")),
        # entrou depois do período: fora da coorte, mesmo comprando
        _lead("O", "2026-10-05T15:00:00Z", **_g("terceirizacao")),
    ],
    "sales": [
        _venda("k1", "K", 130.0, "2026-09-07", tipo="kit", frete=10.0),
        _venda("k2", "K", 400.0, "2026-12-05", tipo="pedido"),          # 91 dias: fora
        _venda("p1", "P", 3000.0, "2026-09-20", tipo="pedido", frete=100.0),
        _venda("p2", "P", 1000.0, "2026-11-01", tipo="pedido"),          # recompra
        _venda("r1", "R", 8000.0, "2026-09-30", tipo="pedido"),
        _venda("r2", "R", 8000.0, "2026-10-02", tipo=None, origin="manual"),  # repete r1
        _venda("s1", "S", 500.0, "2026-09-25", tipo=None, origin="manual"),
        _venda("x0", "X", 300.0, "2026-08-01", tipo="pedido"),           # antes da entrada
        _venda("x1", "X", 700.0, "2026-09-20", tipo="pedido"),
        _venda("c1", "C1", 999.0, "2026-09-25", tipo="pedido", status="cancelada"),
        _venda("c2", "C1", 888.0, "2026-09-26", tipo="pedido", bling_situacao_nome="Cancelado"),
        _venda("i1", "I", 600.0, "2026-09-22", tipo="pedido"),
        _venda("o1", "O", 900.0, "2026-10-06", tipo="pedido"),
    ],
    "lead_events": [
        {"id": "e1", "lead_id": "P", "event_type": "repasse", "occurred_at": "2026-09-11T12:00:00Z"},
        {"id": "e2", "lead_id": "M", "event_type": "repasse", "occurred_at": "2026-09-21T12:00:00Z"},
    ],
    "quotes": [
        {"id": "q1", "lead_id": "P", "status": "rascunho"},
        {"id": "q2", "lead_id": "M", "status": "rascunho"},
    ],
    "ad_spend": [
        {"id": 1, "platform": "google", "campaign_id": "111", "campaign_name": "Terceirizacao", "cost": 1000.0, "date": "2026-09-10"},
        {"id": 2, "platform": "google", "campaign_id": "111", "campaign_name": "Terceirizacao", "cost": 300.0, "date": "2026-10-10"},
        {"id": 3, "platform": "google", "campaign_id": "222", "campaign_name": "Atacado LP", "cost": 2000.0, "date": "2026-09-10"},
        {"id": 4, "platform": "meta", "campaign_id": "333", "campaign_name": "PL | WA", "cost": 500.0, "date": "2026-09-10"},
        {"id": 5, "platform": "meta", "campaign_id": "444", "campaign_name": "Branding", "cost": 300.0, "date": "2026-09-10"},
    ],
    "meta_ad_campaigns": [{"ad_id": "ad3", "campaign_id": "333"}],
}

HOJE = date(2026, 12, 7)


def _rodar(monkeypatch, tables=TABLES, date_from="2026-09-01", date_to="2026-09-30", **kw):
    sb = _SB(tables)
    monkeypatch.setattr(tc, "get_supabase", lambda: sb)
    out = tc.traffic_cohort(date_from=date_from, date_to=date_to, hoje=HOJE, **kw)
    out["_sb"] = sb
    return out


def _linhas(rep, atribuicao="primeira"):
    return {(r["channel"], r["campaign"]): r for r in rep["por_atribuicao"][atribuicao]["rows"]}


# --- Regras puras de venda ----------------------------------------------------------------

def test_venda_manual_que_repete_o_bling_e_repetida():
    todas = [v for v in TABLES["sales"] if v["lead_id"] == "R"]
    r1, r2 = todas
    assert tc.venda_repetida(r2, todas) is True
    assert tc.venda_repetida(r1, todas) is False  # a do Bling fica


def test_manual_longe_no_tempo_ou_no_valor_nao_e_repetida():
    bling = _venda("b", "Z", 1000.0, "2026-09-01")
    longe = _venda("m1", "Z", 1000.0, "2026-09-20", origin="manual")   # 19 dias
    outro_valor = _venda("m2", "Z", 1200.0, "2026-09-03", origin="crm")  # 20% acima
    perto = _venda("m3", "Z", 1100.0, "2026-09-10", origin="crm")       # 10% e 9 dias
    todas = [bling, longe, outro_valor, perto]
    assert tc.venda_repetida(longe, todas) is False
    assert tc.venda_repetida(outro_valor, todas) is False
    assert tc.venda_repetida(perto, todas) is True


def test_vendas_do_lead_separa_primeira_compra_recompra_e_janela():
    lead = next(l for l in TABLES["leads"] if l["id"] == "P")
    out = tc.vendas_do_lead(lead, [v for v in TABLES["sales"] if v["lead_id"] == "P"])
    assert out["cliente_antigo"] is False
    assert [(v["id"], v["primeira"]) for v in out["vendas"]] == [("p1", True), ("p2", False)]
    assert out["vendas"][0]["receita"] == 2900.0  # sem frete (D7)
    lead_k = next(l for l in TABLES["leads"] if l["id"] == "K")
    out_k = tc.vendas_do_lead(lead_k, [v for v in TABLES["sales"] if v["lead_id"] == "K"])
    assert [v["id"] for v in out_k["vendas"]] == ["k1"]  # a de 91 dias fica fora


def test_cliente_antigo_pela_venda_anterior_ou_pela_marca():
    x = next(l for l in TABLES["leads"] if l["id"] == "X")
    y = next(l for l in TABLES["leads"] if l["id"] == "Y")
    assert tc.vendas_do_lead(x, [v for v in TABLES["sales"] if v["lead_id"] == "X"])["cliente_antigo"] is True
    assert tc.vendas_do_lead(y, [])["cliente_antigo"] is True


def test_cancelada_pelo_status_ou_pela_situacao_do_bling_nao_conta():
    c = next(l for l in TABLES["leads"] if l["id"] == "C1")
    out = tc.vendas_do_lead(c, [v for v in TABLES["sales"] if v["lead_id"] == "C1"])
    assert out["vendas"] == []
    assert out["cliente_antigo"] is False


def test_tipo_da_venda():
    assert tc.tipo_da_venda({"tipo": "kit"}) == "kit"
    assert tc.tipo_da_venda({"tipo": "Pedido"}) == "pedido"
    assert tc.tipo_da_venda({"tipo": None}) == "sem_tipo"
    assert tc.tipo_da_venda({"tipo": "outro"}) == "sem_tipo"


def test_segmento_da_coorte():
    assert tc.segmento_da_coorte({"segmento": "Private Label"}) == "private_label"
    assert tc.segmento_da_coorte({"segmento": None}) == "sem_segmento"
    assert tc.segmento_da_coorte({"segmento": "secretaria"}) == "sem_segmento"


# --- Relatório (I/O com banco falso) ------------------------------------------------------

def test_linha_com_kit_pedido_e_recompra(monkeypatch):
    t = _linhas(_rodar(monkeypatch))[("Google Ads", "Terceirizacao")]
    assert (t["leads"], t["repasse"], t["orcamento"], t["clientes_antigos"]) == (2, 1, 1, 0)
    assert (t["compradores"], t["compradores_kit"], t["compradores_pedido"], t["compradores_sem_tipo"]) == (2, 1, 1, 0)
    assert (t["receita_kit"], t["receita_pedido"], t["receita_sem_tipo"]) == (120.0, 3900.0, 0.0)
    assert (t["receita_primeira_compra"], t["receita_recompra"]) == (3020.0, 1000.0)
    assert (t["receita"], t["vendas"], t["maior_pedido"]) == (4020.0, 3, 2900.0)
    # gasto só do período da coorte (os R$ 300 de outubro ficam fora)
    assert t["investimento"] == 1000.0
    assert t["roas"] == 4.02 and t["roas_sem_maior_pedido"] == 1.12


def test_segmento_dentro_da_campanha(monkeypatch):
    t = _linhas(_rodar(monkeypatch))[("Google Ads", "Terceirizacao")]
    seg = t["segmentos"]
    assert (seg["atacado"]["leads"], seg["atacado"]["receita"], seg["atacado"]["compradores_kit"]) == (1, 120.0, 1)
    assert (seg["private_label"]["leads"], seg["private_label"]["receita"]) == (1, 3900.0)
    assert seg["private_label"]["receita_recompra"] == 1000.0
    assert set(seg) == {"atacado", "private_label"}  # só os segmentos com lead


def test_reclassificado_a_mao_repetida_cliente_antigo_e_sem_tipo(monkeypatch):
    a = _linhas(_rodar(monkeypatch))[("Google Ads", "Atacado LP")]
    # X (venda antes da entrada) e Y (marcado) são clientes antigos: fora de Leads e do retorno
    assert (a["leads"], a["clientes_antigos"]) == (3, 2)
    assert a["vendas_repetidas"] == 1  # a cópia manual do pedido de R$ 8.000
    assert (a["compradores"], a["compradores_pedido"], a["compradores_sem_tipo"]) == (2, 1, 1)
    assert (a["receita_pedido"], a["receita_sem_tipo"], a["receita"]) == (8000.0, 500.0, 8500.0)
    assert a["investimento"] == 2000.0
    assert a["roas"] == 4.25 and a["roas_sem_maior_pedido"] == 0.25
    seg = a["segmentos"]
    # o lead que o João mudou para private label aparece em private label DENTRO da campanha de atacado
    assert (seg["private_label"]["leads"], seg["private_label"]["receita"]) == (1, 8000.0)
    assert (seg["sem_segmento"]["leads"], seg["sem_segmento"]["receita"]) == (2, 500.0)


def test_campanha_sem_venda_e_campanha_so_com_gasto(monkeypatch):
    linhas = _linhas(_rodar(monkeypatch))
    pl = linhas[("Meta Ads", "PL | WA")]
    assert (pl["leads"], pl["repasse"], pl["orcamento"], pl["compradores"], pl["receita"]) == (1, 1, 1, 0, 0.0)
    assert pl["investimento"] == 500.0 and pl["roas"] == 0.0 and pl["roas_sem_maior_pedido"] == 0.0
    assert pl["segmentos"]["consumo"]["leads"] == 1
    br = linhas[("Meta Ads", "Branding")]
    assert (br["leads"], br["investimento"], br["roas"]) == (0, 300.0, 0.0)


def test_totais_subtotais_e_quem_fica_fora(monkeypatch):
    rep = _rodar(monkeypatch)
    parte = rep["por_atribuicao"]["primeira"]
    tot = parte["total"]
    # I (importado) e O (entrou depois) não entram; X e Y contam só como clientes antigos
    assert (tot["leads"], tot["clientes_antigos"], tot["compradores"]) == (6, 2, 4)
    assert tot["receita"] == 12520.0 and tot["investimento"] == 3800.0
    assert tot["roas"] == round(12520.0 / 3800.0, 2)
    assert tot["roas_sem_maior_pedido"] == round((12520.0 - 8000.0) / 3800.0, 2)
    g = parte["channel_subtotals"]["Google Ads"]
    assert (g["leads"], g["receita"], g["investimento"], g["roas"]) == (5, 12520.0, 3000.0, 4.17)
    assert parte["channel_subtotals"]["Meta Ads"]["investimento"] == 800.0


def test_cabecalho_da_coorte_e_selo_cedo_para_julgar(monkeypatch):
    rep = _rodar(monkeypatch)
    c = rep["coorte"]
    assert (c["de"], c["ate"], c["janela_dias"]) == ("2026-09-01", "2026-09-30", 90)
    assert c["idade_dias"] == 68 and c["cedo_para_julgar"] is False
    assert c["gasto_desde"] == {"Google Ads": "2026-07-10", "Meta Ads": "2026-07-18"}
    novo = _rodar(monkeypatch, date_from="2026-11-01", date_to="2026-11-30")["coorte"]
    assert novo["idade_dias"] == 7 and novo["cedo_para_julgar"] is True


def test_periodo_preset_vira_datas_e_atribuicao_padrao_e_a_ultima(monkeypatch):
    rep = _rodar(monkeypatch, date_from=None, date_to=None, period="90d")
    assert rep["coorte"]["de"] == "2026-09-09" and rep["coorte"]["ate"] == "2026-12-07"
    # H47 (Rafael, 07/12): padrão = última origem, como a tabela de hoje; a primeira fica no seletor
    assert rep["atribuicao"] == "ultima"
    assert set(rep["por_atribuicao"]) == {"primeira", "ultima"}


def test_le_em_paginas_alem_de_1000_leads(monkeypatch):
    muitos = [_lead(f"L{i:04d}", "2026-09-10T15:00:00Z", **_g("terceirizacao")) for i in range(1105)]
    tables = {**TABLES, "leads": muitos, "sales": [_venda("v", "L1104", 200.0, "2026-09-12", tipo="kit")]}
    rep = _rodar(monkeypatch, tables=tables)
    t = _linhas(rep)[("Google Ads", "Terceirizacao")]
    assert t["leads"] == 1105
    assert t["receita"] == 200.0  # a venda do último lead, que estaria na 2ª página


def test_falha_no_banco_devolve_relatorio_vazio(monkeypatch):
    def _explode():
        raise RuntimeError("banco fora")
    monkeypatch.setattr(tc, "get_supabase", _explode)
    rep = tc.traffic_cohort(date_from="2026-09-01", date_to="2026-09-30", hoje=HOJE)
    assert rep["por_atribuicao"]["primeira"]["rows"] == []
    assert rep["erro"] is True


# --- A tabela de hoje não muda ------------------------------------------------------------

def test_tabela_por_campanha_resolve_a_campanha_como_antes(monkeypatch):
    """A resolução da campanha saiu de build_campaign_report para resolver_campanha; a tabela
    do modo lead tem de dar o mesmo resultado."""
    sb = _SB(TABLES)
    monkeypatch.setattr(tr, "get_supabase", lambda: sb)
    rep = tr.traffic_report(mode="lead", date_from="2026-09-01", date_to="2026-09-30")
    linhas = {(r["channel"], r["campaign"]): r for r in rep["rows"]}
    assert linhas[("Google Ads", "Terceirizacao")]["leads"] == 2
    assert linhas[("Google Ads", "Atacado LP")]["leads"] == 4  # a tabela de hoje tira só o Y (marcado)
    assert linhas[("Meta Ads", "PL | WA")]["leads"] == 1
    assert linhas[("Meta Ads", "Branding")]["investimento"] == 300.0


def test_resolver_campanha_puro():
    campaigns = {"Google Ads": tr._index_campaigns(
        [{"campaign_id": "111", "campaign_name": "Terceirizacao", "cost": 1.0}])}
    lead = _lead("K", "2026-09-05T15:00:00Z", **_g("terceirizacao"))
    canal, chave, rotulo, cid = tr.resolver_campanha(lead, campaigns, {}, {})
    assert (canal, chave, rotulo, cid) == ("Google Ads", ("Google Ads", "id:111"), "Terceirizacao", "111")
    solto = _lead("Z", "2026-09-05T15:00:00Z", **_g("outra"))
    assert tr.resolver_campanha(solto, campaigns, {}, {})[2] == "(não atribuído) · outra"


# --- Rota ---------------------------------------------------------------------------------

def test_rota_coorte_exige_admin_e_repassa_parametros(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    import app.campaigns.traffic_router as rotas

    chamadas = []
    monkeypatch.setattr(rotas, "traffic_cohort", lambda **kw: chamadas.append(kw) or {"ok": True})
    app = FastAPI()
    app.include_router(rotas.router)
    cli = TestClient(app)
    assert cli.get("/api/traffic/coorte").status_code == 401
    app.dependency_overrides[rotas.exigir_admin] = lambda: "admin@x.com"
    r = cli.get("/api/traffic/coorte?period=90d&date_from=2026-09-01&date_to=2026-09-30")
    assert r.status_code == 200 and r.json() == {"ok": True}
    assert chamadas == [{"period": "90d", "date_from": "2026-09-01", "date_to": "2026-09-30"}]
