"""F8, decisões 44 e 45 (30/11/2026): venda fecha o card, orçamento vincula o card.

O banco é trocado inteiro pelas funções de módulo de `card_comercial` (mesmo estilo de
`test_quotes_router.py`): o que fica sob teste é a DECISÃO de qual card mexer.
"""
import pytest

import app.leads.card_comercial as cc

JA = cc.PIPELINE_JOAO_ATACADO
JP = cc.PIPELINE_JOAO_PL
VA = cc.PIPELINE_VALERIA_ATACADO
RA = cc.PIPELINE_JOAO_REPOSICAO_ATACADO
FRIOS = "a9487d77-ae93-42fe-89b8-9747d5e9cdf4"


def card(id_, funil, etapa="respondeu", criado="2026-11-01", fechado=None):
    return {"id": id_, "pipeline_id": funil, "stage_id": f"s-{etapa}", "etapa_key": etapa,
            "value": None, "closed_at": fechado, "created_at": criado}


@pytest.fixture
def db(monkeypatch):
    e = {"cards": [], "venda": None, "lead": {"id": "L1", "name": "Empório X",
                                               "segmento": "atacado"},
         "updates": [], "vinculos": [], "criados": [], "card": {"id": "D1", "closed_at": None}}
    monkeypatch.setattr(cc, "_cards_do_lead", lambda _l: list(e["cards"]))
    monkeypatch.setattr(cc, "_etapa_id", lambda funil, key: f"{funil[:4]}:{key}")
    monkeypatch.setattr(cc, "_atualizar_card", lambda d, c: e["updates"].append((d, c)))
    monkeypatch.setattr(cc, "_venda", lambda _s: e["venda"])
    monkeypatch.setattr(cc, "_vincular_venda", lambda s, d: e["vinculos"].append((s, d)))
    monkeypatch.setattr(cc, "_lead", lambda _l: e["lead"])
    monkeypatch.setattr(cc, "_card", lambda _d: e["card"])

    def _criar(lead_id, titulo, funil, etapa, segmento):
        e["criados"].append((lead_id, titulo, funil, etapa, segmento))
        return {"id": "NOVO"}
    monkeypatch.setattr(cc, "_criar_card", _criar)
    return e


def venda(**over):
    base = {"id": "S1", "lead_id": "L1", "deal_id": None, "value": 1234.5,
            "status": "ativa", "sold_at": "2026-11-28T12:00:00+00:00"}
    base.update(over)
    return base


# ── escolha do card ──────────────────────────────────────────────────────────────────
def test_card_do_joao_vence_o_da_valeria_mesmo_mais_antigo():
    cards = [card("v", VA, criado="2026-11-20"), card("j", JP, criado="2026-10-01")]
    assert cc.escolher_card_aberto(cards, cc.FUNIS_PROSPECCAO)["id"] == "j"


def test_no_mesmo_funil_vale_o_mais_novo():
    cards = [card("a", JA, criado="2026-10-01"), card("b", JA, criado="2026-11-01")]
    assert cc.escolher_card_aberto(cards, cc.FUNIS_PROSPECCAO)["id"] == "b"


@pytest.mark.parametrize("c", [
    card("x", JA, etapa="fechado_ganho"),
    card("x", JA, etapa="fechado_perdido"),
    card("x", JA, fechado="2026-11-01"),
    card("x", FRIOS),               # funil de importação nunca é escolhido
    card("x", RA),                  # Reposição não é prospecção
])
def test_card_fechado_ou_de_outro_funil_nao_e_escolhido(c):
    assert cc.escolher_card_aberto([c], cc.FUNIS_PROSPECCAO) is None


def test_em_atencao_conta_como_aberto():
    assert cc.escolher_card_aberto([card("x", JA, etapa="em_atencao")],
                                   cc.FUNIS_PROSPECCAO)["id"] == "x"


# ── decisão 44 ───────────────────────────────────────────────────────────────────────
def test_venda_fecha_o_card_aberto_com_valor_e_vincula(db):
    db["venda"] = venda()
    db["cards"] = [card("D1", JP)]
    r = cc.fechar_card_por_venda("S1")
    assert r == {"acao": "fechado", "deal_id": "D1"}
    (deal_id, campos), = db["updates"]
    assert deal_id == "D1"
    assert campos["stage_id"] == f"{JP[:4]}:fechado_ganho"
    assert campos["value"] == 1234.5
    assert campos["closed_at"] == "2026-11-28T12:00:00+00:00"
    assert db["vinculos"] == [("S1", "D1")]
    assert db["criados"] == []


def test_venda_sem_card_cria_um_ja_fechado_no_funil_do_segmento(db):
    db["venda"] = venda()
    db["lead"]["segmento"] = "private_label"
    r = cc.fechar_card_por_venda("S1")
    assert r == {"acao": "criado", "deal_id": "NOVO"}
    assert db["criados"] == [("L1", "Empório X - Venda", JP, "fechado_ganho", "private_label")]
    (deal_id, campos), = db["updates"]
    assert deal_id == "NOVO" and campos["value"] == 1234.5 and campos["closed_at"]
    assert db["vinculos"] == [("S1", "NOVO")]


def test_venda_de_lead_sem_segmento_b2b_nao_cria_card(db):
    """Consumidor do site também vira venda no Bling: não pode nascer card no funil do João."""
    db["venda"] = venda()
    db["lead"]["segmento"] = "consumo"
    assert cc.fechar_card_por_venda("S1") == {"acao": "sem_segmento", "deal_id": None}
    assert db["criados"] == [] and db["updates"] == [] and db["vinculos"] == []


