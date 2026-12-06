"""API da cadência nova (S3b, 05/12/2026): o resumo de cobrança e os ajustes novos na tela."""
import asyncio
from unittest.mock import patch

from app.follow_up import api
from app.follow_up import service as svc


def test_resumo_de_cobranca_pela_api():
    jobs = [{"metadata": {"template_name": "joao_novo_atacado_1",
                          "cobranca": {"cobrada": False, "categoria": "marketing",
                                       "tipo": "free_entry_point"}}}]
    with (
        patch("app.follow_up.api._jobs_enviados_do_joao", return_value=jobs) as ler,
        patch("app.follow_up.service.registrar_cobrancas", return_value=0) as registrar,
    ):
        corpo = asyncio.run(api.get_joao_cobranca(dias=7))
    registrar.assert_called_once()   # o relatório puxa o retorno da Meta antes de somar
    assert ler.call_args.kwargs == {"dias": 7}
    assert corpo["dias"] == 7
    assert corpo["por_template"]["joao_novo_atacado_1"]["gratis"] == 1
    assert corpo["total"] == {"enviados": 1, "com_retorno": 1, "cobrados": 0, "gratis": 1}


def test_o_periodo_tem_teto():
    with (
        patch("app.follow_up.api._jobs_enviados_do_joao", return_value=[]) as ler,
        patch("app.follow_up.service.registrar_cobrancas", return_value=0),
    ):
        asyncio.run(api.get_joao_cobranca(dias=9999))
    assert ler.call_args.kwargs == {"dias": api.COBRANCA_DIAS_MAXIMO}


def test_os_ajustes_novos_chegam_a_tela_com_tipo_e_limites():
    with patch("app.follow_up.api.carregar_ajustes_joao", return_value=dict(svc.AJUSTES_PADRAO)):
        payload = api._ajustes_payload()
    for chave in svc.AJUSTES_PADRAO:
        assert chave in payload and f"{chave}_codigo" in payload
    assert payload["_tipos"]["teto_diario_ligado"] == "booleano"
    assert payload["_tipos"]["teto_diario_disparos"] == "inteiro"
    assert payload["_limites"]["abertura_hora_fim"] == {"minimo": 1, "maximo": 24}
    assert payload["_limites"]["terceiro_toque"] == {"minimo": 0, "maximo": 1}


def test_put_aceita_zero_so_onde_pode():
    _, problemas = api._ajustes_do_corpo({"teto_diario_ligado": 0, "terceiro_toque": 1})
    assert problemas == []
    _, problemas = api._ajustes_do_corpo({"teto_diario_disparos": 0})
    assert [p.codigo for p in problemas] == ["ajuste_invalido"]
    _, problemas = api._ajustes_do_corpo({"terceiro_toque": 2})
    assert [p.codigo for p in problemas] == ["ajuste_invalido"]
    _, problemas = api._ajustes_do_corpo({"abertura_hora_fim": 25})
    assert [p.codigo for p in problemas] == ["ajuste_invalido"]


def _payload_da(funil, codigo):
    from app.follow_up import cadence_joao as cj
    return api._cadencia_payload(funil, cj.cadencia_do_funil(funil, codigo), {}, {})


def test_cadencia_bloqueada_nao_aparece_como_ligavel():
    """O GET dizia `pode_ligar: true` para a Reposição do Private Label e o PUT recusava."""
    payload = _payload_da("reposicao_private_label", "reposicao")
    assert payload["pode_ligar"] is False
    assert "A4" in payload["bloqueio"]
    assert _payload_da("reposicao_atacado", "reposicao")["bloqueio"] is None
    assert _payload_da("reposicao_atacado", "reposicao")["pode_ligar"] is True


def test_a_tela_sabe_que_a_resposta_encerra():
    payload = _payload_da("atacado", "novo")
    assert payload["resposta_encerra"] is True
    assert payload["adiamento_resposta_dias"] == 0   # não há mais "esperam 3 dias"
