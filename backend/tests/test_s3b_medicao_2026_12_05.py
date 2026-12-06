"""Medição no primeiro envio real (P4, 05/12/2026): gravar, do retorno da Meta, se cada
toque foi cobrado e em qual categoria. É o que decide o 3º toque (o número do João pega a
janela gratuita do anúncio?) e mostra se a abertura ficou mesmo como utilidade.

A Meta manda isso no aviso de status de cada mensagem (`statuses[].pricing`), e o CRM já
guarda o aviso inteiro em `meta_webhook_logs`. Aqui só se LÊ de lá, com filtro de data.
"""
from unittest.mock import MagicMock, patch

from app.follow_up import service as svc


def _status(wamid, *, billable=True, category="marketing", tipo="regular", status="sent", pricing=True):
    s = {"id": wamid, "status": status, "recipient_id": "5511999990000"}
    if pricing:
        s["pricing"] = {"billable": billable, "pricing_model": "PMP", "category": category, "type": tipo}
    return s


def _payload(*statuses):
    return {"entry": [{"changes": [{"value": {"statuses": list(statuses)}}]}]}


def test_extrai_cobrada_categoria_e_tipo():
    assert svc.extrair_cobranca(_status("w1")) == {
        "cobrada": True, "categoria": "marketing", "tipo": "regular", "modelo": "PMP"}


def test_janela_gratuita_do_anuncio_aparece_como_nao_cobrada():
    cobranca = svc.extrair_cobranca(_status("w1", billable=False, tipo="free_entry_point"))
    assert cobranca["cobrada"] is False and cobranca["tipo"] == "free_entry_point"


def test_status_sem_pricing_nao_inventa_nada():
    assert svc.extrair_cobranca(_status("w1", pricing=False)) is None
    assert svc.extrair_cobranca({}) is None
    assert svc.extrair_cobranca({"id": "w1", "pricing": {"category": "marketing"}}) is None


def test_cobrancas_de_um_payload_por_wamid():
    payload = _payload(_status("w1"), _status("w2", category="utility"),
                       _status("w3", pricing=False, status="read"))
    assert set(svc.cobrancas_do_payload(payload)) == {"w1", "w2"}
    assert svc.cobrancas_do_payload(payload)["w2"]["categoria"] == "utility"
    assert svc.cobrancas_do_payload({}) == {}
    assert svc.cobrancas_do_payload(None) == {}


def test_resumo_por_template():
    jobs = [
        {"metadata": {"template_name": "joao_novo_atacado_1",
                      "cobranca": {"cobrada": True, "categoria": "marketing", "tipo": "regular"}}},
        {"metadata": {"template_name": "joao_novo_atacado_1",
                      "cobranca": {"cobrada": False, "categoria": "marketing", "tipo": "free_entry_point"}}},
        {"metadata": {"template_name": "joao_novo_atacado_1"}},                      # ainda sem retorno
        {"metadata": {"template_name": "joao_abertura_atacado",
                      "cobranca": {"cobrada": True, "categoria": "marketing", "tipo": "regular"}}},
        {"metadata": {"acao": "mover_etapa"}},                                        # não é envio
    ]
    resumo = svc.resumo_de_cobranca(jobs)
    assert resumo["joao_novo_atacado_1"] == {
        "enviados": 3, "com_retorno": 2, "cobrados": 1, "gratis": 1,
        "categorias": {"marketing": 2}, "tipos": {"regular": 1, "free_entry_point": 1},
        "categoria_pedida": "MARKETING", "categoria_divergente": False,
    }
    # a abertura foi pedida como utilidade e a Meta cobrou como marketing: tem de aparecer
    assert resumo["joao_abertura_atacado"]["categoria_divergente"] is True


def _registrar(jobs, logs):
    sb = MagicMock()
    with (
        patch("app.follow_up.service.get_supabase", return_value=sb),
        patch("app.follow_up.service._jobs_sem_cobranca", return_value=jobs),
        patch("app.follow_up.service._status_recentes_da_meta", return_value=logs) as ler,
    ):
        gravados = svc.registrar_cobrancas()
    return gravados, sb, ler


def test_grava_a_cobranca_no_job_do_toque():
    jobs = [{"id": "j1", "wamid": "w1", "sent_at": "2026-12-07T14:00:00+00:00",
             "metadata": {"template_name": "joao_novo_atacado_1"}}]
    gravados, sb, _ = _registrar(jobs, [_payload(_status("w1", billable=False, tipo="free_entry_point"))])
    assert gravados == 1
    update = sb.table.return_value.update.call_args.args[0]
    assert update["metadata"]["cobranca"]["tipo"] == "free_entry_point"
    assert update["metadata"]["template_name"] == "joao_novo_atacado_1"   # não apaga o resto


def test_sem_job_pendente_nao_le_o_log_da_meta():
    gravados, _sb, ler = _registrar([], [])
    assert gravados == 0
    ler.assert_not_called()


def test_retorno_que_ainda_nao_chegou_fica_para_a_proxima():
    jobs = [{"id": "j1", "wamid": "w1", "sent_at": "2026-12-07T14:00:00+00:00", "metadata": {}}]
    gravados, sb, _ = _registrar(jobs, [_payload(_status("outro"))])
    assert gravados == 0
    sb.table.return_value.update.assert_not_called()


def test_a_leitura_do_log_tem_data_e_limite():
    """Regra da casa: nunca varrer `meta_webhook_logs`."""
    sb = MagicMock()
    consulta = sb.table.return_value.select.return_value
    svc._status_recentes_da_meta(sb, desde="2026-12-07T14:00:00+00:00")
    assert sb.table.call_args.args[0] == "meta_webhook_logs"
    assert consulta.gte.call_args.args == ("received_at", "2026-12-07T14:00:00+00:00")
    encadeado = consulta.gte.return_value
    assert encadeado.eq.called and encadeado.eq.return_value.order.return_value.limit.called


# ── quando a medição roda ────────────────────────────────────────────────────────

def test_sem_envio_recente_o_tick_nao_toca_no_banco():
    svc._cobranca_pendente_ate = None
    with patch("app.follow_up.service._tick_cobrancas") as tick:
        svc.tick_cobrancas_se_pendente()
    tick.assert_not_called()


def test_depois_de_um_envio_o_tick_roda_e_a_marca_expira():
    from datetime import datetime, timedelta, timezone
    agora = datetime(2026, 12, 7, 14, 0, tzinfo=timezone.utc)
    svc.marcar_cobranca_pendente(agora)
    with patch("app.follow_up.service._tick_cobrancas") as tick:
        svc.tick_cobrancas_se_pendente(agora + timedelta(hours=1))
        svc.tick_cobrancas_se_pendente(agora + timedelta(days=4))
    assert tick.call_count == 1
    svc._cobranca_pendente_ate = None


def test_agendador_com_tudo_desligado_nao_roda_as_rotinas_novas():
    with (
        patch("app.follow_up.service.carregar_overrides_joao", return_value={}),
        patch("app.follow_up.service._tick_em_atencao") as atencao,
        patch("app.follow_up.service._tick_cobrancas") as cobrancas,
        patch("app.follow_up.service.get_supabase") as sb,
        patch.dict("os.environ", {"REHEARSAL_MODE": "false"}),
    ):
        assert svc.agendar_cadencias_joao() == 0
    atencao.assert_not_called()
    cobrancas.assert_not_called()
    sb.assert_not_called()
