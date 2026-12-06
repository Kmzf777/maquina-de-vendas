"""S3a: ligações do funil de Degustação nos caminhos da venda (webhook, importação, pedido pelo
CRM, venda manual e orçamento). Entra junto com o commit das ligações, depois do deploy conjunto.
"""
import asyncio

import pytest

import app.automation.triggers as tg
import app.leads.card_comercial as cc
import app.leads.degustacao as dg
import app.leads.reposicao as rep


def test_orcamento_de_quem_esta_na_degustacao_usa_o_card_da_degustacao():
    assert cc.PIPELINE_DEGUSTACAO == rep.PIPELINE_DEGUSTACAO
    cards = [{"id": "J", "pipeline_id": cc.PIPELINE_JOAO_ATACADO, "etapa_key": "respondeu",
              "closed_at": None, "created_at": "2026-12-01"},
             {"id": "G", "pipeline_id": cc.PIPELINE_DEGUSTACAO, "etapa_key": "kit_enviado",
              "closed_at": None, "created_at": "2026-11-01"}]
    assert cc.escolher_card_aberto(cards, cc.FUNIS_ORCAMENTO)["id"] == "G"


def test_venda_nao_fecha_card_da_degustacao_pelo_caminho_antigo():
    # A saída da Degustação é de `degustacao.apos_venda`; o fechamento genérico não a enxerga.
    assert cc.PIPELINE_DEGUSTACAO not in cc.FUNIS_PROSPECCAO


@pytest.fixture
def gatilho(monkeypatch):
    e = {"reposicao": [], "acao": "nada"}
    monkeypatch.setattr(tg, "ensure_reposicao_deal",
                        lambda lead, deal_id=None: e["reposicao"].append((lead, deal_id)))
    monkeypatch.setattr(dg, "apos_venda", lambda _s: {"acao": e["acao"], "deal_id": None})
    return e


def _venda_manual(tipo):
    asyncio.run(tg.fire_trigger("sale_created", "L1", {"sale_id": "S1", "deal_id": "D1", "tipo": tipo}))


@pytest.mark.parametrize("acao", ["entrou_movido", "entrou_criado", "ja_na_degustacao",
                                  "ja_cliente", "venda_sem_tipo", "funil_ausente", "erro"])
def test_venda_manual_de_kit_nunca_abre_reposicao(gatilho, acao):
    gatilho["acao"] = acao
    _venda_manual("kit")
    assert gatilho["reposicao"] == []


def test_venda_manual_de_pedido_segue_abrindo_reposicao(gatilho):
    _venda_manual("pedido")
    assert gatilho["reposicao"] == [("L1", "D1")]


def test_pedido_que_tira_da_degustacao_nao_abre_reposicao_duas_vezes(gatilho):
    gatilho["acao"] = "saiu"
    _venda_manual("pedido")
    assert gatilho["reposicao"] == []


def test_resposta_do_lead_tira_o_card_de_kit_enviado():
    from app.leads import service
    assert "kit_enviado" in service._REPLY_ADVANCE_FROM_KEYS
