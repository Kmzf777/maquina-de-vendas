"""S3a: card que fecha como Ganho na Degustação abre a Reposição do SEGMENTO (K1, E17).

Nos funis antigos o destino da Reposição sai do funil de origem (Atacado → Reposição Atacado).
A Degustação é um funil só para os dois segmentos: o destino sai do segmento do card; sem ele,
do segmento do lead; sem nenhum, de `SEGMENTO_REPOSICAO_SEM_SEGMENTO` (pendente de confirmação
do Rafael: por ora "atacado").
"""
import pytest

import app.leads.reposicao as rep

RA = "79e35e6b-01d1-482a-bdf0-64c733ff1ca4"
RP = "9c027143-72f6-42d6-861f-a494ba5bbb4f"


@pytest.fixture
def criados(monkeypatch):
    chamadas = []

    def fake(lead_id, title, category=None, **kw):
        chamadas.append({"lead_id": lead_id, "title": title, **kw})
        return {"id": "novo"}
    monkeypatch.setattr(rep, "create_deal", fake)
    monkeypatch.setattr(rep, "_pipeline_de_origem", lambda _d: rep.PIPELINE_DEGUSTACAO)
    return chamadas


def test_id_do_funil_e_fixo():
    assert rep.PIPELINE_DEGUSTACAO == "28512569-84d4-4319-ac3d-d4eef6843027"


def test_degustacao_nao_entra_no_mapa_por_origem():
    # O mapa por origem continua fechado: quem decide a Degustação é o segmento.
    assert rep.reposicao_pipeline_para(rep.PIPELINE_DEGUSTACAO) is None


@pytest.mark.parametrize("seg, destino", [("atacado", RA), ("private_label", RP),
                                          ("Private Label", RP)])
def test_destino_pelo_segmento(seg, destino):
    assert rep.reposicao_do_segmento(seg) == destino


@pytest.mark.parametrize("seg", [None, "", "exportacao", "consumo", "lixo"])
def test_sem_segmento_b2b_vale_a_constante(seg):
    assert rep.SEGMENTO_REPOSICAO_SEM_SEGMENTO == "atacado"
    assert rep.reposicao_do_segmento(seg) == RA


def test_trocar_a_constante_troca_o_destino(monkeypatch):
    monkeypatch.setattr(rep, "SEGMENTO_REPOSICAO_SEM_SEGMENTO", "private_label")
    assert rep.reposicao_do_segmento(None) == RP


@pytest.mark.parametrize("seg, destino", [("atacado", RA), ("private_label", RP), (None, RA)])
def test_ganho_na_degustacao_abre_reposicao_do_segmento_em_cliente_ativo(
        criados, monkeypatch, seg, destino):
    monkeypatch.setattr(rep, "_segmento_do_card_da_degustacao", lambda _l, _d: seg)
    rep.ensure_reposicao_deal("L1", deal_id="G1")
    (c,) = criados
    assert c["pipeline_id"] == destino
    assert c["stage_key"] == "novo"              # "Cliente Ativo"
    assert c["dedupe_open"] is True and c["dedupe_pipeline_id"] == destino


def test_erro_ao_ler_o_segmento_nao_levanta_e_cai_na_constante(criados, monkeypatch):
    def boom(_l, _d):
        raise RuntimeError("banco fora")
    monkeypatch.setattr(rep, "_segmento_do_card_da_degustacao", boom)
    rep.ensure_reposicao_deal("L1", deal_id="G1")
    assert criados[0]["pipeline_id"] == RA


def test_funis_antigos_seguem_pelo_mapa_de_origem(monkeypatch):
    chamadas = []
    monkeypatch.setattr(rep, "create_deal", lambda *a, **k: chamadas.append(k) or {"id": "n"})
    monkeypatch.setattr(rep, "_pipeline_de_origem",
                        lambda _d: "24fb6ce8-6b7b-4612-970d-8debb8c041b7")
    monkeypatch.setattr(rep, "_segmento_do_card_da_degustacao",
                        lambda _l, _d: pytest.fail("não é da Degustação"))
    rep.ensure_reposicao_deal("L1", deal_id="D1")
    assert chamadas[0]["pipeline_id"] == RP
