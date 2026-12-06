"""F8, decisão 50 (30/11/2026): alerta fecha quando a condição some.

A decisão é pura (`motivo_para_resolver`); a rodada troca as cinco funções de banco.
"""
from datetime import datetime, timedelta, timezone

import pytest

import app.alerts.auto_resolve as ar

AGORA = datetime(2026, 11, 30, 15, 0, tzinfo=timezone.utc)


def h(horas: float) -> str:
    return (AGORA - timedelta(hours=horas)).isoformat()


def alerta(tipo, horas_atras, **md):
    return {"id": f"a-{tipo}-{horas_atras}", "type": tipo, "created_at": h(horas_atras),
            "metadata": md}


def decidir(a, conversas=None, respostas=None, ultimos=None):
    return ar.motivo_para_resolver(
        a, agora=AGORA, conversas=conversas or {},
        resposta_vendedor_por_lead=respostas or {}, ultimo_por_tipo=ultimos or {})


CONV = {"c1": {"id": "c1", "lead_id": "L1", "last_msg_at": h(50), "last_customer_message_at": h(50)},
        "c2": {"id": "c2", "lead_id": "L2", "last_msg_at": h(50), "last_customer_message_at": h(50)}}


# ── SLA de repasse ───────────────────────────────────────────────────────────────────
def test_sla_fecha_quando_o_vendedor_respondeu_a_todos_depois_do_alerta():
    a = alerta("handoff_sla_breach", 48, conversation_ids=["c1", "c2"])
    respostas = {"L1": AGORA - timedelta(hours=40), "L2": AGORA - timedelta(hours=2)}
    assert decidir(a, CONV, respostas) == "vendedor_respondeu"


def test_sla_fica_aberto_se_falta_um_lead():
    a = alerta("handoff_sla_escalation", 48, conversation_ids=["c1", "c2"])
    assert decidir(a, CONV, {"L1": AGORA - timedelta(hours=40)}) is None


def test_resposta_anterior_ao_alerta_nao_fecha():
    a = alerta("handoff_sla_breach", 48, conversation_ids=["c1"])
    assert decidir(a, CONV, {"L1": AGORA - timedelta(hours=60)}) is None


def test_sla_velho_expira_mesmo_sem_resposta():
    a = alerta("handoff_sla_breach", 24 * 15, conversation_ids=["c1"])
    assert decidir(a, CONV, {}) == "expirado"


# ── Queixa: só gente resolve ─────────────────────────────────────────────────────────
def test_queixa_nunca_expira_sem_resposta_do_vendedor():
    a = alerta("lead_post_handoff_complaint", 24 * 120, conversation_id="c1", lead_id="L1")
    assert decidir(a, CONV, {}) is None


def test_queixa_fecha_quando_o_vendedor_respondeu():
    a = alerta("lead_post_handoff_complaint", 72, conversation_id="c1", lead_id="L1")
    assert decidir(a, CONV, {"L1": AGORA - timedelta(hours=1)}) == "vendedor_respondeu"


# ── IA sem resposta ──────────────────────────────────────────────────────────────────
def test_ia_fecha_quando_a_conversa_foi_respondida():
    conv = {"c1": {"id": "c1", "lead_id": "L1", "last_customer_message_at": h(3), "last_msg_at": h(2)}}
    assert decidir(alerta("ai_unresponsive", 3, conversation_ids=["c1"]), conv) == "respondida"


def test_ia_fica_aberto_com_lead_esperando_dentro_da_janela():
    conv = {"c1": {"id": "c1", "lead_id": "L1", "last_customer_message_at": h(3), "last_msg_at": h(3)}}
    assert decidir(alerta("ai_unresponsive", 3, conversation_ids=["c1"]), conv) is None


def test_ia_fecha_quando_a_janela_de_24h_passou():
    conv = {"c1": {"id": "c1", "lead_id": "L1", "last_customer_message_at": h(30), "last_msg_at": h(30)}}
    assert decidir(alerta("ai_unresponsive", 30, conversation_ids=["c1"]), conv) == "janela_fechada"