def test_venda_cancelada_nao_mexe_em_card(db):
    db["venda"] = venda(status="cancelada")
    db["cards"] = [card("D1", JA)]
    assert cc.fechar_card_por_venda("S1")["acao"] == "cancelada"
    assert db["updates"] == []


def test_venda_ja_vinculada_e_idempotente(db):
    db["venda"] = venda(deal_id="D9")
    db["cards"] = [card("D1", JA)]
    assert cc.fechar_card_por_venda("S1") == {"acao": "ja_vinculada", "deal_id": "D9"}
    assert db["updates"] == [] and db["vinculos"] == []


def test_card_so_em_funil_de_importacao_cria_o_do_joao(db):
    db["venda"] = venda()
    db["cards"] = [card("F", FRIOS)]
    assert cc.fechar_card_por_venda("S1")["acao"] == "criado"
    assert all(d != "F" for d, _ in db["updates"])


def test_erro_de_banco_nunca_sobe(db, monkeypatch):
    def explode(_s):
        raise RuntimeError("banco fora")
    monkeypatch.setattr(cc, "_venda", explode)
    assert cc.fechar_card_por_venda("S1") == {"acao": "erro", "deal_id": None}
    assert cc.fechar_card_por_venda(None) == {"acao": "erro", "deal_id": None}


# ── decisão 45 ───────────────────────────────────────────────────────────────────────
def test_orcamento_respeita_o_card_que_a_tela_mandou(db):
    db["cards"] = [card("D1", JA)]
    assert cc.card_para_orcamento("L1", "DA-TELA") == "DA-TELA"


def test_orcamento_acha_o_card_aberto_do_joao(db):
    db["cards"] = [card("V", VA), card("D1", JA)]
    assert cc.card_para_orcamento("L1") == "D1"


def test_orcamento_de_recompra_usa_o_card_de_reposicao(db):
    db["cards"] = [card("R", RA, etapa="chamado_reposicao")]
    assert cc.card_para_orcamento("L1") == "R"


def test_orcamento_sem_card_cria_em_proposta_enviada(db):
    assert cc.card_para_orcamento("L1") == "NOVO"
    assert db["criados"] == [("L1", "Empório X - Orçamento", JA, "proposta_enviada", "atacado")]


@pytest.mark.parametrize("segmento", [None, "consumo", "exportacao"])
def test_orcamento_sem_card_e_sem_segmento_b2b_cria_no_joao_atacado(db, segmento):
    """N8 (Rafael, 30/11/2026): orçamento do João é B2B por definição. Sem segmento
    atacado/PL o card nasce em "João - Atacado / Proposta Enviada", sem categoria."""
    db["lead"]["segmento"] = segmento
    assert cc.card_para_orcamento("L1") == "NOVO"
    assert db["criados"] == [("L1", "Empório X - Orçamento", JA, "proposta_enviada", None)]


def test_venda_continua_sem_criar_card_para_lead_sem_segmento(db):
    """N7: a regra do orçamento NÃO vale para venda. Consumidor do site não vira card do João."""
    db["venda"] = venda()
    db["lead"]["segmento"] = None
    assert cc.fechar_card_por_venda("S1")["acao"] == "sem_segmento"
    assert db["criados"] == []


def test_valor_do_orcamento_vai_para_o_card_aberto(db):
    assert cc.gravar_valor_do_orcamento("D1", "850.40") is True
    (deal_id, campos), = db["updates"]
    assert deal_id == "D1" and campos["value"] == 850.4


def test_valor_do_orcamento_nao_reescreve_card_fechado(db):
    db["card"] = {"id": "D1", "closed_at": "2026-11-01"}
    assert cc.gravar_valor_do_orcamento("D1", 10) is False
    assert db["updates"] == []


# H37 (07/12/2026): orçamento só de kit não cria card; se o lead já tem um, vincula sem mover.
def test_h37_orcamento_sem_criar_e_sem_card_devolve_none(db):
    assert cc.card_para_orcamento("L1", criar=False) is None
    assert db["criados"] == []


def test_h37_orcamento_sem_criar_ainda_acha_o_card_aberto(db):
    db["cards"] = [card("D1", JA)]
    assert cc.card_para_orcamento("L1", criar=False) == "D1"
    assert db["criados"] == []



# H95 (Rafael, 09/12/2026, "25 A"): o orçamento não enxergava "João - Recuperação" e abria um
# card novo em "Proposta Enviada" para quem só tinha card lá (2 casos em 07/12/2026).
def test_h95_orcamento_usa_o_card_aberto_da_recuperacao(db):
    db["cards"] = [card("REC", cc.PIPELINE_JOAO_RECUPERACAO, etapa="novo")]
    assert cc.card_para_orcamento("L1") == "REC"
    assert db["criados"] == []


def test_h95_recuperacao_perde_para_o_card_de_prospeccao(db):
    db["cards"] = [card("REC", cc.PIPELINE_JOAO_RECUPERACAO, criado="2026-12-01"), card("D1", JA)]
    assert cc.card_para_orcamento("L1") == "D1"


def test_h95_id_do_funil_de_recuperacao():
    assert cc.PIPELINE_JOAO_RECUPERACAO == "fa94029b-d524-4550-919e-67233dfe3a94"
    assert cc.PIPELINE_JOAO_RECUPERACAO in cc.FUNIS_ORCAMENTO
