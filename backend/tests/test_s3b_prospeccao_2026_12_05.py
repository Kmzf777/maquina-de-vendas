"""Prospecção da cadência nova do João (S3b, 05/12/2026): A3 + P4, D5 e a trava de base fria.

- Novo, Em conversa e Proposta têm 2 toques ligados; o 3º existe, atrás da chave
  `terceiro_toque`, que nasce desligada (P4: só liga depois de medir a janela gratuita).
- Os toques já nascem com o nome do template (a tela não preenche mais texto).
- Resposta do lead ENCERRA a matrícula (antes só adiava 3 dias).
- "parar" digitado depois de um toque automático é saída (D5).
- Trava de base fria: prospecção só pega card com mensagem recente.
"""
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import pytest

from app.follow_up import cadence_joao as cj
from app.follow_up import service as svc

AGORA = datetime(2026, 12, 7, 14, 0, tzinfo=timezone.utc)  # segunda, 11h em São Paulo (dia 3 = quinta)

ESPERADO = {
    # (funil, cadência): (dias dos toques, templates)
    ("atacado", "novo"): ((0, 2, 4), ("joao_novo_atacado_1", "joao_novo_atacado_2", "joao_despedida")),
    ("private_label", "novo"): ((0, 2, 4), ("joao_novo_pl_1", "joao_novo_pl_2", "joao_despedida")),
    ("atacado", "em_conversa"): ((0, 3, 7), ("joao_conversa_1", "joao_conversa_atacado_2", "joao_despedida")),
    ("private_label", "em_conversa"): ((0, 3, 7), ("joao_conversa_1", "joao_conversa_pl_2", "joao_despedida")),
    ("atacado", "proposta"): ((0, 3, 7), ("joao_proposta_1", "joao_proposta_2", "joao_despedida")),
    ("private_label", "proposta"): ((0, 3, 7), ("joao_proposta_1", "joao_proposta_2", "joao_despedida")),
}


@pytest.mark.parametrize("par", sorted(ESPERADO))
def test_toques_declarados(par):
    funil, codigo = par
    dias, templates = ESPERADO[par]
    toques = cj.cadencia_do_funil(funil, codigo).touches
    assert tuple(t.offset.days for t in toques) == dias
    assert tuple(t.template_name for t in toques) == templates


@pytest.mark.parametrize("par", sorted(ESPERADO))
def test_so_o_terceiro_toque_tem_chave(par):
    toques = cj.cadencia_do_funil(*par).touches
    assert [t.chave for t in toques] == [None, None, cj.CHAVE_TERCEIRO_TOQUE]


@pytest.mark.parametrize("par", sorted(ESPERADO))
def test_gatilhos_nao_mudaram(par):
    cadencia = cj.cadencia_do_funil(*par)
    if par[1] == "proposta":
        assert (cadencia.gatilho_dias, cadencia.gatilho_silencio_dias) == (1, 0)
    else:
        assert (cadencia.gatilho_dias, cadencia.gatilho_silencio_dias) == (2, 2)
    assert cadencia.etapa_final_key == "em_atencao"
    assert cadencia.ativa is False


def test_chave_desligada_tira_o_terceiro_toque():
    toques = cj.cadencia_do_funil("atacado", "novo").touches
    assert [t.sequence for t in cj.toques_ligados(toques, {"terceiro_toque": 0})] == [1, 2]
    assert [t.sequence for t in cj.toques_ligados(toques, {})] == [1, 2]
    assert [t.sequence for t in cj.toques_ligados(toques, None)] == [1, 2]


def test_chave_ligada_devolve_os_tres():
    toques = cj.cadencia_do_funil("atacado", "novo").touches
    assert [t.sequence for t in cj.toques_ligados(toques, {"terceiro_toque": 1})] == [1, 2, 3]


def test_terceiro_toque_nasce_desligado_no_codigo():
    assert svc.AJUSTES_PADRAO["terceiro_toque"] == 0


def _resolvida(funil="atacado", codigo="novo", ajustes=None):
    return svc.aplicar_chaves(svc.resolver_para_agendar(funil, codigo, {}), ajustes or {})


def _montar(cadencia):
    linha = {"lead_id": "lead-1", "deal_id": "deal-1", "stage_id": "st-1"}
    return svc._montar_jobs_da_matricula(
        cadencia, linha, canal={"id": "canal-joao"}, conversation_id="conv-1",
        now=AGORA, jobs_do_card=[])


