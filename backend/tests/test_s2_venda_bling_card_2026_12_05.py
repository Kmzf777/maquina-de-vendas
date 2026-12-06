"""Venda do Bling × card (S2, 05/12/2026).

Parte 1 (decisão 44, F8): a LIGAÇÃO que faltava testar. A validação de 04/12 tirou a chamada de
`fechar_card_por_venda` do webhook do Bling e nenhum teste acusou (mutações M11b e M28): os
testes do webhook trocavam a função por um dublê e não olhavam o que ela recebia. Aqui o que se
confere é o que o webhook e a importação CHAMAM, com o pedido que o Bling devolve.

Parte 2 (decisões G1 e KIT, 04/12/2026, e E2, 05/12/2026): QUALQUER venda que tenha um kit
degustação não fecha o card como Ganho e não abre card de Reposição, mesmo com outro produto
junto (palavras do Rafael: "qualquer venda que tenha um kit degustação"). A venda é gravada do
mesmo jeito (é de `sales` que a compra segue para a Meta e o Google).

Parte 3 (decisão E4, 05/12/2026): a mesma regra no pedido criado pelo CRM (`create_order`).
"""
import asyncio
from datetime import datetime, timedelta, timezone

import pytest

import app.bling.pedido_import as pi
import app.bling.webhook_processor as wp

KIT_DEFAULT_1, KIT_DEFAULT_2 = 16637692216, 16658150270
KIT_SECUNDARIA_1, KIT_SECUNDARIA_2 = 16697411791, 16701798396
KIT_PERSONALIZADO = 16719862354   # entrou na lista em 06/12/2026, por decisão do Rafael
OS_QUATRO = (KIT_DEFAULT_1, KIT_DEFAULT_2, KIT_SECUNDARIA_1, KIT_SECUNDARIA_2, KIT_PERSONALIZADO)
CAFE = {"produto": {"id": 123}, "codigo": "CAN-250", "descricao": "Café Clássico 250g",
        "quantidade": 10, "valor": 26.7, "desconto": 0}


def _kit(produto_id=KIT_DEFAULT_1, descricao="KIT DEGUSTAÇÃO 1°"):
    return {"produto": {"id": produto_id}, "codigo": "KIT", "descricao": descricao,
            "quantidade": 1, "valor": 85, "desconto": 0}


def _pedido(itens, dias_atras=1):
    data = (datetime.now(timezone.utc) - timedelta(days=dias_atras)).date().isoformat()
    return {"id": 555, "numero": 77, "data": data, "total": 267.0, "contato": {"id": 9},
            "situacao": {"id": 6}, "itens": list(itens)}


class _Registro:
    def __init__(self):
        self.vendas, self.fechar, self.reposicao = [], [], []


def _webhook(monkeypatch, pedido, *, ja_existia=False, lead="L1", card="D-GANHO"):
    reg = _Registro()

    class Cli:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_a):
            return False

        async def get(self, _path):
            return {"data": pedido}

    async def nada(*_a, **_k):
        return None

    async def lead_fn(*_a):
        return lead

    async def upsert(pedido, lead_id, event_date, account):
        reg.vendas.append((pedido["id"], lead_id, account))
        return "SALE-1"

    def fechar(sale_id):
        reg.fechar.append(sale_id)
        return {"acao": "fechado" if card else "sem_segmento", "deal_id": card}

    monkeypatch.setattr(wp, "_new_client", lambda a: Cli())
    monkeypatch.setattr(wp, "_last_event_date", nada)
    monkeypatch.setattr(wp, "_contact_row", lambda a, c: {"id": 9})
    monkeypatch.setattr(wp, "_resolve_lead", lead_fn)
    monkeypatch.setattr(wp, "upsert_from_bling", upsert)
    monkeypatch.setattr(wp, "_venda_ja_existia", lambda a, o: ja_existia)
    monkeypatch.setattr(wp, "fechar_card_por_venda", fechar)
    monkeypatch.setattr(wp, "garantir_reposicao_apos_venda",
                        lambda lead_id, deal_id=None: reg.reposicao.append((lead_id, deal_id)))
    evento = {"event_id": "E1", "event": "order.created", "account": "default"}
    assert asyncio.run(wp._handle_order(evento, {"data": {"id": 555}})) == "done"
    return reg


