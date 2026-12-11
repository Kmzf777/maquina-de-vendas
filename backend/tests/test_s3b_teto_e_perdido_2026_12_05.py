"""Fila com teto diário e "Em atenção → Perdido" (E15, E22, R1, N9 — 05/12/2026).

E15, palavras do Rafael: "sistema deve funcionar através de fila com teto diário e
posteriormente removemos o teto, configurável no CRM". O teto e a fila já existiam
(`teto_diario_disparos`, adiamento no envio); o que entra aqui:

- a chave `teto_diario_ligado` (remover o teto sem perder o número);
- a ORDEM documentada de quem entra primeiro quando o teto aperta;
- a abertura nova nunca é segurada e, desde 11/12/2026 (H113, palavras do Rafael: "abertura
  de repasse nao conta como follow-up"), também não conta no consumo do dia;
- N9: card em "Em atenção" há 30 dias vira Perdido — só os que a régua NOVA moveu.
"""
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

from app.follow_up import cadence_joao as cj
from app.follow_up import service as svc

AGORA = datetime(2026, 12, 7, 14, 0, tzinfo=timezone.utc)


# ── teto ─────────────────────────────────────────────────────────────────────────

def test_o_teto_nasce_ligado_e_o_padrao_de_codigo_continua_100():
    """O valor de partida (referência 250, E22) é o Rafael quem grava ao ligar, pela tela."""
    assert svc.AJUSTES_PADRAO["teto_diario_ligado"] == 1
    assert svc.AJUSTES_PADRAO["teto_diario_disparos"] == 100
    assert "teto_diario_ligado" in svc.AJUSTES_BOOLEANOS


def test_saldo_com_o_teto_ligado_e_o_que_sobra():
    assert svc.saldo_do_dia({"teto_diario_ligado": 1, "teto_diario_disparos": 250}, 40) == 210
    assert svc.saldo_do_dia({"teto_diario_ligado": 1, "teto_diario_disparos": 250}, 300) == 0


def test_saldo_com_o_teto_removido_e_sem_limite():
    assert svc.saldo_do_dia({"teto_diario_ligado": 0, "teto_diario_disparos": 250}, 9999) == svc.SEM_TETO


def test_contagem_ilegivel_nao_abre_o_teto_mesmo_removido():
    """Não saber o que já saiu é razão para parar — exceto quando o teto foi REMOVIDO de
    propósito: aí não há o que contar."""
    assert svc.saldo_do_dia(
        {"teto_diario_ligado": 1, "teto_diario_disparos": 250}, svc.DISPAROS_ILEGIVEIS) == 0


def test_ordem_da_fila_quando_o_teto_aperta():
    assert svc.ORDEM_DA_FILA == ("kit", "proposta", "em_conversa", "novo", "reposicao")
    pares = svc.pares_em_ordem_de_fila()
    codigos = [c.codigo for _f, c in pares]
    assert codigos.index("kit") < codigos.index("proposta") < codigos.index("em_conversa")
    assert codigos.index("em_conversa") < codigos.index("novo") < codigos.index("reposicao")
    # todas as cadências de todos os funis estão na fila, uma vez cada
    todos = [(f.codigo, c.codigo) for f in cj.FUNIS for c in cj.cadencias_do_funil(f.codigo)]
    assert sorted((f.codigo, c.codigo) for f, c in pares) == sorted(todos)


def test_abertura_nova_nao_conta_no_consumo_do_dia():
    """H113 (11/12/2026): "abertura de repasse nao conta como follow-up"."""
    assert not svc.job_consome_o_teto({"job_type": "handoff_rescue", "metadata": {"abertura": "nova"}})
    assert not svc.job_consome_o_teto({"job_type": "handoff_rescue", "metadata": {}})
    assert svc.job_consome_o_teto({"job_type": "joao_novo", "metadata": {"template_name": "x"}})
    assert not svc.job_consome_o_teto({"job_type": "joao_novo", "metadata": {"acao": "mover_etapa"}})


def test_envio_nao_segura_ninguem_com_o_teto_removido():
    from app.follow_up import scheduler as sch
    with (
        patch("app.follow_up.scheduler.carregar_ajustes_joao",
              return_value={**svc.AJUSTES_PADRAO, "teto_diario_ligado": 0}),
        patch("app.follow_up.scheduler.disparos_de_hoje", return_value=10 ** 5),
        patch("app.follow_up.scheduler.get_supabase"),
    ):
        assert sch._orcamento_joao_do_tick(AGORA) > 10 ** 6