def test_matricula_com_a_chave_desligada_tem_dois_toques_e_o_move():
    jobs = _montar(_resolvida())
    toques = [j for j in jobs if j["metadata"].get("acao") != "mover_etapa"]
    mover = [j for j in jobs if j["metadata"].get("acao") == "mover_etapa"]
    assert [j["metadata"]["template_name"] for j in toques] == [
        "joao_novo_atacado_1", "joao_novo_atacado_2"]
    assert toques[-1]["metadata"]["ultimo_toque"] is True
    assert len(mover) == 1
    # o card vai a "Em atenção" 1 dia depois do ÚLTIMO toque LIGADO (dia 2 + 1), não do 3º
    assert datetime.fromisoformat(mover[0]["fire_at"]) < AGORA + timedelta(days=4)


def test_matricula_com_a_chave_ligada_tem_os_tres():
    jobs = _montar(_resolvida(ajustes={"terceiro_toque": 1}))
    toques = [j for j in jobs if j["metadata"].get("acao") != "mover_etapa"]
    assert [j["metadata"]["template_name"] for j in toques][-1] == "joao_despedida"
    assert len(toques) == 3


def test_jobs_da_regua_nova_levam_a_marca_da_versao():
    """É por ela que "Em atenção → Perdido" separa quem a régua NOVA moveu da base parada."""
    assert all(j["metadata"].get("regua") == cj.VERSAO_REGUA for j in _montar(_resolvida()))


# ── resposta do lead ─────────────────────────────────────────────────────────────

def _jobs_abertos():
    base = {"lead_id": "lead-1", "job_type": "joao_novo", "metadata": {"matricula_id": "m1"}}
    return [
        {**base, "id": "j1", "status": "sent", "sequence": 1},
        {**base, "id": "j2", "status": "pending", "sequence": 2, "fire_at": AGORA.isoformat()},
        {**base, "id": "j3", "status": "pending", "sequence": 3, "fire_at": AGORA.isoformat(),
         "metadata": {"matricula_id": "m1", "acao": "mover_etapa"}},
    ]


def _responder(texto, *, apos_toque=False):
    sb = MagicMock()
    with (
        patch("app.follow_up.service.get_supabase", return_value=sb),
        patch("app.follow_up.service._ler_todas_as_paginas", return_value=_jobs_abertos()),
        patch("app.follow_up.service._optout_da_cadencia_joao") as mock_optout,
        patch("app.follow_up.service._adiar_matriculas_joao") as mock_adiar,
        patch("app.campaigns.worker.ultima_saida_foi_toque_automatico", return_value=apos_toque),
    ):
        acao = svc.processar_resposta_joao("lead-1", texto, now=AGORA)
    return acao, sb, mock_optout, mock_adiar


def test_resposta_comum_encerra_a_matricula():
    acao, sb, mock_optout, mock_adiar = _responder("oi João, me manda a tabela")
    assert acao == svc.RESPOSTA_ENCERRAR
    mock_adiar.assert_not_called()
    mock_optout.assert_not_called()
    update = sb.table.return_value.update
    assert update.call_args.args[0] == {
        "status": "cancelled", "cancel_reason": svc.MOTIVO_LEAD_RESPONDEU}
    # cancela os dois pendentes, o de mover incluído: quem respondeu não vai a "Em atenção"
    assert sorted(update.return_value.in_.call_args.args[1]) == ["j2", "j3"]


def test_botao_de_qualquer_toque_dois_tambem_encerra():
    for rotulo in ("Quero a sugestão", "Tenho uma dúvida", "O valor", "Serviu", "Ainda estou vendo"):
        acao, *_ = _responder(rotulo)
        assert acao == svc.RESPOSTA_ENCERRAR, rotulo


def test_ainda_tenho_estoque_continua_adiando():
    acao, _sb, _optout, mock_adiar = _responder("Ainda tenho estoque")
    assert acao == cj.RESPOSTA_ADIAR
    mock_adiar.assert_called_once()


def test_parar_digitado_depois_de_toque_automatico_e_saida():
    acao, _sb, mock_optout, _adiar = _responder("parar, por favor", apos_toque=True)
    assert acao == cj.RESPOSTA_OPTOUT
    mock_optout.assert_called_once()


def test_nao_quero_respondendo_ao_joao_so_encerra():
    acao, _sb, mock_optout, _adiar = _responder("não quero", apos_toque=False)
    assert acao == svc.RESPOSTA_ENCERRAR
    mock_optout.assert_not_called()


# ── trava de base fria ───────────────────────────────────────────────────────────

def test_base_fria_pula_quem_esta_parado_ha_mais_que_o_limite():
    velho = AGORA - timedelta(days=15)
    assert svc.motivo_base_fria(velho, None, now=AGORA, dias=14) == svc.MOTIVO_BASE_FRIA


