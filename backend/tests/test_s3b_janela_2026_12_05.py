"""Horário de envio dos toques do João lido do perfil dele (J2, 02/12/2026).

"Os textos ao lead e os prazos devem ler o horário configurado, nunca um horário fixo no
código." O perfil mora em `sla_seller_config` (hoje 10h–16h, seg–sex, editável no CRM). Os
toques da cadência passam a cair nessa janela. Sem conseguir ler o perfil, vale a janela de
sempre do follow-up (9h–16h, seg–sex): falhar não pode abrir o envio para a madrugada.
"""
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch
from zoneinfo import ZoneInfo

from app.follow_up import service as svc

SP = ZoneInfo("America/Sao_Paulo")
PERFIL = svc.Janela(inicio_min=600, fim_min=960, dias=frozenset({1, 2, 3, 4, 5}))   # 10h–16h


def _sp(dia, hora, minuto=0):
    return datetime(2026, 12, dia, hora, minuto, tzinfo=SP).astimezone(timezone.utc)


def test_dentro_da_janela_nao_muda():
    assert svc.clamp_na_janela(_sp(7, 11, 30), PERFIL) == _sp(7, 11, 30)


def test_antes_do_inicio_vai_para_o_inicio_do_mesmo_dia():
    assert svc.clamp_na_janela(_sp(7, 9, 15), PERFIL) == _sp(7, 10, 0)


def test_depois_do_fim_vai_para_o_proximo_dia_ativo():
    assert svc.clamp_na_janela(_sp(7, 16, 0), PERFIL) == _sp(8, 10, 0)
    assert svc.clamp_na_janela(_sp(11, 17, 0), PERFIL) == _sp(14, 10, 0)   # sexta → segunda


def test_fim_de_semana_vai_para_segunda():
    assert svc.clamp_na_janela(_sp(12, 11, 0), PERFIL) == _sp(14, 10, 0)


def test_perfil_com_sabado_ativo_e_respeitado():
    com_sabado = svc.Janela(600, 960, frozenset({1, 2, 3, 4, 5, 6}))
    assert svc.clamp_na_janela(_sp(12, 11, 0), com_sabado) == _sp(12, 11, 0)


def test_janela_padrao_e_a_de_sempre():
    assert svc.JANELA_PADRAO == svc.Janela(9 * 60, 16 * 60, frozenset({1, 2, 3, 4, 5}))


def _carregar(linhas=None, erro=None):
    svc._janela_do_joao_cache = None
    sb = MagicMock()
    consulta = sb.table.return_value.select.return_value.eq.return_value.eq.return_value
    if erro:
        consulta.limit.return_value.execute.side_effect = erro
    else:
        consulta.limit.return_value.execute.return_value.data = linhas or []
    with (
        patch("app.follow_up.service.get_supabase", return_value=sb),
        patch("app.follow_up.service.get_channel_by_provider_config", return_value={"id": "canal-joao"}),
    ):
        janela = svc.carregar_janela_do_joao()
    svc._janela_do_joao_cache = None
    return janela, sb


def test_le_o_perfil_do_canal_do_joao():
    janela, sb = _carregar([{"window_start_minute": 600, "window_end_minute": 960,
                             "active_weekdays": [1, 2, 3, 4, 5]}])
    assert janela == PERFIL
    assert sb.table.call_args.args[0] == "sla_seller_config"


def test_sem_perfil_ou_com_erro_vale_a_janela_padrao():
    assert _carregar([])[0] == svc.JANELA_PADRAO
    assert _carregar(erro=RuntimeError("boom"))[0] == svc.JANELA_PADRAO


def test_perfil_invalido_vale_a_janela_padrao():
    """Fim antes do início, ou nenhum dia ativo: seria uma janela que nunca abre."""
    assert _carregar([{"window_start_minute": 960, "window_end_minute": 600,
                       "active_weekdays": [1]}])[0] == svc.JANELA_PADRAO
    assert _carregar([{"window_start_minute": 600, "window_end_minute": 960,
                       "active_weekdays": []}])[0] == svc.JANELA_PADRAO


def test_os_toques_da_matricula_caem_na_janela_do_perfil():
    cadencia = svc.aplicar_chaves(svc.resolver_para_agendar("atacado", "novo", {}), {})
    linha = {"lead_id": "lead-1", "deal_id": "deal-1", "stage_id": "st-1"}
    with patch("app.follow_up.service.carregar_janela_do_joao", return_value=PERFIL):
        jobs = svc._montar_jobs_da_matricula(
            cadencia, linha, canal={"id": "canal"}, conversation_id="conv-1",
            now=_sp(7, 9, 20), jobs_do_card=[])
    primeiro = datetime.fromisoformat(jobs[0]["fire_at"])
    assert primeiro == _sp(7, 10, 0)          # 9h20 esperou as 10h do perfil, não saiu às 9h20
    for job in jobs:
        local = datetime.fromisoformat(job["fire_at"]).astimezone(SP)
        assert 10 <= local.hour < 16 and local.isoweekday() <= 5
