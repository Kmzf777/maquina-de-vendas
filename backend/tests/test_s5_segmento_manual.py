"""S5 (05/12/2026): troca manual do segmento (M4) e o que acontece com o card (E25, pergunta 5 B).

Regra do card, um por um (cada card aberto do lead é avaliado sozinho):
- card fechado ou em etapa final (Ganho/Perdido): não mexe;
- "João - Degustação": o card NÃO sai do funil; só `deals.category` muda (contrato com a S3a);
- "João - Atacado" / "João - Private Label": vai para o funil do João do segmento novo, na MESMA etapa;
- "João - Reposição …": vai para a Reposição do segmento novo, na MESMA etapa;
- segmento novo sem funil do João (consumo, exportação): o card fica;
- funil fora da regra (Valéria, Arthur, Blacklist…): o card fica;
- já existe card aberto do lead no funil de destino: o card fica (não duplica)."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from app.leads import segmento_manual as sm
from tests.s5_fakes import (P_ARTHUR, P_DEGUST, P_JOAO_AT, P_JOAO_PL, P_REP_AT, P_REP_PL, P_VAL_AT,
                            banco, card, etapa_id)

AGORA = datetime(2026, 12, 5, 17, 10, tzinfo=timezone.utc)
JOAO = "joao@cafecanastra.com"


def _plano(segmento, *cards):
    """`planejar_cards` recebe o card já com nome do funil e chave da etapa."""
    nomes = {P_JOAO_AT: "João - Atacado", P_JOAO_PL: "João - Private Label",
             P_REP_AT: "João - Reposição Atacado", P_REP_PL: "João - Reposição Private Label",
             P_DEGUST: "João - Degustação", P_VAL_AT: "Valeria - Atacado", P_ARTHUR: "Arthur - Exportação"}
    entrada = [{"id": c["id"], "pipeline_name": nomes[c["pipeline_id"]],
                "stage_key": c["stage_id"].split(":")[1], "closed_at": c["closed_at"]} for c in cards]
    return {p["deal_id"]: p for p in sm.planejar_cards(segmento, entrada)}


# ── Validação ───────────────────────────────────────────────────────────────
@pytest.mark.parametrize("entrada,saida", [
    ("atacado", "atacado"), ("Private Label", "private_label"), (" consumo ", "consumo"),
    ("Exportação", "exportacao"),
])
def test_validar_aceita_os_quatro_segmentos(entrada, saida):
    assert sm.validar(entrada) == saida


@pytest.mark.parametrize("entrada", ["brinde", "Brinde corporativo", "BRINDES"])
def test_brinde_nao_e_segmento_e_a_mensagem_diz_o_que_fazer(entrada):
    """A2 / R4: brinde conta como private label; não vira segmento."""
    with pytest.raises(sm.SegmentoInvalido) as e:
        sm.validar(entrada)
    assert "Private Label" in str(e.value)


@pytest.mark.parametrize("entrada", [None, "", "triagem", "secretaria", "geral", 3])
def test_validar_recusa_o_resto(entrada):
    with pytest.raises(sm.SegmentoInvalido):
        sm.validar(entrada)


# ── Plano dos cards (puro) ──────────────────────────────────────────────────
def test_card_do_joao_vai_para_o_funil_do_segmento_novo_na_mesma_etapa():
    p = _plano("private_label", card("d1", P_JOAO_AT, "proposta_enviada"))["d1"]
    assert (p["acao"], p["destino"], p["etapa"]) == ("mover", "João - Private Label", "proposta_enviada")


def test_card_que_ja_esta_no_funil_certo_fica():
    p = _plano("atacado", card("d1", P_JOAO_AT, "respondeu"))["d1"]
    assert (p["acao"], p["motivo"]) == ("manter", "ja_no_funil")


def test_card_em_etapa_final_nao_mexe():
    plano = _plano("private_label", card("d1", P_JOAO_AT, "fechado_ganho"),
                   card("d2", P_JOAO_AT, "fechado_perdido"), card("d3", P_JOAO_AT, "novo", fechado=True))
    assert {p["motivo"] for p in plano.values()} == {"etapa_final"}
    assert {p["acao"] for p in plano.values()} == {"manter"}


def test_card_de_reposicao_vai_para_a_reposicao_do_segmento_novo():
    p = _plano("private_label", card("d1", P_REP_AT, "chamado_reposicao"))["d1"]
    assert (p["acao"], p["destino"], p["etapa"]) == ("mover", "João - Reposição Private Label", "chamado_reposicao")


def test_card_da_degustacao_nao_sai_do_funil_so_muda_a_categoria():
    p = _plano("private_label", card("d1", P_DEGUST, "kit_enviado"))["d1"]
    assert (p["acao"], p["motivo"], p["destino"]) == ("categoria", "degustacao", None)


@pytest.mark.parametrize("segmento", ["consumo", "exportacao"])
def test_segmento_sem_funil_do_joao_deixa_o_card_onde_esta(segmento):
    plano = _plano(segmento, card("d1", P_JOAO_AT, "respondeu"), card("d2", P_REP_AT, "novo"))
    assert {(p["acao"], p["motivo"]) for p in plano.values()} == {("manter", "sem_funil_do_joao")}


def test_funil_fora_da_regra_fica():
    plano = _plano("private_label", card("d1", P_VAL_AT, "entrada"), card("d2", P_ARTHUR, "novo"))
    assert {(p["acao"], p["motivo"]) for p in plano.values()} == {("manter", "funil_fora_da_regra")}


def test_mais_de_um_card_cada_um_segue_a_sua_regra():
    plano = _plano("private_label", card("d1", P_JOAO_AT, "respondeu"), card("d2", P_REP_AT, "novo"),
                   card("d3", P_DEGUST, "respondeu"), card("d4", P_VAL_AT, "entrada"))
    assert plano["d1"]["destino"] == "João - Private Label"
    assert plano["d2"]["destino"] == "João - Reposição Private Label"
    assert plano["d3"]["acao"] == "categoria"
    assert plano["d4"]["acao"] == "manter"


def test_nao_duplica_card_no_funil_de_destino():
    """O lead já tem card aberto no João - Private Label: o do Atacado não é movido para lá."""
    plano = _plano("private_label", card("d1", P_JOAO_AT, "respondeu"), card("d2", P_JOAO_PL, "novo"))
    assert (plano["d1"]["acao"], plano["d1"]["motivo"]) == ("manter", "ja_tem_card_no_destino")
    assert (plano["d2"]["acao"], plano["d2"]["motivo"]) == ("manter", "ja_no_funil")


def test_dois_cards_no_mesmo_funil_so_o_primeiro_e_movido():
    plano = _plano("private_label", card("d1", P_JOAO_AT, "respondeu"), card("d2", P_JOAO_AT, "novo"))
    assert [plano["d1"]["acao"], plano["d2"]["acao"]] == ["mover", "manter"]
    assert plano["d2"]["motivo"] == "ja_tem_card_no_destino"


# ── Troca (com banco de mentira) ────────────────────────────────────────────
def test_troca_grava_segmento_origem_quem_quando_e_historico():
    sb = banco({"segmento": "atacado"})
    r = sm.trocar("lead-1", "Private Label", JOAO, agora=AGORA, sb=sb)
    lead = sb.linha("leads", "lead-1")
    assert lead["segmento"] == "private_label"
    assert lead["segmento_fonte"] == "manual"
    assert lead["segmento_por"] == JOAO and lead["segmento_em"] == AGORA.isoformat()
    assert r["mudou"] is True and r["segmento"] == "private_label" and r["segmento_fonte"] == "manual"
    (ev,) = sb.eventos("segmento")
    assert (ev["old_value"], ev["new_value"]) == ("atacado", "private_label")
    assert ev["metadata"]["por"] == JOAO and ev["metadata"]["fonte"] == "manual"
    assert ev["occurred_at"] == AGORA.isoformat() and ev["source"] == "crm"


def test_troca_nao_mexe_na_fase_do_lead():
    sb = banco({"segmento": None, "stage": "triagem"})
    sm.trocar("lead-1", "atacado", JOAO, agora=AGORA, sb=sb)
    assert sb.linha("leads", "lead-1")["stage"] == "triagem"
    assert all("stage" not in payload for tabela, payload, _ in sb.updates if tabela == "leads")


def test_mesmo_segmento_ja_manual_nao_faz_nada():
    sb = banco({"segmento": "atacado", "segmento_fonte": "manual", "segmento_em": "2026-12-01T10:00:00+00:00"},
               [card("d1", P_JOAO_PL, "respondeu")])
    r = sm.trocar("lead-1", "atacado", JOAO, agora=AGORA, sb=sb)
    assert r["mudou"] is False and sb.eventos("segmento") == []
    assert sb.linha("deals", "d1")["pipeline_id"] == P_JOAO_PL


def test_mesmo_segmento_automatico_vira_manual():
    """Confirmar o segmento que a Valéria deu também é classificação manual (passa a ser soberana)."""
    sb = banco({"segmento": "atacado", "segmento_fonte": None})
    r = sm.trocar("lead-1", "atacado", JOAO, agora=AGORA, sb=sb)
    assert r["mudou"] is True and sb.linha("leads", "lead-1")["segmento_fonte"] == "manual"
    assert len(sb.eventos("segmento")) == 1


def test_troca_move_o_card_do_joao_mantendo_a_etapa():
    sb = banco({"segmento": "atacado"}, [card("d1", P_JOAO_AT, "proposta_enviada", category="atacado")])
    r = sm.trocar("lead-1", "private_label", JOAO, agora=AGORA, sb=sb)
    d = sb.linha("deals", "d1")
    assert d["pipeline_id"] == P_JOAO_PL
    assert d["stage_id"] == etapa_id(P_JOAO_PL, "proposta_enviada")
    assert d["category"] == "private_label"
    assert r["cards"] == [{"deal_id": "d1", "acao": "mover", "destino": "João - Private Label",
                           "etapa": "proposta_enviada", "motivo": "segmento", "feito": True}]
    assert sb.eventos("segmento")[0]["metadata"]["cards"] == r["cards"]


def test_troca_na_degustacao_so_grava_a_categoria_no_card():
    sb = banco({"segmento": None}, [card("d1", P_DEGUST, "kit_enviado")])
    r = sm.trocar("lead-1", "private_label", JOAO, agora=AGORA, sb=sb)
    d = sb.linha("deals", "d1")
    assert d["pipeline_id"] == P_DEGUST and d["stage_id"] == etapa_id(P_DEGUST, "kit_enviado")
    assert d["category"] == "private_label"
    assert r["cards"][0]["acao"] == "categoria" and r["cards"][0]["feito"] is True


def test_troca_nao_toca_em_card_fechado():
    sb = banco({"segmento": "atacado"}, [card("d1", P_JOAO_AT, "fechado_ganho", fechado=True, category="atacado")])
    r = sm.trocar("lead-1", "private_label", JOAO, agora=AGORA, sb=sb)
    assert sb.linha("deals", "d1")["pipeline_id"] == P_JOAO_AT
    assert sb.linha("deals", "d1")["category"] == "atacado"
    assert r["cards"] == []  # card fechado nem entra na conta
    assert not [u for u in sb.updates if u[0] == "deals"]


def test_etapa_que_nao_existe_no_destino_cai_na_primeira_aberta():
    sb = banco({"segmento": "atacado"}, [card("d1", P_JOAO_AT, "em_atencao")])
    sb.tabelas["pipeline_stages"] = [s for s in sb.tabelas["pipeline_stages"]
                                     if not (s["pipeline_id"] == P_JOAO_PL and s["key"] == "em_atencao")]
    sm.trocar("lead-1", "private_label", JOAO, agora=AGORA, sb=sb)
    assert sb.linha("deals", "d1")["stage_id"] == etapa_id(P_JOAO_PL, "novo")


def test_falha_ao_mover_card_nao_desfaz_a_troca_e_aparece_no_retorno():
    sb = banco({"segmento": "atacado"}, [card("d1", P_JOAO_AT, "respondeu")])
    sb.tabelas["pipelines"] = [p for p in sb.tabelas["pipelines"] if p["id"] != P_JOAO_PL]  # destino sumiu
    r = sm.trocar("lead-1", "private_label", JOAO, agora=AGORA, sb=sb)
    assert sb.linha("leads", "lead-1")["segmento"] == "private_label"
    assert sb.linha("deals", "d1")["pipeline_id"] == P_JOAO_AT
    assert r["cards"][0]["feito"] is False


def test_lead_que_nao_existe_e_banco_sem_migracao():
    with pytest.raises(sm.LeadNaoEncontrado):
        sm.trocar("nao-existe", "atacado", JOAO, agora=AGORA, sb=banco())
    sb = banco()
    sb.falhar_em.add("leads")
    with pytest.raises(sm.Indisponivel):
        sm.trocar("lead-1", "atacado", JOAO, agora=AGORA, sb=sb)


def test_segmento_invalido_nao_grava_nada():
    sb = banco({"segmento": "atacado"})
    with pytest.raises(sm.SegmentoInvalido):
        sm.trocar("lead-1", "brinde", JOAO, agora=AGORA, sb=sb)
    assert sb.updates == [] and sb.eventos("segmento") == []


def test_os_nomes_dos_funis_sao_os_de_producao():
    """Conferido em produção em 05/12/2026 (`select name from pipelines`)."""
    assert sm.FUNIL_JOAO == {"atacado": "João - Atacado", "private_label": "João - Private Label"}
    assert sm.FUNIL_REPOSICAO == {"atacado": "João - Reposição Atacado",
                                  "private_label": "João - Reposição Private Label"}
    assert sm.FUNIL_DEGUSTACAO == "João - Degustação"


@pytest.mark.parametrize("segmento,categoria", [("atacado", "atacado"), ("private_label", "private_label"),
                                                ("consumo", None), ("exportacao", None)])
def test_degustacao_categoria_segue_o_contrato_da_s3a(segmento, categoria):
    """Contrato com `app.leads.degustacao.ao_trocar_segmento` (S3a): no card da Degustação,
    consumo e exportação viram vazio ("a definir"); só atacado e private label ficam gravados."""
    sb = banco({"segmento": "atacado" if segmento != "atacado" else None},
               [card("d1", P_DEGUST, "respondeu", category="atacado")])
    sm.trocar("lead-1", segmento, JOAO, agora=AGORA, sb=sb)
    d = sb.linha("deals", "d1")
    assert d["pipeline_id"] == P_DEGUST and d["category"] == categoria
