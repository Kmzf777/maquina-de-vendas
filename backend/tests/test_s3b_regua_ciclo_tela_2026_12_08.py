"""A tela e a API da reposição pelo ciclo (S3b, 08/12/2026; H56/H64).

Os dias da reposição do atacado saem do ciclo de cada cliente. O payload diz isso
(`regua_por_ciclo`), e o PUT recusa gravar gatilho ou dias para ela: um número gravado
apareceria configurado na tela e o motor nunca o leria.
"""
from app.follow_up import api
from app.follow_up import cadence_joao as cj


def _payload(funil, codigo):
    return api._cadencia_payload(funil, cj.cadencia_do_funil(funil, codigo), {}, {})


def test_payload_marca_a_regua_por_ciclo():
    assert _payload("reposicao_atacado", "reposicao")["regua_por_ciclo"] is True
    assert _payload("atacado", "novo")["regua_por_ciclo"] is False


def test_put_recusa_gatilho_e_dias_na_regua_por_ciclo():
    problemas = api._problemas_da_regua_por_ciclo(
        "reposicao_atacado", "reposicao", {"gatilho_dias": 60, "toques": {"2": {"dias": 20}}})
    assert [p.codigo for p in problemas] == ["regua_por_ciclo", "regua_por_ciclo"]
    assert "ciclo" in problemas[0].mensagem


def test_put_aceita_template_e_liga_desliga_na_regua_por_ciclo():
    assert api._problemas_da_regua_por_ciclo(
        "reposicao_atacado", "reposicao",
        {"ativa": False, "gatilho_dias": None, "toques": {"1": {"template_name": "x", "dias": None}}}) == []


def test_put_de_cadencia_comum_nao_e_afetado():
    assert api._problemas_da_regua_por_ciclo(
        "atacado", "novo", {"gatilho_dias": 5, "toques": {"2": {"dias": 3}}}) == []
