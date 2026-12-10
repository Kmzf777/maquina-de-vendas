"""P6 — a migração 20261006c (o kit entra no banco): reexecutável, não semeia nem apaga.

Os três CHECKs que ela criou (pares funil × cadência, teto de toques, chaves de ajuste)
foram REDEFINIDOS pela `20261205_s3b_cadencia.sql` (régua de 05/12/2026). O cruzamento
código × migração deles mora agora em `test_s3b_migracao_2026_12_05.py`.
"""
import re
from pathlib import Path

import pytest

SQL = (Path(__file__).resolve().parents[2] / "supabase" / "migrations"
       / "20261006c_followup_kit.sql")


@pytest.fixture(scope="module")
def sql():
    return SQL.read_text(encoding="utf-8")


# test_cada_funil_aceita_exatamente_as_cadencias_do_codigo -> test_s3b_migracao_2026_12_05.py (K1: o kit mudou de funil; a 20261205 redefiniu o CHECK)
# test_o_check_de_toques_bate_com_o_codigo -> test_s3b_migracao_2026_12_05.py::test_o_teto_de_toques_bate_com_o_codigo (A3/A4/N43: tetos novos)
# test_a_chave_do_ajuste_novo_e_as_antigas -> test_s3b_migracao_2026_12_05.py::test_as_chaves_de_ajuste_sao_as_do_codigo (9 chaves novas)


def _comandos(sql: str) -> str:
    """O SQL sem os comentários `--` — o que de fato executa."""
    return "\n".join(linha.split("--", 1)[0] for linha in sql.splitlines())


def test_reexecutavel_e_nao_semeia_nem_apaga(sql):
    comandos = _comandos(sql)
    assert len(re.findall(r"DROP CONSTRAINT IF EXISTS", comandos)) == 3
    assert len(re.findall(r"ADD CONSTRAINT", comandos)) == 3
    for proibido in (r"\bINSERT\b", r"\bDELETE\b", r"DROP\s+TABLE", r"TRUNCATE",
                     r"\bUPDATE\b"):
        assert not re.search(proibido, comandos, re.I), proibido
    assert "follow_up_jobs" not in comandos
    assert re.search(r"^BEGIN;", comandos, re.M) and re.search(r"^COMMIT;", comandos, re.M)
    assert "NOTIFY pgrst" in comandos
