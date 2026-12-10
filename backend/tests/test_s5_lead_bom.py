"""S5 (05/12/2026): marcação de "lead bom" (M1, E25) — gravação, histórico e as regras puras do sinal.

O envio às plataformas mora em `app/conversions/*` (proposta em diff, aplicada depois do deploy
conjunto). Aqui fica o que é da S5: gravar quem/quando, o histórico em `lead_events`, e as funções
puras que a varredura vai chamar (chave, espera, nome do evento na Meta, janela)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.leads import lead_bom as lb
from tests.s5_fakes import banco

AGORA = datetime(2026, 12, 5, 17, 10, tzinfo=timezone.utc)
JOAO = "joao@cafecanastra.com"


# ── Marcar e desmarcar ──────────────────────────────────────────────────────
def test_marcar_grava_quem_e_quando_e_uma_linha_no_historico():
    sb = banco()
    r = lb.definir("lead-1", True, JOAO, agora=AGORA, sb=sb)
    lead = sb.linha("leads", "lead-1")
    assert lead["lead_bom"] is True
    assert lead["lead_bom_por"] == JOAO
    assert lead["lead_bom_em"] == AGORA.isoformat()
    assert r["mudou"] is True and r["lead_bom"] is True
    (ev,) = sb.eventos("lead_bom")
    assert ev["lead_id"] == "lead-1" and ev["new_value"] == "marcado"
    assert ev["metadata"]["por"] == JOAO and ev["occurred_at"] == AGORA.isoformat()
    assert ev["source"] == "crm"


def test_marcar_de_novo_nao_muda_nada_nem_duplica_historico():
    sb = banco({"lead_bom": True, "lead_bom_em": "2026-12-01T10:00:00+00:00", "lead_bom_por": JOAO})
    r = lb.definir("lead-1", True, "admin@cafecanastra.com", agora=AGORA, sb=sb)
    assert r["mudou"] is False
    assert sb.linha("leads", "lead-1")["lead_bom_em"] == "2026-12-01T10:00:00+00:00"
    assert sb.linha("leads", "lead-1")["lead_bom_por"] == JOAO
    assert sb.eventos("lead_bom") == []


def test_desmarcar_grava_e_o_historico_guarda_as_duas_linhas():
    sb = banco()
    lb.definir("lead-1", True, JOAO, agora=AGORA, sb=sb)
    depois = AGORA + timedelta(minutes=5)
    r = lb.definir("lead-1", False, "admin@cafecanastra.com", agora=depois, sb=sb)
    lead = sb.linha("leads", "lead-1")
    assert lead["lead_bom"] is False and lead["lead_bom_por"] == "admin@cafecanastra.com"
    assert lead["lead_bom_em"] == depois.isoformat()
    assert r["mudou"] is True
    assert [e["new_value"] for e in sb.eventos("lead_bom")] == ["marcado", "desmarcado"]


def test_desmarcar_quem_nunca_foi_marcado_nao_faz_nada():
    sb = banco()
    assert lb.definir("lead-1", False, JOAO, agora=AGORA, sb=sb)["mudou"] is False
    assert sb.eventos("lead_bom") == []


def test_lead_que_nao_existe():
    with pytest.raises(lb.LeadNaoEncontrado):
        lb.definir("nao-existe", True, JOAO, agora=AGORA, sb=banco())


def test_banco_sem_a_migracao_vira_indisponivel_e_nao_estoura():
    sb = banco()
    sb.falhar_em.add("leads")
    with pytest.raises(lb.Indisponivel):
        lb.definir("lead-1", True, JOAO, agora=AGORA, sb=sb)
    with pytest.raises(lb.Indisponivel):
        lb.estado("lead-1", sb=sb)


def test_falha_ao_gravar_o_historico_nao_desfaz_a_marcacao():
    sb = banco()
    sb.falhar_em.add("lead_events")
    r = lb.definir("lead-1", True, JOAO, agora=AGORA, sb=sb)
    assert r["mudou"] is True and sb.linha("leads", "lead-1")["lead_bom"] is True


def test_estado_devolve_marcacao_e_segmento_para_a_tela():
    sb = banco({"lead_bom": True, "lead_bom_em": "2026-12-01T10:00:00+00:00", "lead_bom_por": JOAO,
                "segmento": "atacado", "segmento_fonte": "manual"})
    e = lb.estado("lead-1", sb=sb)
    assert e["lead_bom"] is True and e["lead_bom_por"] == JOAO
    assert e["segmento"] == "atacado" and e["segmento_fonte"] == "manual"


def test_estado_de_lead_antigo_sem_nada_gravado():
    e = lb.estado("lead-1", sb=banco())
    assert e["lead_bom"] is False and e["lead_bom_em"] is None and e["segmento_fonte"] is None


# ── Regras puras do sinal ───────────────────────────────────────────────────
def test_chave_de_envio_nasce_desligada(monkeypatch):
    monkeypatch.delenv("CONVERSIONS_LEAD_BOM_ENABLED", raising=False)
    assert lb.envio_ligado() is False
    monkeypatch.setenv("CONVERSIONS_LEAD_BOM_ENABLED", "true")
    assert lb.envio_ligado() is True


def test_chave_da_oportunidade_nao_liga_o_lead_bom(monkeypatch):
    monkeypatch.delenv("CONVERSIONS_LEAD_BOM_ENABLED", raising=False)
    monkeypatch.setenv("CONVERSIONS_OPPORTUNITY_ENABLED", "true")
    assert lb.envio_ligado() is False


def test_nome_do_evento_na_meta_nao_tem_padrao(monkeypatch):
    """E25: o nome fica para 07/12. Sem a variável, nada vai à Meta."""
    monkeypatch.delenv("CONVERSIONS_LEAD_BOM_META_EVENT", raising=False)
    assert lb.nome_evento_meta() is None
    monkeypatch.setenv("CONVERSIONS_LEAD_BOM_META_EVENT", "  ")
    assert lb.nome_evento_meta() is None
    monkeypatch.setenv("CONVERSIONS_LEAD_BOM_META_EVENT", " QualifiedLead ")
    assert lb.nome_evento_meta() == "QualifiedLead"


@pytest.mark.parametrize("valor,minutos", [(None, 30), ("0", 0), ("45", 45), ("lixo", 30), ("-5", 0), ("99999", 1440)])
def test_espera_antes_do_envio_e_parametro(monkeypatch, valor, minutos):
    """E25: se há espera (e de quanto) fica para 07/12. Padrão 30 min; 0 = sem espera."""
    if valor is None:
        monkeypatch.delenv("CONVERSIONS_LEAD_BOM_WAIT_MINUTES", raising=False)
    else:
        monkeypatch.setenv("CONVERSIONS_LEAD_BOM_WAIT_MINUTES", valor)
    assert lb.espera() == timedelta(minutes=minutos)


@pytest.mark.parametrize("valor,dias", [(None, 90), ("30", 30), ("3", 7), ("400", 90), ("x", 90)])
def test_janela_do_clique_na_meta_ate_90_dias(monkeypatch, valor, dias):
    """E25 (pergunta 4, A): clique de até 90 dias, como a compra (P3)."""
    if valor is None:
        monkeypatch.delenv("CONVERSIONS_META_LEAD_BOM_WINDOW_DAYS", raising=False)
    else:
        monkeypatch.setenv("CONVERSIONS_META_LEAD_BOM_WINDOW_DAYS", valor)
    assert lb.janela_meta() == timedelta(days=dias)


def test_evento_sai_na_hora_da_marcacao_depois_da_espera(monkeypatch):
    monkeypatch.setenv("CONVERSIONS_LEAD_BOM_WAIT_MINUTES", "30")
    marcado = AGORA - timedelta(minutes=31)
    lead = {"lead_bom": True, "lead_bom_em": marcado.isoformat()}
    assert lb.evento_em(lead, AGORA) == marcado


def test_evento_nao_sai_durante_a_espera(monkeypatch):
    monkeypatch.setenv("CONVERSIONS_LEAD_BOM_WAIT_MINUTES", "30")
    lead = {"lead_bom": True, "lead_bom_em": (AGORA - timedelta(minutes=10)).isoformat()}
    assert lb.evento_em(lead, AGORA) is None
    monkeypatch.setenv("CONVERSIONS_LEAD_BOM_WAIT_MINUTES", "0")
    assert lb.evento_em(lead, AGORA) is not None


@pytest.mark.parametrize("lead", [
    {}, {"lead_bom": False, "lead_bom_em": "2026-12-01T10:00:00+00:00"},
    {"lead_bom": True, "lead_bom_em": None}, {"lead_bom": True, "lead_bom_em": "lixo"},
    {"lead_bom": None},
])
def test_lead_desmarcado_ou_sem_data_nao_gera_evento(lead):
    assert lb.evento_em(lead, AGORA) is None


def test_evento_com_data_sem_fuso_e_lido_como_utc(monkeypatch):
    monkeypatch.setenv("CONVERSIONS_LEAD_BOM_WAIT_MINUTES", "0")
    at = lb.evento_em({"lead_bom": True, "lead_bom_em": "2026-12-05T10:00:00"}, AGORA)
    assert at == datetime(2026, 12, 5, 10, 0, tzinfo=timezone.utc)


def test_quem_ja_era_cliente_tambem_gera_evento(monkeypatch):
    """E25 (pergunta 3, B): lead bom que já era cliente VAI às plataformas. É diferente do evento
    de lead (`eligibility.stage_allowed`), que continua não saindo para quem já era cliente."""
    monkeypatch.setenv("CONVERSIONS_LEAD_BOM_WAIT_MINUTES", "0")
    lead = {"lead_bom": True, "lead_bom_em": "2026-12-05T10:00:00+00:00", "ja_era_cliente": True}
    assert lb.evento_em(lead, AGORA) is not None
