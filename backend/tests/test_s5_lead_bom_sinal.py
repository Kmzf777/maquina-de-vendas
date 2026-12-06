"""S5 (05/12/2026): o "lead bom" como etapa própria do sinal (M1, P1, E25).

PROPOSTA para `app/conversions/*`: só se aplica depois do deploy conjunto em produção.

- etapa `lead_bom`, atrás de `CONVERSIONS_LEAD_BOM_ENABLED` (desligada), separada de
  `CONVERSIONS_OPPORTUNITY_ENABLED`;
- uma vez por lead e por plataforma (`dedupe_key = <plataforma>:lead_bom:<lead_id>`);
- clique mais recente da plataforma antes da marcação; Google até 90 dias; Meta até 90 dias
  (E25), e o evento precisa ter até 7 dias no envio;
- sem clique: nada; quem já era cliente: SAI (E25), ao contrário do evento de lead;
- Meta só sai com `CONVERSIONS_LEAD_BOM_META_EVENT` preenchida (o nome fica para 07/12);
- `qualified` (`LeadSubmitted` / `Lead_Qualificado`) não muda em nada (D4)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.conversions import eligibility as el
from app.conversions import meta, sender, sweep

AGORA = datetime(2026, 12, 5, 18, 0, tzinfo=timezone.utc)
LEAD_ID = "11111111-2222-3333-4444-555555555555"


def _lead(**extra):
    return {"id": LEAD_ID, "stage": "qualificando", "segmento": "atacado", "ja_era_cliente": None,
            "metadata": {}, "created_at": (AGORA - timedelta(days=60)).isoformat(),
            "lead_bom": True, "lead_bom_em": (AGORA - timedelta(hours=1)).isoformat(), **extra}


def _entrada(dias: float, **ids):
    return {"occurred_at": (AGORA - timedelta(days=dias)).isoformat(), "metadata": ids}


def _linhas(lead, entradas, stage="lead_bom"):
    rows = sweep.build_candidates(lead=lead, entradas=entradas, sales=[], opportunity_at=None,
                                  values={}, now=AGORA)
    return {r["platform"]: r for r in rows if r["stage"] == stage}


@pytest.fixture(autouse=True)
def _ambiente(monkeypatch):
    for k in ("CONVERSIONS_LEAD_BOM_ENABLED", "CONVERSIONS_LEAD_BOM_META_EVENT", "CONVERSIONS_LEAD_BOM_WAIT_MINUTES",
              "CONVERSIONS_META_LEAD_BOM_WINDOW_DAYS", "CONVERSIONS_OPPORTUNITY_ENABLED",
              "CONVERSIONS_QUALIFIED_RULE", "CONVERSIONS_BACKFILL_DAYS"):
        monkeypatch.delenv(k, raising=False)


@pytest.fixture
def ligado(monkeypatch):
    monkeypatch.setenv("CONVERSIONS_LEAD_BOM_ENABLED", "true")
    monkeypatch.setenv("CONVERSIONS_LEAD_BOM_META_EVENT", "QualifiedLead")


DOIS_CLIQUES = [_entrada(40, gclid="G-1"), _entrada(40, ctwa_clid="M-1")]


def test_chave_desligada_nada_sai():
    assert _linhas(_lead(), DOIS_CLIQUES) == {}


def test_chave_da_oportunidade_nao_solta_o_lead_bom(monkeypatch):
    monkeypatch.setenv("CONVERSIONS_OPPORTUNITY_ENABLED", "true")
    assert _linhas(_lead(), DOIS_CLIQUES) == {}


def test_lead_bom_nao_solta_a_oportunidade(ligado):
    rows = sweep.build_candidates(lead=_lead(), entradas=DOIS_CLIQUES, sales=[],
                                  opportunity_at=AGORA - timedelta(hours=2), values={}, now=AGORA)
    assert "opportunity" not in {r["stage"] for r in rows}


def test_ligado_sai_um_evento_por_plataforma_na_hora_da_marcacao(ligado):
    linhas = _linhas(_lead(), DOIS_CLIQUES)
    assert set(linhas) == {"google", "meta"}
    g, m = linhas["google"], linhas["meta"]
    assert (g["click_id"], g["click_id_type"]) == ("G-1", "gclid")
    assert (m["click_id"], m["click_id_type"]) == ("M-1", "ctwa_clid")
    assert g["event_at"] == m["event_at"] == (AGORA - timedelta(hours=1)).isoformat()
    assert g["dedupe_key"] == f"google:lead_bom:{LEAD_ID}"
    assert m["dedupe_key"] == f"meta:lead_bom:{LEAD_ID}"
    assert g["value"] is None and g["sale_id"] is None and g["status"] == "pendente"
    assert g["segment"] == "atacado"


def test_uma_vez_por_lead_mesmo_com_clique_novo(ligado):
    antes = _linhas(_lead(), [_entrada(40, gclid="G-1")])["google"]["dedupe_key"]
    depois = _linhas(_lead(), [_entrada(40, gclid="G-1"), _entrada(2, gclid="G-2")])["google"]
    assert depois["dedupe_key"] == antes
    assert depois["click_id"] == "G-2"  # o clique mais recente antes da marcação


def test_clique_depois_da_marcacao_nao_conta(ligado):
    linhas = _linhas(_lead(), [_entrada(0.01, gclid="G-9")])  # ~14 min atrás; marcação há 1 h
    assert linhas == {}


def test_sem_clique_de_anuncio_nada_sai(ligado):
    assert _linhas(_lead(), []) == {}


def test_sem_nome_do_evento_a_meta_fica_de_fora(monkeypatch):
    monkeypatch.setenv("CONVERSIONS_LEAD_BOM_ENABLED", "true")
    assert set(_linhas(_lead(), DOIS_CLIQUES)) == {"google"}


def test_quem_ja_era_cliente_sai_no_lead_bom_e_continua_fora_do_evento_de_lead(ligado):
    lead = _lead(ja_era_cliente=True, metadata={"handoff": {"at": (AGORA - timedelta(days=1)).isoformat()}})
    assert set(_linhas(lead, DOIS_CLIQUES)) == {"google", "meta"}
    assert _linhas(lead, DOIS_CLIQUES, stage="qualified") == {}
    assert el.stage_allowed("lead_bom", True) is True
    assert el.stage_allowed("qualified", True) is False


def test_desmarcado_ou_dentro_da_espera_nao_sai(ligado):
    assert _linhas(_lead(lead_bom=False), DOIS_CLIQUES) == {}
    recente = _lead(lead_bom_em=(AGORA - timedelta(minutes=5)).isoformat())
    assert _linhas(recente, DOIS_CLIQUES) == {}


def test_janelas_do_clique(ligado, monkeypatch):
    velho = [_entrada(91, gclid="G-1"), _entrada(91, ctwa_clid="M-1")]
    assert _linhas(_lead(created_at=(AGORA - timedelta(days=120)).isoformat()), velho) == {}
    assert set(_linhas(_lead(), [_entrada(60, ctwa_clid="M-1")])) == {"meta"}  # 90 dias na Meta (E25)
    monkeypatch.setenv("CONVERSIONS_META_LEAD_BOM_WINDOW_DAYS", "7")
    assert _linhas(_lead(), [_entrada(60, ctwa_clid="M-1")]) == {}
    assert el.click_window("meta", "qualified") == timedelta(days=7)  # o evento de lead não muda


def test_marcacao_com_mais_de_7_dias_nao_vai_a_meta_mas_vai_ao_google(ligado):
    lead = _lead(lead_bom_em=(AGORA - timedelta(days=8)).isoformat())
    assert set(_linhas(lead, DOIS_CLIQUES)) == {"google"}


def test_evento_de_lead_sai_igual_com_a_chave_ligada_ou_desligada(monkeypatch):
    lead = _lead(metadata={"handoff": {"at": (AGORA - timedelta(days=1)).isoformat()}})
    desligado = _linhas(lead, DOIS_CLIQUES, stage="qualified")
    monkeypatch.setenv("CONVERSIONS_LEAD_BOM_ENABLED", "true")
    monkeypatch.setenv("CONVERSIONS_LEAD_BOM_META_EVENT", "QualifiedLead")
    assert _linhas(lead, DOIS_CLIQUES, stage="qualified") == desligado
    assert set(desligado) == {"google"}  # clique da Meta a 39 dias do repasse: fora dos 7 dias, como hoje


def test_chaves_de_deduplicacao_antigas_nao_mudam():
    assert el.build_dedupe_key("meta", "qualified", "C", None) == "meta:qualified:C"
    assert el.build_dedupe_key("google", "purchase", "C", "S") == "google:purchase:S"
    assert el.build_dedupe_key("google", "lead_bom", "C", None, LEAD_ID) == f"google:lead_bom:{LEAD_ID}"


def test_a_varredura_so_pede_as_colunas_novas_com_a_chave_ligada(monkeypatch):
    """Banco sem a migração da S5 + chave desligada = a mesma consulta de hoje."""
    assert "lead_bom" not in sweep.colunas_do_lead()
    monkeypatch.setenv("CONVERSIONS_LEAD_BOM_ENABLED", "true")
    assert "lead_bom,lead_bom_em" in sweep.colunas_do_lead()


def test_nome_do_evento_na_meta_vem_da_variavel(monkeypatch):
    row = {"stage": "lead_bom", "click_id": "M-1", "event_at": AGORA.isoformat(), "event_id": "e1", "value": None}
    monkeypatch.setenv("CONVERSIONS_LEAD_BOM_META_EVENT", "QualifiedLead")
    assert meta.build_event(row, {"phone": "5534999990000"}, waba_id="W")["event_name"] == "QualifiedLead"
    assert meta.event_name("qualified") == "LeadSubmitted"
    assert meta.event_name("opportunity") == "InitiateCheckout"
    assert meta.event_name("purchase") == "Purchase"


def test_meta_sem_nome_configurado_nao_chama_a_rede(monkeypatch):
    for k, v in (("META_CAPI_DATASET_ID", "d"), ("META_CAPI_ACCESS_TOKEN", "t"), ("META_WABA_ID", "w")):
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("CONVERSIONS_TEST_MODE", raising=False)

    class Explode:
        def handle_request(self, *_a, **_k):
            raise AssertionError("não era para chamar a Meta")

    row = {"stage": "lead_bom", "click_id": "M-1", "event_at": AGORA.isoformat(), "event_id": "e1", "value": None}
    r = meta.send(row, {}, transport=Explode())
    assert r.ok is False and r.permanent is False and "CONVERSIONS_LEAD_BOM_META_EVENT" in r.error


def test_google_usa_a_acao_da_etapa_lead_bom(monkeypatch):
    from app.conversions import google
    assert "lead_bom" in sender._STAGES
    monkeypatch.delenv("GOOGLE_ADS_CONVERSION_ACTION_LEAD_BOM", raising=False)
    assert google.action_configured("lead_bom") is False
    monkeypatch.setenv("GOOGLE_ADS_CONVERSION_ACTION_LEAD_BOM", "123")
    assert google.action_configured("lead_bom") is True
