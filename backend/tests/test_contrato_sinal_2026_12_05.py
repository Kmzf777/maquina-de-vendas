"""Contrato do sinal (decisões D4 e P7 do Rafael, 04/12/2026).

D4: o evento de lead (`qualified` → `LeadSubmitted` na Meta, `Lead_Qualificado` no Google) sai
EXATAMENTE como em produção. Este teste roda `build_candidates` com os leads fixos de
`contrato_sinal/casos.json` e exige o mesmo `qualified` que `origin/master` devolveu
(`contrato_sinal/referencia_master.json`, gerado por `contrato_sinal/gerar.py` na árvore de
produção). Sem rede e sem banco.

O que NÃO entra na comparação, de propósito: a coluna `segment`. Ela não é enviada a nenhuma
plataforma (`conversions/meta.py` e `google.py` não a leem) e passa a sair certa ("atacado" /
"private_label" em vez de "geral"). O `value` é comparado com a tabela de valores vazia, que é o
estado de produção (`ad_conversion_values` com 0 linhas em 05/12/2026).
"""
import json
from pathlib import Path

import pytest

from app.conversions.sweep import build_candidates
from tests.contrato_sinal.gerar import CHAVES, rodar

PASTA = Path(__file__).parent / "contrato_sinal"
DADOS = json.loads((PASTA / "casos.json").read_text(encoding="utf-8"))
REFERENCIA = json.loads((PASTA / "referencia_master.json").read_text(encoding="utf-8"))["linhas"]

# Tudo o que chega à plataforma ou decide o envio. Só `segment` fica de fora (ver o cabeçalho).
CAMPOS = ("lead_id", "platform", "stage", "sale_id", "click_id", "click_id_type", "click_at",
          "campaign_name", "dedupe_key", "event_at", "event_id", "value", "currency", "status")


def _projetar(linhas, stage):
    return [{k: r[k] for k in CAMPOS} for r in linhas if r["stage"] == stage]


@pytest.fixture()
def atual(monkeypatch):
    for k in CHAVES:
        monkeypatch.delenv(k, raising=False)
    return rodar(build_candidates, DADOS)


def test_os_casos_cobrem_o_que_a_decisao_pede():
    nomes = " | ".join(c["nome"] for c in DADOS["casos"])
    for trecho in ("consumo", "atacado", "sem ramo", "orcamento", "compra a 10 dias do clique"):
        assert trecho in nomes, trecho
    assert set(REFERENCIA) == {c["nome"] for c in DADOS["casos"]}


@pytest.mark.parametrize("nome", [c["nome"] for c in DADOS["casos"]])
def test_qualified_sai_igual_ao_de_producao(atual, nome):
    assert _projetar(atual[nome], "qualified") == _projetar(REFERENCIA[nome], "qualified")


def test_a_referencia_tem_evento_de_lead_para_consumo():
    # Guarda contra referência vazia: em produção o consumo repassado gera o evento de lead.
    for nome, linhas in REFERENCIA.items():
        if "consumo" in nome and "comprou" not in nome:
            assert _projetar(linhas, "qualified"), nome


def test_compra_so_muda_onde_a_decisao_p3_manda(atual):
    # P3: compra na Meta com clique de até 90 dias sobe ligada. É a ÚNICA diferença de compra.
    for nome, linhas in atual.items():
        ref = {r["dedupe_key"] for r in REFERENCIA[nome] if r["stage"] == "purchase"}
        agora = {r["dedupe_key"] for r in linhas if r["stage"] == "purchase"}
        if "compra a 10 dias do clique" in nome:
            assert agora - ref == {"meta:purchase:S-10D"} and ref <= agora
        else:
            assert agora == ref, nome


def test_oportunidade_nao_sai_com_as_chaves_no_padrao(atual):
    # P1: nenhum evento de oportunidade enquanto `CONVERSIONS_OPPORTUNITY_ENABLED` estiver desligada.
    assert any(r["stage"] == "opportunity" for linhas in REFERENCIA.values() for r in linhas)
    for nome, linhas in atual.items():
        assert _projetar(linhas, "opportunity") == [], nome


def test_oportunidade_com_a_chave_ligada_e_a_de_producao(monkeypatch):
    for k in CHAVES:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("CONVERSIONS_OPPORTUNITY_ENABLED", "true")
    for nome, linhas in rodar(build_candidates, DADOS).items():
        assert _projetar(linhas, "opportunity") == _projetar(REFERENCIA[nome], "opportunity"), nome