def _importacao(monkeypatch, pedido, *, ja_existia=False, card="D-GANHO", pos_venda=True):
    reg = _Registro()

    class Cli:
        async def get(self, _path, params=None):
            return {"data": pedido}

    async def lead(cli, conta, pedido):
        return "L1"

    async def upsert(pedido, lead_id, event_date, account):
        reg.vendas.append((pedido["id"], lead_id, account))
        return "SALE-1"

    def fechar(sale_id):
        reg.fechar.append(sale_id)
        return {"acao": "fechado" if card else "sem_segmento", "deal_id": card}

    monkeypatch.setattr(pi, "lead_do_pedido", lead)
    monkeypatch.setattr(pi, "upsert_from_bling", upsert)
    monkeypatch.setattr(pi, "_venda_ja_existia", lambda conta, order_id: ja_existia)
    monkeypatch.setattr(pi, "fechar_card_por_venda", fechar)
    monkeypatch.setattr(pi, "garantir_reposicao_apos_venda",
                        lambda lead_id, deal_id=None: reg.reposicao.append((lead_id, deal_id)))
    asyncio.run(pi.importar_pedido(Cli(), "default", 555, pos_venda=pos_venda))
    return reg


CAMINHOS = pytest.mark.parametrize("caminho", [_webhook, _importacao], ids=["webhook", "importacao"])


# ── Parte 1: a ligação da decisão 44 ─────────────────────────────────────────────────

@CAMINHOS
def test_venda_nova_e_recente_fecha_o_card_com_a_venda_gravada(monkeypatch, caminho):
    reg = caminho(monkeypatch, _pedido([CAFE]))
    assert reg.vendas == [(555, "L1", "default")]
    assert reg.fechar == ["SALE-1"], "a venda gravada tem de chegar a fechar_card_por_venda"


@CAMINHOS
def test_o_card_fechado_e_a_origem_da_reposicao(monkeypatch, caminho):
    reg = caminho(monkeypatch, _pedido([CAFE]), card="D-GANHO")
    assert reg.reposicao == [("L1", "D-GANHO")]


@CAMINHOS
def test_sem_card_fechado_a_reposicao_usa_o_deal_de_origem_do_lead(monkeypatch, caminho):
    reg = caminho(monkeypatch, _pedido([CAFE]), card=None)
    assert reg.fechar == ["SALE-1"] and reg.reposicao == [("L1", None)]


@CAMINHOS
def test_venda_que_ja_existia_nao_mexe_em_card(monkeypatch, caminho):
    reg = caminho(monkeypatch, _pedido([CAFE]), ja_existia=True)
    assert reg.vendas and reg.fechar == [] and reg.reposicao == []


@CAMINHOS
def test_venda_antiga_nao_mexe_em_card(monkeypatch, caminho):
    reg = caminho(monkeypatch, _pedido([CAFE], dias_atras=10))
    assert reg.vendas and reg.fechar == [] and reg.reposicao == []


def test_webhook_sem_lead_nao_mexe_em_card(monkeypatch):
    reg = _webhook(monkeypatch, _pedido([CAFE]), lead=None)
    assert reg.vendas == [(555, None, "default")] and reg.fechar == [] and reg.reposicao == []


def test_importacao_sem_pos_venda_nao_mexe_em_card(monkeypatch):
    reg = _importacao(monkeypatch, _pedido([CAFE]), pos_venda=False)
    assert reg.vendas and reg.fechar == [] and reg.reposicao == []


# ── Parte 2: kit degustação (decisões G1 e KIT) ──────────────────────────────────────

@CAMINHOS
@pytest.mark.parametrize("produto_id", OS_QUATRO)
def test_venda_de_kit_nao_fecha_card_nem_abre_reposicao(monkeypatch, caminho, produto_id):
    reg = caminho(monkeypatch, _pedido([_kit(produto_id)]))
    assert reg.fechar == [], "G1: venda de kit não fecha o card como Ganho"
    assert reg.reposicao == [], "G1: venda de kit não cria card de Reposição"


@CAMINHOS
def test_venda_de_kit_e_gravada_do_mesmo_jeito(monkeypatch, caminho):
    # A compra vai à Meta e ao Google a partir de `sales` (conversions/sweep): a venda de kit
    # continua sendo gravada com o lead, igual a qualquer outra.
    reg = caminho(monkeypatch, _pedido([_kit()]))
    assert reg.vendas == [(555, "L1", "default")]


@CAMINHOS
def test_dois_kits_no_mesmo_pedido_ainda_e_venda_de_kit(monkeypatch, caminho):
    reg = caminho(monkeypatch, _pedido([_kit(KIT_DEFAULT_1), _kit(KIT_DEFAULT_2)]))
    assert reg.fechar == [] and reg.reposicao == []


@CAMINHOS
@pytest.mark.parametrize("itens", [[_kit(), CAFE], [CAFE, _kit(KIT_SECUNDARIA_2)], [CAFE, CAFE, _kit()]],
                         ids=["kit+cafe", "cafe+kit", "cafe+cafe+kit"])
