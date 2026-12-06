"""Foto do toque 2 (R2, 05/12/2026): o envio de template com cabeçalho de imagem exige uma
URL pública. Sem ela a Meta recusa o envio — então sem foto configurada o toque não nasce,
a matrícula não acontece e a API não deixa ligar a cadência.
"""
from datetime import datetime, timezone
from unittest.mock import patch

from app.follow_up import api
from app.follow_up import service as svc

AGORA = datetime(2026, 12, 7, 14, 0, tzinfo=timezone.utc)
URL = "https://exemplo.invalid/origem.jpg"


def test_template_com_foto_leva_o_cabecalho_quando_ha_url():
    variaveis = svc.variaveis_do_toque("joao_novo_atacado_2", {}, midias={"joao_novo_atacado_2": URL})
    assert variaveis["__header_type__"] == "IMAGE"
    assert variaveis["__header_url__"] == URL
    assert variaveis["1"] == "{{primeiro_nome}}"


def test_template_com_foto_sem_url_nao_sai():
    assert svc.variaveis_do_toque("joao_novo_atacado_2", {}, midias={}) is None
    assert svc.variaveis_do_toque("joao_novo_atacado_2", {}, midias={"joao_novo_atacado_2": " "}) is None


def test_template_sem_foto_ignora_as_midias():
    variaveis = svc.variaveis_do_toque("joao_novo_atacado_1", {}, midias={})
    assert "__header_type__" not in variaveis


def test_so_aceita_https():
    assert svc.variaveis_do_toque(
        "joao_novo_atacado_2", {}, midias={"joao_novo_atacado_2": "http://exemplo.invalid/a.jpg"}) is None


def test_matricula_sem_a_foto_do_toque_dois_nao_acontece():
    cadencia = svc.aplicar_chaves(svc.resolver_para_agendar("atacado", "novo", {}), {})
    linha = {"lead_id": "lead-1", "deal_id": "deal-1", "stage_id": "st-1"}
    kw = dict(canal={"id": "canal"}, conversation_id="conv-1", now=AGORA, jobs_do_card=[])
    assert svc._montar_jobs_da_matricula(cadencia, linha, midias={}, **kw) == []
    jobs = svc._montar_jobs_da_matricula(cadencia, linha, midias={"joao_novo_atacado_2": URL}, **kw)
    segundo = next(j for j in jobs if j["metadata"].get("template_name") == "joao_novo_atacado_2")
    assert segundo["metadata"]["template_variables"]["__header_url__"] == URL


def test_leitura_das_midias_falha_fechada():
    with patch("app.follow_up.service.get_supabase", side_effect=RuntimeError("boom")):
        assert svc.carregar_midias_joao() == {}


def test_api_recusa_ligar_sem_a_foto_do_toque_dois():
    with (
        patch("app.follow_up.api.carregar_midias_joao", return_value={}),
        patch("app.follow_up.api._status_dos_templates", return_value=None),
    ):
        problemas = api._problemas_de_ativacao("atacado", "novo", {}, {})
    assert [p.codigo for p in problemas] == ["toque_sem_imagem"]
    assert problemas[0].sequence == 2


def test_api_aceita_com_a_foto():
    with (
        patch("app.follow_up.api.carregar_midias_joao", return_value={"joao_novo_atacado_2": URL}),
        patch("app.follow_up.api._status_dos_templates", return_value=None),
    ):
        assert api._problemas_de_ativacao("atacado", "novo", {}, {}) == []
