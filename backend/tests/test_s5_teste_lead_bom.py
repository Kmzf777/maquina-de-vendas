"""S5, decisão H76 do Rafael (08/12/2026): teste do "lead bom" pela aba "Eventos de teste" da Meta
(QualifiedLead no conjunto 950217978158864) e validação no Google (Oportunidade_Criada 7832557577),
ANTES de ligar o envio. Funções puras do roteiro `scripts/s5_teste_lead_bom.py`.

Fato da documentação da Meta (using-the-api, conferido em 08/12): evento com `test_event_code`
NÃO é descartado; entra no conjunto de dados e conta para medição. Por isso o teste usa um lead
marcado de verdade e grava a linha na fila como enviada, para a varredura não mandar de novo."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from scripts import s5_teste_lead_bom as t

AGORA = datetime(2026, 12, 8, 15, 0, tzinfo=timezone.utc)
LEAD_ID = "33333333-4444-5555-6666-777777777777"


def lead(**extra):
    return {"id": LEAD_ID, "stage": "qualificando", "segmento": "atacado", "ja_era_cliente": None,
            "metadata": {}, "created_at": (AGORA - timedelta(days=30)).isoformat(),
            "lead_bom": True, "lead_bom_em": (AGORA - timedelta(days=1)).isoformat(),
            "ctwa_clid": None, "gclid": None, "gbraid": None, "wbraid": None, **extra}


def entrada(dias, **ids):
    return {"occurred_at": (AGORA - timedelta(days=dias)).isoformat(), "metadata": ids}


# ── Ambiente do processo de teste ───────────────────────────────────────────
def test_ambiente_liga_so_dentro_do_processo_e_exige_o_codigo_de_teste():
    env = t.ambiente("TEST12345")
    assert env == {
        "CONVERSIONS_LEAD_BOM_ENABLED": "true",
        "CONVERSIONS_LEAD_BOM_META_EVENT": "QualifiedLead",
        "CONVERSIONS_LEAD_BOM_WAIT_MINUTES": "0",
        "GOOGLE_ADS_CONVERSION_ACTION_LEAD_BOM": "7832557577",
        "CONVERSIONS_TEST_MODE": "true",
        "META_CAPI_TEST_EVENT_CODE": "TEST12345",
    }


@pytest.mark.parametrize("codigo", [None, "", "   "])
def test_sem_codigo_de_teste_nao_monta_ambiente(codigo):
    with pytest.raises(t.TesteRecusado):
        t.ambiente(codigo)


# ── Linhas do teste ─────────────────────────────────────────────────────────
def test_linhas_do_teste_saem_pela_mesma_regra_da_varredura(monkeypatch):
    for k, v in t.ambiente("TEST1").items():
        monkeypatch.setenv(k, v)
    linhas = t.linhas_do_teste(lead(), [entrada(10, ctwa_clid="M-1"), entrada(20, gclid="G-1")], AGORA)
    assert {r["platform"] for r in linhas} == {"meta", "google"}
    assert {r["stage"] for r in linhas} == {"lead_bom"}
    assert {r["dedupe_key"] for r in linhas} == {f"meta:lead_bom:{LEAD_ID}", f"google:lead_bom:{LEAD_ID}"}


def test_lead_desmarcado_nao_tem_linha(monkeypatch):
    for k, v in t.ambiente("TEST1").items():
        monkeypatch.setenv(k, v)
    assert t.linhas_do_teste(lead(lead_bom=False), [entrada(10, ctwa_clid="M-1")], AGORA) == []


def test_marcacao_com_mais_de_7_dias_nao_vai_a_meta(monkeypatch):
    """A Meta recusa `event_time` com mais de 7 dias antes do envio (server-event)."""
    for k, v in t.ambiente("TEST1").items():
        monkeypatch.setenv(k, v)
    l = lead(lead_bom_em=(AGORA - timedelta(days=8)).isoformat())
    assert {r["platform"] for r in t.linhas_do_teste(l, [entrada(10, ctwa_clid="M-1"), entrada(20, gclid="G-1")], AGORA)} == {"google"}


# ── O que se mostra antes de enviar (sem dado pessoal) ──────────────────────
def test_resumo_da_linha_nao_mostra_telefone_nem_email(monkeypatch):
    for k, v in t.ambiente("TEST1").items():
        monkeypatch.setenv(k, v)
    (linha,) = [r for r in t.linhas_do_teste(lead(), [entrada(10, ctwa_clid="M-1")], AGORA) if r["platform"] == "meta"]
    contato = {"phone": "5534999990000", "email": "a@b.com", "wa_id": None}
    r = t.resumo_da_linha(linha, contato, AGORA)
    assert r["lead"] == LEAD_ID[:8] and r["plataforma"] == "meta" and r["evento"] == "QualifiedLead"
    assert r["clique_dias"] == 10.0 and r["evento_horas"] == 24.0
    assert r["tem_telefone"] is True and r["tem_email"] is True
    assert "5534999990000" not in str(r) and "a@b.com" not in str(r)


def test_resumo_do_google_mostra_a_acao():
    linha = {"platform": "google", "stage": "lead_bom", "lead_id": LEAD_ID, "click_id_type": "gclid",
             "click_at": (AGORA - timedelta(days=5)).isoformat(), "event_at": (AGORA - timedelta(hours=2)).isoformat()}
    r = t.resumo_da_linha(linha, {"phone": None, "email": None}, AGORA)
    assert r["evento"] == "Oportunidade_Criada (7832557577)" and r["tem_telefone"] is False


# ── Fila depois do teste ────────────────────────────────────────────────────
def test_linha_para_a_fila_fica_como_enviada_com_a_marca_do_teste():
    linha = {"platform": "meta", "stage": "lead_bom", "dedupe_key": f"meta:lead_bom:{LEAD_ID}", "status": "pendente"}
    resposta = {"events_received": 1, "fbtrace_id": "abc"}
    f = t.linha_para_fila(linha, resposta, AGORA)
    assert f["status"] == "enviado" and f["sent_at"] == AGORA.isoformat() and f["attempts"] == 1
    assert f["last_response"] == {"modo_teste": True, "test_event_code": True, "resposta": resposta}
    assert f["dedupe_key"] == linha["dedupe_key"] and f["next_attempt_at"] == AGORA.isoformat()


def test_google_validado_nao_vai_para_a_fila():
    """`validateOnly` não registra nada no Google: a linha real tem de sair quando ligar."""
    with pytest.raises(t.TesteRecusado):
        t.linha_para_fila({"platform": "google", "stage": "lead_bom", "dedupe_key": "g"}, {}, AGORA)
