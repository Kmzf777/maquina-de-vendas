"""H1(b), 07/12/2026: "Taxa de repasse 244,8%" no painel de 06/12/2026.

Causa: `dashboard_kpis.qualification_rate` dividia TODOS os repasses do período pelos leads
atendidos no período. São populações diferentes: em 06/12 houve 71 repasses, mas 61 eram o
resgate de madrugada dos leads presos nos botões (acerto 3 do deploy), gente que tinha
conversado dias ou meses antes e não falou com a Valéria naquele dia. 71 ÷ 29 = 244,8%.

Conta certa: dos leads atendidos no período, quantos foram repassados no período. O numerador
passa a ser repasse DE LEAD ATENDIDO; a taxa nunca passa de 100%. O cartão "Repassados"
(`handoffs`) continua contando todo repasse, resgate incluído.

Dois testes: um estático (roda no CI) e um contra Postgres de verdade (`F8_PSQL`, igual ao
test_f8_painel_pg.py, de onde vêm os ajudantes).
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

_AQUI = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("f8_painel_pg", _AQUI / "test_f8_painel_pg.py")
f8 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(f8)

MIGRACAO = _AQUI.parents[1] / "supabase" / "migrations" / "20261207_h1b_taxa_repasse.sql"
DESFAZER = _AQUI.parents[1] / "scripts" / "f8" / "rollback_20261207_h1b_taxa_repasse.sql"


def test_migracao_existe_e_restringe_o_numerador_aos_atendidos():
    assert MIGRACAO.exists(), "falta a migração 20261207_h1b_taxa_repasse.sql"
    sql = MIGRACAO.read_text(encoding="utf-8")
    assert "rep_atendidos" in sql
    # o cartão "Repassados" não muda: continua count(*) de rep
    assert "(SELECT count(*) FROM rep)," in sql
    # não é teto: nada de LEAST(…, 1) para esconder o erro
    assert "least(" not in sql.lower()
    assert DESFAZER.exists(), "falta o desfazer da migração"


@f8._precisa_pg
def test_resgate_de_lead_que_nao_conversou_no_periodo_nao_entra_na_taxa():
    L1, L2, L3, C1, C2, C3 = f8.L1, f8.L2, f8.L3, f8.C1, f8.C2, f8.C3
    out = f8._cenario(
        # L1: conversou em junho e foi repassado em junho
        f8._msg(L1, C1, "user", None, "2019-06-11 09:00-03")
        + f8._msg(L1, C1, "assistant", "valeria_botoes", "2019-06-11 09:01-03")
        + f8._repasse(L1, C1, "2019-06-11 09:31-03")
        # L2: conversou em MAIO, ficou preso; o resgate o repassa em junho, sem conversa nova
        + f8._msg(L2, C2, "user", None, "2019-05-11 09:00-03")
        + f8._msg(L2, C2, "assistant", "valeria_botoes", "2019-05-11 09:01-03")
        + f8._repasse(L2, C2, "2019-06-06 01:40-03")
        # L3: conversou em junho, não foi repassado
        + f8._msg(L3, C3, "user", None, "2019-06-11 10:00-03")
        + f8._msg(L3, C3, "assistant", "agent", "2019-06-11 10:01-03")
        + f"select 'rep=' || handoffs || '|atend=' || attended_leads || '|taxa=' || qualification_rate from {f8.KPIS};\n")
    # antes da correção: taxa=1.0000 (2 repasses ÷ 2 atendidos); com 61 resgates, 244,8%
    assert "rep=2|atend=2|taxa=0.5000" in out, out


@f8._precisa_pg
def test_taxa_normal_nao_muda_quando_todo_repassado_conversou_no_periodo():
    L1, L2, L3, C1, C2, C3 = f8.L1, f8.L2, f8.L3, f8.C1, f8.C2, f8.C3
    out = f8._cenario(
        "".join(f8._msg(l, c, "user", None, "2019-06-11 09:00-03")
                + f8._msg(l, c, "assistant", "valeria_botoes", "2019-06-11 09:01-03")
                for l, c in ((L1, C1), (L2, C2), (L3, C3)))
        + f8._repasse(L1, C1, "2019-06-11 09:31-03")
        + f8._repasse(L2, C2, "2019-06-11 09:31-03")
        + f"select 'rep=' || handoffs || '|taxa=' || qualification_rate from {f8.KPIS};\n")
    assert "rep=2|taxa=0.6667" in out, out


if __name__ == "__main__":
    import sys
    falhas = 0
    for nome, fn in sorted((n, f) for n, f in list(globals().items()) if n.startswith("test_") and callable(f)):
        try:
            fn(); print(f"ok     {nome}")
        except Exception as exc:  # noqa: BLE001
            falhas += 1; print(f"FALHOU {nome}: {exc}")
    sys.exit(1 if falhas else 0)