def test_kit_junto_com_outro_produto_tambem_nao_fecha_card(monkeypatch, caminho, itens):
    # E2 (05/12/2026): "qualquer venda que tenha um kit degustação".
    reg = caminho(monkeypatch, _pedido(itens))
    assert reg.vendas == [(555, "L1", "default")]
    assert reg.fechar == [] and reg.reposicao == []


@CAMINHOS
@pytest.mark.parametrize("produto_id", [16536419853, 9256328993, None])
def test_descricao_de_kit_nao_decide(monkeypatch, caminho, produto_id):
    # KIT: só os ids da lista. Os dois ids antigos e o item sem id, mesmo com "Kit Degustação"
    # na descrição, são venda comum.
    reg = caminho(monkeypatch, _pedido([_kit(produto_id, "Kit Degustação personalizado")]))
    assert reg.fechar == ["SALE-1"] and reg.reposicao == [("L1", "D-GANHO")]


@CAMINHOS
def test_pedido_sem_itens_nao_e_kit(monkeypatch, caminho):
    reg = caminho(monkeypatch, _pedido([]))
    assert reg.fechar == ["SALE-1"]


# ── Parte 3: pedido criado pelo CRM (decisão E4) ─────────────────────────────────────

import app.bling.orders as orders
from app.leads import reposicao


class _Q:
    def __init__(self, sb, tabela):
        self.sb, self.tabela = sb, tabela

    def __getattr__(self, _nome):
        return lambda *a, **k: self

    def insert(self, linhas):
        self.sb.inserts.setdefault(self.tabela, []).append(linhas)
        return self

    def execute(self):
        return type("R", (), {"data": [{"id": "SALE-1"}]})()


class _SB:
    def __init__(self):
        self.inserts = {}

    def table(self, nome):
        return _Q(self, nome)


class _ClienteCRM:
    async def post(self, path, json=None):
        return {"data": {"id": 999}}

    async def get(self, path, params=None):
        return {"data": {"id": 999, "numero": 1, "situacao": {"id": 6}}}


def _item(produto_id, descricao="Item"):
    return {"bling_product_id": produto_id, "descricao": descricao, "quantidade": 1,
            "valor_unitario": 85, "desconto_percentual": 0}


def _pedido_pelo_crm(monkeypatch, itens, deal_id="D1"):
    sb = _SB()
    movidos, reposicoes = [], []
    monkeypatch.setattr(orders, "get_supabase", lambda: sb)
    monkeypatch.setattr(orders.config, "account", lambda _a: orders.config.BlingAccount(
        key="default", label="default", client_id="", client_secret="", store_id=None, situacao_id=None))
    monkeypatch.setattr(orders, "_move_deal_to_won", lambda d: movidos.append(d) or True)
    monkeypatch.setattr(orders, "_deal_de_origem_do_lead", lambda _l: "D-ORIGEM")
    monkeypatch.setattr(reposicao, "ensure_reposicao_deal",
                        lambda lead_id, deal_id=None: reposicoes.append((lead_id, deal_id)))
    out = asyncio.run(orders.create_order(
        _ClienteCRM(), lead_id="L1", deal_id=deal_id, contact_id=5, sold_at="2026-12-05", sold_by=None,
        itens=itens, payment={"method_id": 1, "terms": [0]}, seller_id=None))
    return out, movidos, reposicoes, sb


def test_pedido_comum_pelo_crm_fecha_o_card_e_abre_reposicao(monkeypatch):
    out, movidos, reposicoes, _sb = _pedido_pelo_crm(monkeypatch, [_item(123, "Café")])
    assert out["sale_id"] == "SALE-1" and movidos == ["D1"] and reposicoes == [("L1", "D1")]


@pytest.mark.parametrize("itens", [[_item(KIT_DEFAULT_1)], [_item(KIT_SECUNDARIA_1), _item(123, "Café")]],
                         ids=["so-kit", "kit+cafe"])
@pytest.mark.parametrize("deal_id", ["D1", None], ids=["com-card", "sem-card"])
def test_pedido_com_kit_pelo_crm_nao_fecha_card_nem_abre_reposicao(monkeypatch, itens, deal_id):
    out, movidos, reposicoes, sb = _pedido_pelo_crm(monkeypatch, itens, deal_id=deal_id)
    assert movidos == [] and reposicoes == []
    # o pedido existe e a venda foi gravada: é de `sales` que a compra segue para as plataformas
    assert out["bling_order_id"] == 999 and out["sale_id"] == "SALE-1"
    assert len(sb.inserts["sales"]) == 1 and len(sb.inserts["sale_items"]) == 1


def test_descricao_de_kit_no_pedido_pelo_crm_nao_decide(monkeypatch):
    _out, movidos, reposicoes, _sb = _pedido_pelo_crm(monkeypatch, [_item(16536419853, "Kit Degustação")])
    assert movidos == ["D1"] and reposicoes == [("L1", "D1")]