def test_ia_sem_conversa_localizavel_vale_so_a_janela():
    assert decidir(alerta("ai_unresponsive", 2, conversation_ids=["sumiu"])) is None
    assert decidir(alerta("ai_unresponsive", 25, conversation_ids=["sumiu"])) == "janela_fechada"


# ── De momento e relatório ───────────────────────────────────────────────────────────
def test_alerta_de_momento_fecha_quando_parou_de_ocorrer():
    a = alerta("llm_down", 400)
    assert decidir(a, ultimos={"llm_down": AGORA - timedelta(hours=30)}) == "parou_de_ocorrer"


def test_alerta_de_momento_fica_aberto_se_o_tipo_ainda_dispara():
    a = alerta("followup_jobs_stuck", 400)
    assert decidir(a, ultimos={"followup_jobs_stuck": AGORA - timedelta(hours=2)}) is None


def test_relatorio_diario_fecha_com_sete_dias():
    assert decidir(alerta("daily_qa_report", 24 * 8)) == "relatorio_antigo"
    assert decidir(alerta("daily_qa_report", 24 * 2)) is None


@pytest.mark.parametrize("tipo", ["billing_payment_issue", "bling_pedido_ignorado", "tipo_novo"])
def test_tipo_desconhecido_nunca_e_tocado(tipo):
    assert decidir(alerta(tipo, 24 * 365)) is None


# ── Rodada ───────────────────────────────────────────────────────────────────────────
@pytest.fixture
def banco(monkeypatch):
    e = {"alertas": [], "marcados": []}
    monkeypatch.setattr(ar, "_alertas_abertos", lambda: list(e["alertas"]))
    monkeypatch.setattr(ar, "_conversas", lambda ids: {i: CONV[i] for i in ids if i in CONV})
    monkeypatch.setattr(ar, "_resposta_vendedor_por_lead",
                        lambda ids: {"L1": AGORA - timedelta(hours=1)})
    monkeypatch.setattr(ar, "_ultimo_por_tipo", lambda: {})
    monkeypatch.setattr(ar, "_marcar_resolvidos", lambda ids, quando: e["marcados"].append((ids, quando)))
    return e


def test_simulacao_conta_e_nao_grava(banco):
    banco["alertas"] = [alerta("handoff_sla_breach", 48, conversation_ids=["c1"]),
                        alerta("handoff_sla_breach", 48, conversation_ids=["c2"]),
                        alerta("daily_qa_report", 24 * 30)]
    r = ar.resolver_alertas(AGORA)
    assert r["abertos"] == 3 and r["a_resolver"] == 2
    assert r["por_tipo_e_motivo"] == {"daily_qa_report:relatorio_antigo": 1,
                                      "handoff_sla_breach:vendedor_respondeu": 1}
    assert r["ficam_abertos"] == {"handoff_sla_breach": 1}
    assert r["resolved_at"] is None
    assert banco["marcados"] == []


def test_aplicar_grava_um_unico_resolved_at_para_o_lote(banco):
    banco["alertas"] = [alerta("handoff_sla_breach", 48, conversation_ids=["c1"]),
                        alerta("daily_qa_report", 24 * 30)]
    r = ar.resolver_alertas(AGORA, aplicar=True)
    (ids, quando), = banco["marcados"]
    assert len(ids) == 2 and quando == AGORA
    assert r["resolved_at"] == AGORA.isoformat()


def test_tick_desligado_por_padrao(banco, monkeypatch):
    monkeypatch.delenv("ALERT_AUTO_RESOLVE", raising=False)
    banco["alertas"] = [alerta("daily_qa_report", 24 * 30)]
    assert ar.tick(AGORA) is None
    assert banco["marcados"] == []


def test_tick_ligado_roda_no_maximo_uma_vez_por_hora(banco, monkeypatch):
    monkeypatch.setenv("ALERT_AUTO_RESOLVE", "on")
    monkeypatch.setattr(ar, "_ultima_rodada", None)
    banco["alertas"] = [alerta("daily_qa_report", 24 * 30)]
    assert ar.tick(AGORA)["a_resolver"] == 1
    assert ar.tick(AGORA + timedelta(minutes=10)) is None
    assert ar.tick(AGORA + timedelta(minutes=61)) is not None
