"""Venda do Bling × card (S2, 05/12/2026).

Parte 1 (decisão 44, F8): a LIGAÇÃO que faltava testar. A validação de 04/12 tirou a chamada de
`fechar_card_por_venda` do webhook do Bling e nenhum teste acusou (mutações M11b e M28): os
testes do webhook trocavam a função por um dublê e não olhavam o que ela recebia. Aqui o que se
confere é o que o webhook e a importação CHAMAM, com o pedido que o Bling devolve.

Parte 2 (decisões G1 e KIT, 04/12/2026): venda só de kit degustação não fecha o card como Ganho
e não abre card de Reposição; a venda é gravada do mesmo jeito (é de `sales` que a compra segue
para a Meta e o Google).
"""
import asyncio
from datetime import datetime, timedelta, timezone

import pytest

import app.bling.pedido_import as pi
import app.bling.webhook_processor as wp

KIT_DEFAULT_1, KIT_DEFAULT_2 = 16637692216, 16658150270
KIT_SECUNDARIA_1, KIT_SECUNDARIA_2 = 16697411791, 16701798396
OS_QUATRO = (KIT_DEFAULT_1, KIT_DEFAULT_2, KIT_SECUNDARIA_1, KIT_SECUNDARIA_2)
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
def test_venda_so_de_kit_nao_fecha_card_nem_abre_reposicao(monkeypatch, caminho, produto_id):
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
def test_kit_junto_com_outro_produto_e_pedido_de_verdade(monkeypatch, caminho):
    # K1: o lead sai da degustação "no primeiro pedido com item que não seja kit".
    reg = caminho(monkeypatch, _pedido([_kit(), CAFE]))
    assert reg.fechar == ["SALE-1"] and reg.reposicao == [("L1", "D-GANHO")]


@CAMINHOS
@pytest.mark.parametrize("produto_id", [16536419853, 9256328993, 16719862354, None])
def test_descricao_de_kit_nao_decide(monkeypatch, caminho, produto_id):
    # KIT: só os quatro ids. Os três ids antigos e o item sem id, mesmo com "Kit Degustação"
    # na descrição, são venda comum.
    reg = caminho(monkeypatch, _pedido([_kit(produto_id, "Kit Degustação personalizado")]))
    assert reg.fechar == ["SALE-1"] and reg.reposicao == [("L1", "D-GANHO")]


@CAMINHOS
def test_pedido_sem_itens_nao_e_kit(monkeypatch, caminho):
    reg = caminho(monkeypatch, _pedido([]))
    assert reg.fechar == ["SALE-1"]
