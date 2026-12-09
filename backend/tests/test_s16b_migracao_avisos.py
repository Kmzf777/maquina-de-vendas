"""Migração dos avisos do pop-up "Em atenção" (S16b): só acrescenta, um aviso por episódio, fechada para a API pública."""
from pathlib import Path
import re

MIGRACAO = Path(__file__).resolve().parents[2] / "supabase" / "migrations" / "20261209_s16b_avisos_em_atencao.sql"
VOLTA = Path(__file__).resolve().parents[2] / "scripts" / "s16" / "rollback_20261209_s16b_avisos_em_atencao.sql"


def _sql() -> str:
    return re.sub(r"--[^\n]*", "", MIGRACAO.read_text(encoding="utf-8")).lower()


def test_so_cria_tabelas_novas():
    sql = _sql()
    assert "create table if not exists public.avisos_em_atencao " in sql
    assert "create table if not exists public.avisos_em_atencao_vistos" in sql
    # Nenhum comando que mude o que já existe (começo de linha: "on delete" e "grant ... update" valem).
    assert not re.search(r"^\s*(alter table public\.(?!avisos_em_atencao)|drop |delete |update |truncate )", sql, re.M)


def test_um_aviso_por_cliente_origem_e_episodio():
    sql = _sql()
    assert re.search(r"unique\s*\(\s*lead_id\s*,\s*origem\s*,\s*episodio\s*\)", sql)
    assert "check (origem in ('regua', 'alerta'))" in sql
    assert re.search(r"primary key\s*\(\s*aviso_id\s*,\s*user_id\s*\)", sql)


def test_fechada_para_anon_e_authenticated():
    sql = _sql()
    for t in ("avisos_em_atencao", "avisos_em_atencao_vistos"):
        assert f"alter table public.{t} enable row level security" in sql
        assert f"revoke all on public.{t} from anon, authenticated" in sql


def test_tem_volta():
    volta = VOLTA.read_text(encoding="utf-8").lower()
    assert "drop table if exists public.avisos_em_atencao_vistos" in volta
    assert "drop table if exists public.avisos_em_atencao" in volta