# ── Em atenção → Perdido (N9) ────────────────────────────────────────────────────

def test_nasce_desligada_e_com_30_dias():
    assert svc.AJUSTES_PADRAO["em_atencao_para_perdido"] == 0
    assert svc.AJUSTES_PADRAO["em_atencao_dias"] == 30
    assert svc.FUNIS_DO_EM_ATENCAO == ("atacado", "private_label", "degustacao")


def _mover(regua=cj.VERSAO_REGUA, status="sent", deal="deal-1"):
    return {"status": status, "metadata": {"acao": "mover_etapa", "regua": regua, "deal_id": deal}}


def test_so_vale_card_que_a_regua_nova_moveu():
    assert svc.movido_pela_regua_nova([_mover()], "deal-1") is True
    assert svc.movido_pela_regua_nova([_mover(regua=None)], "deal-1") is False     # régua antiga
    assert svc.movido_pela_regua_nova([_mover(status="cancelled")], "deal-1") is False
    assert svc.movido_pela_regua_nova([_mover(deal="outro")], "deal-1") is False
    assert svc.movido_pela_regua_nova([], "deal-1") is False                        # base parada


def test_quem_nunca_respondeu_fecha_com_motivo_automatico():
    assert svc.destino_do_em_atencao(lead_ja_respondeu=False) == (
        svc.PERDIDO_SEM_RESPOSTA, "sem_resposta")


def test_quem_ja_conversou_fecha_sem_motivo_e_gera_alerta():
    assert svc.destino_do_em_atencao(lead_ja_respondeu=True) == (svc.PERDIDO_MOTIVO_PENDENTE, None)


def _varrer(ajustes, *, respondeu=False, jobs=None):
    sb = MagicMock()
    sb.rpc.return_value.execute.return_value.data = [
        {"lead_id": "lead-1", "deal_id": "deal-1", "stage_id": "st-atencao"}]
    padrao = {**svc.AJUSTES_PADRAO, **ajustes}
    with (
        patch("app.follow_up.service.get_supabase", return_value=sb),
        patch("app.follow_up.service.carregar_ajustes_joao", return_value=padrao),
        patch("app.follow_up.service.get_channel_by_provider_config", return_value={"id": "canal"}),
        patch("app.follow_up.service._jobs_joao_dos_leads",
              return_value=[_mover()] if jobs is None else jobs),
        patch("app.follow_up.service._lead_ja_respondeu_ao_joao", return_value=respondeu),
        patch("app.follow_up.service._fechar_card_como_perdido", return_value=True) as fechar,
        patch("app.follow_up.service._alertar_motivo_pendente") as alertar,
        patch("app.follow_up.service._jobs_do_card", side_effect=lambda jobs, lead, deal: jobs),
    ):
        feitos = svc.varrer_em_atencao_para_perdido(now=AGORA)
    return feitos, sb, fechar, alertar


def test_chave_desligada_nao_consulta_nada():
    feitos, sb, fechar, _ = _varrer({"em_atencao_para_perdido": 0})
    assert feitos == 0
    sb.rpc.assert_not_called()
    fechar.assert_not_called()


def test_chave_ligada_fecha_quem_nunca_respondeu_sem_alerta():
    feitos, sb, fechar, alertar = _varrer({"em_atencao_para_perdido": 1})
    assert feitos == len(svc.FUNIS_DO_EM_ATENCAO)
    args = sb.rpc.call_args_list[0].args[1]
    assert args["p_stage_key"] == "em_atencao" and args["p_stage_days"] == 30
    assert fechar.call_args.kwargs["codigo"] == "sem_resposta"
    alertar.assert_not_called()


def test_quem_ja_conversou_gera_alerta_para_o_joao_marcar_o_motivo():
    _feitos, _sb, fechar, alertar = _varrer({"em_atencao_para_perdido": 1}, respondeu=True)
    assert fechar.call_args.kwargs["codigo"] is None
    assert alertar.call_count == len(svc.FUNIS_DO_EM_ATENCAO)


def test_base_parada_nao_e_tocada():
    feitos, _sb, fechar, _ = _varrer({"em_atencao_para_perdido": 1}, jobs=[_mover(regua=None)])
    assert feitos == 0
    fechar.assert_not_called()
