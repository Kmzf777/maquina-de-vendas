"""S5 (05/12/2026): rotas da marcação de "lead bom" e da troca de segmento, e a migração.

A trava do segmento manual é um gatilho no banco: os cenários `_pg` rodam num Postgres de verdade
(descartável), dentro de transação com ROLLBACK. Sem `S5_PSQL` eles pulam:

    S5_PSQL='<comando psql de um Postgres descartável com o schema do CRM>' \\
      python -m pytest -q backend/tests/test_s5_router_e_migracao.py
"""
from __future__ import annotations

import os
import pathlib
import re
import shlex
import subprocess

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.leads import lead_bom as lb
from app.leads import router_lead_bom as rota
from app.leads import segmento_manual as sm

RAIZ = pathlib.Path(__file__).resolve().parents[2]
ARQ = RAIZ / "supabase/migrations/20261205_s5_lead_bom_segmento.sql"


@pytest.fixture
def cli():
    app = FastAPI()
    app.include_router(rota.router)
    return TestClient(app)


# ── Rotas ───────────────────────────────────────────────────────────────────
def test_post_lead_bom_repassa_quem_marcou(cli, monkeypatch):
    visto = {}

    def definir(lead_id, marcado, por):
        visto.update(lead_id=lead_id, marcado=marcado, por=por)
        return {"lead_bom": True, "mudou": True}

    monkeypatch.setattr(lb, "definir", definir)
    r = cli.post("/api/leads/lead-1/lead-bom", json={"marcado": True, "by": "joao@cafecanastra.com"})
    assert r.status_code == 200 and r.json()["lead_bom"] is True
    assert visto == {"lead_id": "lead-1", "marcado": True, "por": "joao@cafecanastra.com"}


def test_post_lead_bom_sem_marcado_e_422(cli):
    assert cli.post("/api/leads/lead-1/lead-bom", json={"by": "x"}).status_code == 422


def test_get_classificacao(cli, monkeypatch):
    monkeypatch.setattr(lb, "estado", lambda lead_id: {"lead_bom": False, "segmento": "atacado"})
    r = cli.get("/api/leads/lead-1/classificacao")
    assert r.status_code == 200 and r.json()["segmento"] == "atacado"


def test_post_segmento(cli, monkeypatch):
    monkeypatch.setattr(sm, "trocar", lambda lead_id, segmento, por: {
        "segmento": "private_label", "mudou": True, "cards": [], "por": por})
    r = cli.post("/api/leads/lead-1/segmento", json={"segmento": "private_label", "by": "joao@x"})
    assert r.status_code == 200 and r.json()["por"] == "joao@x"


def test_segmento_invalido_e_400_com_a_mensagem(cli, monkeypatch):
    def trocar(*_a):
        raise sm.SegmentoInvalido("Brinde conta como Private Label")
    monkeypatch.setattr(sm, "trocar", trocar)
    r = cli.post("/api/leads/lead-1/segmento", json={"segmento": "brinde"})
    assert r.status_code == 400 and "Private Label" in r.json()["detail"]


@pytest.mark.parametrize("exc,status", [(lb.LeadNaoEncontrado("x"), 404), (lb.Indisponivel("x"), 503)])
def test_erros_viram_404_e_503(cli, monkeypatch, exc, status):
    def estoura(*_a):
        raise exc
    monkeypatch.setattr(lb, "definir", estoura)
    monkeypatch.setattr(lb, "estado", estoura)
    monkeypatch.setattr(sm, "trocar", estoura)
    assert cli.post("/api/leads/l/lead-bom", json={"marcado": True}).status_code == status
    assert cli.get("/api/leads/l/classificacao").status_code == status
    assert cli.post("/api/leads/l/segmento", json={"segmento": "atacado"}).status_code == status


def test_erros_do_segmento_sao_os_mesmos_do_lead_bom():
    """Uma classe só por erro: a rota trata os dois serviços com o mesmo `except`."""
    assert sm.LeadNaoEncontrado is lb.LeadNaoEncontrado and sm.Indisponivel is lb.Indisponivel


def test_rota_registrada_no_app():
    main = (RAIZ / "backend/app/main.py").read_text(encoding="utf-8")
    assert "from app.leads.router_lead_bom import router as lead_bom_router" in main
    assert "app.include_router(lead_bom_router)" in main


# ── Migração: leitura do arquivo ────────────────────────────────────────────
def _sql() -> str:
    return ARQ.read_text(encoding="utf-8")


def _corpo() -> str:
    """Só o que executa: sem as linhas de comentário (o bloco de desfazer é comentário)."""
    return "\n".join(l for l in _sql().splitlines() if not l.lstrip().startswith("--")).lower()