def test_conversa_recente_entra():
    assert svc.motivo_base_fria(AGORA - timedelta(days=3), None, now=AGORA, dias=14) is None


def test_sem_mensagem_no_numero_do_joao_vale_a_data_do_card():
    """Lead de "Novo" que só falou com a Valéria não tem mensagem no canal do João."""
    assert svc.motivo_base_fria(None, AGORA - timedelta(days=2), now=AGORA, dias=14) is None
    assert svc.motivo_base_fria(
        None, AGORA - timedelta(days=40), now=AGORA, dias=14) == svc.MOTIVO_BASE_FRIA


def test_vale_a_data_mais_recente_das_duas():
    assert svc.motivo_base_fria(
        AGORA - timedelta(days=60), AGORA - timedelta(days=1), now=AGORA, dias=14) is None


def test_sem_data_nenhuma_falha_fechado():
    assert svc.motivo_base_fria(None, None, now=AGORA, dias=14) == svc.MOTIVO_BASE_FRIA


def test_aceita_texto_iso_do_banco():
    assert svc.motivo_base_fria(
        (AGORA - timedelta(days=1)).isoformat(), None, now=AGORA, dias=14) is None


def test_base_fria_tem_padrao_de_14_dias():
    assert svc.AJUSTES_PADRAO["base_fria_dias"] == 14


def test_base_fria_so_vale_para_prospeccao():
    assert svc.CADENCIAS_COM_BASE_FRIA == frozenset({"novo", "em_conversa", "proposta"})


# ── quem respondeu não é rematriculado no tick seguinte ──────────────────────────
#
# A matrícula encerrada por resposta conta como "interrompida" e não segura o cooldown de
# 90 dias (é o certo: se o lead sumir de novo, a régua volta). Mas a Proposta dispara só por
# tempo de etapa, sem exigir silêncio: sem esta trava, o card voltaria ao toque 1 um minuto
# depois de o lead responder — o oposto de "o vendedor assume".

def _encerrada_por_resposta(job_type="joao_proposta"):
    return [{"id": "j1", "job_type": job_type, "status": "cancelled",
             "cancel_reason": svc.MOTIVO_LEAD_RESPONDEU,
             "metadata": {"matricula_id": "m1", "matricula_em": (AGORA - timedelta(days=1)).isoformat()}}]


def test_resposta_recente_segura_a_rematricula():
    cadencia = svc.resolver_para_agendar("atacado", "proposta", {})
    assert svc.motivo_resposta_recente(
        cadencia, _encerrada_por_resposta(), AGORA - timedelta(hours=3), now=AGORA,
    ) == svc.MOTIVO_CONVERSA_RECENTE


def test_depois_do_silencio_a_regua_volta():
    cadencia = svc.resolver_para_agendar("atacado", "proposta", {})
    assert svc.motivo_resposta_recente(
        cadencia, _encerrada_por_resposta(),
        AGORA - timedelta(days=svc.DIAS_DE_SILENCIO_APOS_RESPOSTA, hours=1), now=AGORA) is None


def test_sem_data_da_ultima_mensagem_falha_fechado():
    cadencia = svc.resolver_para_agendar("atacado", "proposta", {})
    assert svc.motivo_resposta_recente(
        cadencia, _encerrada_por_resposta(), None, now=AGORA) == svc.MOTIVO_CONVERSA_RECENTE


def test_quem_nunca_respondeu_nao_e_afetado():
    cadencia = svc.resolver_para_agendar("atacado", "proposta", {})
    assert svc.motivo_resposta_recente(cadencia, [], None, now=AGORA) is None
    cancelado_por_outro_motivo = [{**_encerrada_por_resposta()[0], "cancel_reason": "pausa"}]
    assert svc.motivo_resposta_recente(cadencia, cancelado_por_outro_motivo, None, now=AGORA) is None


def test_regua_por_venda_nao_recomeca_para_a_mesma_venda():
    """Pós-kit e reposição: o lead respondeu, o João assumiu. A régua só volta com venda nova."""
    cadencia = svc.resolver_para_agendar("degustacao", "kit", {})
    jobs = _encerrada_por_resposta("joao_kit")
    muito_tempo = AGORA - timedelta(days=30)
    assert svc.motivo_resposta_recente(
        cadencia, jobs, muito_tempo, now=AGORA,
        venda_em=AGORA - timedelta(days=20)) == svc.MOTIVO_JA_RESPONDEU_A_ESTA_REGUA
    # venda DEPOIS daquela matrícula: é outro ciclo
    assert svc.motivo_resposta_recente(
        cadencia, jobs, muito_tempo, now=AGORA, venda_em=AGORA - timedelta(hours=2)) is None