def test_migracao_em_transacao_e_reexecutavel():
    c = _corpo()
    assert "begin;" in c and "commit;" in c
    for col in ("lead_bom boolean not null default false", "lead_bom_em timestamptz", "lead_bom_por text",
                "segmento_fonte text", "segmento_por text", "segmento_em timestamptz"):
        assert f"add column if not exists {col}" in c, col
    assert "create or replace function public.fn_leads_segmento_manual" in c
    assert "drop trigger if exists trg_leads_segmento_manual on public.leads" in c
    assert "drop constraint if exists ad_conversions_stage_check" in c
    assert "create or replace view analytics.vw_lead_classificacao" in c


def test_migracao_nao_apaga_nem_reescreve_dado():
    c = _corpo()
    assert "drop column" not in c and "delete from" not in c and "truncate" not in c
    assert not re.search(r"\bupdate\s+public\.", c)


def test_migracao_aceita_a_etapa_lead_bom_sem_tirar_as_antigas():
    bloco = _corpo().split("ad_conversions_stage_check", 2)[2].split(";", 1)[0]
    assert set(re.findall(r"'([a-z_]+)'", bloco)) == {"lead", "qualified", "opportunity", "purchase", "lead_bom"}


def test_migracao_so_aceita_fonte_manual_ou_automatico():
    bloco = _corpo().split("leads_segmento_fonte_check", 2)[2].split(";", 1)[0]
    assert set(re.findall(r"'([a-z_]+)'", bloco)) == {"manual", "automatico"}


def test_migracao_traz_o_desfazer_como_comentario():
    s = _sql()
    assert "-- DESFAZER" in s
    desfazer = s.split("-- DESFAZER", 1)[1].lower()
    for trecho in ("drop trigger if exists trg_leads_segmento_manual", "drop view if exists analytics.vw_lead_classificacao",
                   "drop column if exists lead_bom", "drop column if exists segmento_fonte"):
        assert trecho in desfazer, trecho


def test_brinde_nao_entra_em_lugar_nenhum_da_migracao():
    assert "brinde" not in _corpo()


# ── Migração num Postgres de verdade (opcional) ─────────────────────────────
PSQL = os.environ.get("S5_PSQL", "")
precisa_pg = pytest.mark.skipif(not PSQL, reason="sem S5_PSQL (Postgres descartável)")
LEAD = "55555555-0000-0000-0000-0000000000b1"


def _psql(sql: str) -> str:
    r = subprocess.run(shlex.split(PSQL) + ["-X", "-q", "-A", "-t", "-v", "ON_ERROR_STOP=1"],
                       input=sql, text=True, capture_output=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr.strip() or r.stdout.strip()
    return r.stdout


def _cenario(passos: str) -> list[str]:
    corpo = re.sub(r"(?im)^\s*(begin|commit)\s*;\s*$", "", _sql())
    out = _psql(f"""
begin;
{corpo}
{corpo}
insert into public.leads (id, phone, name, stage, segmento) values ('{LEAD}', '5599700000s5', 'Teste S5', 'qualificando', 'atacado');
{passos}
select 'r=' || coalesce(segmento,'null') || '|' || coalesce(segmento_fonte,'null') from public.leads where id='{LEAD}';
rollback;
""")
    return [x.strip()[2:] for x in out.splitlines() if x.startswith("r=")]


@precisa_pg
def test_pg_escrita_automatica_marca_fonte_automatico():
    assert _cenario(f"update public.leads set segmento='private_label' where id='{LEAD}';") == ["private_label|automatico"]


@precisa_pg
def test_pg_depois_do_manual_a_escrita_automatica_nao_vence():
    assert _cenario(f"""
update public.leads set segmento='private_label', segmento_fonte='manual', segmento_por='joao', segmento_em=now() where id='{LEAD}';
update public.leads set segmento='consumo' where id='{LEAD}';
update public.leads set segmento=null, stage='triagem' where id='{LEAD}';
""") == ["private_label|manual"]


@precisa_pg
def test_pg_outra_troca_manual_vence_a_anterior():
    assert _cenario(f"""
update public.leads set segmento='private_label', segmento_fonte='manual', segmento_por='joao', segmento_em=now() where id='{LEAD}';
update public.leads set segmento='exportacao', segmento_fonte='manual', segmento_por='admin', segmento_em=now() + interval '1 second' where id='{LEAD}';
""") == ["exportacao|manual"]


@precisa_pg
def test_pg_outros_campos_continuam_gravando_com_segmento_manual():
    out = _psql(f"""
begin;
{re.sub(r"(?im)^\s*(begin|commit)\s*;\s*$", "", _sql())}
insert into public.leads (id, phone, name, stage, segmento) values ('{LEAD}', '5599700000s5', 'Teste S5', 'qualificando', 'atacado');
update public.leads set segmento='private_label', segmento_fonte='manual', segmento_em=now() where id='{LEAD}';
update public.leads set name='Outro nome', segmento='consumo' where id='{LEAD}';
select 'r=' || name || '|' || segmento from public.leads where id='{LEAD}';
rollback;
""")
    assert "r=Outro nome|private_label" in out
