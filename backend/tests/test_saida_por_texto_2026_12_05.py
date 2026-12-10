"""Saída por texto digitado e destino de quem sai (S3b, decisões D5 e E18 de 05/12/2026).

D5: o 1º toque da cadência nova não tem botão, então o sistema precisa reconhecer "parar" e
"não quero" DIGITADOS. E18 (palavras do Rafael, pela coordenadora): quem pede para sair não
recebe mais nada automático; quem nunca comprou vai a Perdido no próprio funil; cliente fica
onde está, marcado "sem mensagens automáticas"; o funil Blacklist fica só para bloqueio manual.

Três contratos:

1. RECONHECIMENTO. Lista fechada de frases, comparada com a mensagem INTEIRA (por linha), com
   cortesia tolerada nas pontas. Nunca por trecho: frase comercial com "não quero" no meio
   não tira ninguém.
2. CONTEXTO. O texto digitado só vale quando a última mensagem que o lead RECEBEU foi um toque
   automático. Os rótulos dos botões continuam valendo sempre.
3. DESTINO. `opt_out=True` (é o que cala todo envio automático) e nada de Blacklist.
"""
from unittest.mock import MagicMock, patch

import pytest

from app.campaigns import worker
from app.campaigns.worker import handle_optout_reply, is_optout_reply


# ── 1. Reconhecimento ────────────────────────────────────────────────────────────

SAIDAS_DIGITADAS = [
    "parar", "Parar", "PARAR!", "pare", "Pare.", "pode parar", "para de mandar mensagem",
    "sair", "quero sair", "não quero", "Nao quero", "não quero mais", "não quero receber",
    "não quero mais receber mensagens", "não tenho interesse", "sem interesse",
    "não me mande mais mensagens", "nao me mande mais mensagem", "não mande mais",
    "me tira da lista", "me tire da lista",
    # cortesia nas pontas
    "parar, por favor", "Por favor, parar", "não quero, obrigado", "Não quero mais, obrigada!",
    "sem interesse, obrigado", "bom dia, não tenho interesse", "ok, pode parar",
]

FRASES_COMERCIAIS = [
    "não quero o moído, quero em grãos",
    "não quero mais o Canela, só o Suave",
    "não tenho interesse em cápsulas, só em grãos",
    "pode parar de mandar o Clássico e mandar só o Suave?",
    "quero parar de comprar do meu fornecedor atual",
    "sem interesse no private label, mas quero o atacado",
    "não quero perder essa condição",
    "vou sair agora, te respondo amanhã",
    "pare de se preocupar, vou fechar o pedido",
    "cancelar o pedido antigo e fazer um novo",
    "quero", "sim", "quero a tabela", "obrigado", "bom dia", "", None,
    "cancelar", "remover",  # ambíguos demais: podem ser sobre um pedido
    "nao", "não",  # sozinho é resposta a uma pergunta, não pedido de saída
]


@pytest.mark.parametrize("texto", SAIDAS_DIGITADAS)
def test_reconhece_saida_digitada(texto):
    assert worker.is_optout_typed(texto) is True


@pytest.mark.parametrize("texto", FRASES_COMERCIAIS)
def test_frase_comercial_nao_e_saida(texto):
    assert worker.is_optout_typed(texto) is False


def test_vale_por_linha_como_o_botao():
    """O buffer junta mensagens seguidas com quebra de linha: uma delas ser a saída basta."""
    assert worker.is_optout_typed("bom dia\nnão quero mais") is True
    assert worker.is_optout_typed("não quero o moído\nquero em grãos") is False


def test_botao_continua_valendo_sem_contexto():
    assert is_optout_reply("Parar mensagens") is True
    assert is_optout_reply("Não tenho interesse") is True


def test_texto_digitado_nao_e_botao():
    """`is_optout_reply` sem contexto segue sendo só o botão: "parar" sozinho não casa."""
    assert is_optout_reply("parar") is False
    assert is_optout_reply("não quero") is False


def test_texto_digitado_vale_quando_o_chamador_garante_o_contexto():
    assert is_optout_reply("parar", apos_toque_automatico=True) is True
    assert is_optout_reply("não quero o moído", apos_toque_automatico=True) is False


# ── 2. Contexto: a última mensagem recebida foi um toque automático? ────────────────

def _sb_com_ultima_saida(linhas):
    sb = MagicMock()
    consulta = sb.table.return_value.select.return_value.eq.return_value
    consulta.in_.return_value.order.return_value.limit.return_value.execute.return_value.data = linhas
    return sb


@pytest.mark.parametrize("sent_by", ["followup", "broadcast", "campaign", "automation"])
def test_ultima_saida_automatica(sent_by):
    sb = _sb_com_ultima_saida([{"sent_by": sent_by, "role": "assistant"}])
    with patch("app.campaigns.worker.get_supabase", return_value=sb, create=True):
        assert worker.ultima_saida_foi_toque_automatico("lead-1") is True


@pytest.mark.parametrize("sent_by", ["seller", "agent", "valeria_botoes", "button_flow", None])
def test_ultima_saida_de_gente_ou_da_valeria_nao_conta(sent_by):
    sb = _sb_com_ultima_saida([{"sent_by": sent_by, "role": "assistant"}])
    with patch("app.campaigns.worker.get_supabase", return_value=sb, create=True):
        assert worker.ultima_saida_foi_toque_automatico("lead-1") is False


def test_sem_mensagem_ou_com_erro_falha_fechado():
    """Não saber o contexto é razão para NÃO tirar o lead por uma palavra solta."""
    with patch("app.campaigns.worker.get_supabase", return_value=_sb_com_ultima_saida([]), create=True):
        assert worker.ultima_saida_foi_toque_automatico("lead-1") is False
    with patch("app.campaigns.worker.get_supabase", side_effect=RuntimeError("boom"), create=True):
        assert worker.ultima_saida_foi_toque_automatico("lead-1") is False
    assert worker.ultima_saida_foi_toque_automatico(None) is False


LEAD = {"id": "lead-1", "phone": "5511999999999", "ai_enabled": False}


def _gravando(**extra):
    return (
        patch("app.leads.service.update_lead"),
        patch("app.campaigns.worker._aplicar_saida"),
        patch("app.leads.service.append_lead_observation"),
        patch("app.leads.service.save_message"),
    )


def test_digitado_depois_de_toque_automatico_grava():
    p_update, p_saida, p_obs, p_msg = _gravando()
    with p_update as mock_update, p_saida as mock_saida, p_obs, p_msg, \
            patch("app.campaigns.worker.ultima_saida_foi_toque_automatico", return_value=True):
        assert handle_optout_reply(LEAD, "não quero mais, obrigado", "conv-1") is True
    mock_update.assert_called_once_with("lead-1", ai_enabled=False, opt_out=True)
    mock_saida.assert_called_once()


def test_digitado_respondendo_ao_joao_nao_grava():
    """"Quer o Canela também?" / "não quero": é conversa, não pedido de saída."""
    with patch("app.leads.service.update_lead") as mock_update, \
            patch("app.campaigns.worker.ultima_saida_foi_toque_automatico", return_value=False):
        assert handle_optout_reply(LEAD, "não quero", "conv-1") is False
    mock_update.assert_not_called()


def test_botao_nao_consulta_o_contexto():
    p_update, p_saida, p_obs, p_msg = _gravando()
    with p_update, p_saida, p_obs, p_msg, \
            patch("app.campaigns.worker.ultima_saida_foi_toque_automatico") as mock_ctx:
        assert handle_optout_reply(LEAD, "Parar mensagens", "conv-1") is True
    mock_ctx.assert_not_called()


# ── 3. Destino (E18) ─────────────────────────────────────────────────────────────

def _aplicar(lead_ja_comprou, texto="parar"):
    with (
        patch("app.campaigns.worker.lead_ja_comprou", return_value=lead_ja_comprou),
        patch("app.leads.service.move_lead_deals_to_perdido") as mock_perdido,
        patch("app.leads.service.move_lead_deals_to_blacklist") as mock_blacklist,
        patch("app.leads.service.apply_optout_side_effects") as mock_antigo,
        patch("app.campaigns.service.cancel_enrollments_for_lead", return_value=1) as mock_enr,
        patch("app.follow_up.service.cancel_followups_by_phone") as mock_fu,
    ):
        destino = worker._aplicar_saida(LEAD, texto)
    return destino, mock_perdido, mock_blacklist, mock_antigo, mock_enr, mock_fu


def test_quem_nunca_comprou_vai_a_perdido_no_proprio_funil():
    destino, mock_perdido, mock_blacklist, mock_antigo, mock_enr, mock_fu = _aplicar(False)
    assert destino == worker.DESTINO_PERDIDO
    mock_perdido.assert_called_once()
    assert mock_perdido.call_args.args[0] == "lead-1"
    assert "parar" in mock_perdido.call_args.args[1].lower()
    assert mock_perdido.call_args.kwargs.get("codigo") == "outro"
    mock_blacklist.assert_not_called()
    mock_antigo.assert_not_called()
    mock_enr.assert_called_once_with("lead-1")
    mock_fu.assert_called_once()
    assert mock_fu.call_args.kwargs.get("preserve_scheduled_return") is False


def test_motivo_distingue_sem_interesse_de_parar():
    _, mock_perdido, *_ = _aplicar(False, texto="Não tenho interesse")
    assert "sem interesse" in mock_perdido.call_args.args[1].lower()
    _, mock_perdido, *_ = _aplicar(False, texto="Parar mensagens")
    assert "parar" in mock_perdido.call_args.args[1].lower()


def test_cliente_fica_onde_esta():
    destino, mock_perdido, mock_blacklist, mock_antigo, mock_enr, mock_fu = _aplicar(True)
    assert destino == worker.DESTINO_CLIENTE
    mock_perdido.assert_not_called()
    mock_blacklist.assert_not_called()
    mock_antigo.assert_not_called()
    # mesmo sem mover card, tudo o que é automático é cancelado
    mock_enr.assert_called_once_with("lead-1")
    mock_fu.assert_called_once()


def test_na_duvida_se_comprou_nao_fecha_o_card():
    """Erro ao ler as vendas: tratar como cliente. Fechar como Perdido o card de quem compra
    é o erro caro; deixar aberto o de quem não compra é só um card a mais no quadro."""
    sb = MagicMock()
    sb.table.side_effect = RuntimeError("boom")
    with patch("app.campaigns.worker.get_supabase", return_value=sb, create=True):
        assert worker.lead_ja_comprou("lead-1") is True


def test_venda_cancelada_nao_faz_cliente():
    sb = MagicMock()
    consulta = sb.table.return_value.select.return_value.eq.return_value
    consulta.execute.return_value.data = [{"id": "s1", "status": "cancelada"}]
    with patch("app.campaigns.worker.get_supabase", return_value=sb, create=True):
        assert worker.lead_ja_comprou("lead-1") is False
    consulta.execute.return_value.data = [{"id": "s1", "status": "cancelada"}, {"id": "s2", "status": None}]
    with patch("app.campaigns.worker.get_supabase", return_value=sb, create=True):
        assert worker.lead_ja_comprou("lead-1") is True


def test_marca_sem_mensagens_automaticas_no_historico_do_cliente():
    with (
        patch("app.leads.service.update_lead"),
        patch("app.campaigns.worker._aplicar_saida", return_value=worker.DESTINO_CLIENTE),
        patch("app.leads.service.append_lead_observation") as mock_obs,
        patch("app.leads.service.save_message"),
    ):
        assert handle_optout_reply(LEAD, "Parar mensagens", "conv-1") is True
    assert "sem mensagens automáticas" in mock_obs.call_args.args[1].lower()


def test_erro_no_destino_nao_levanta_e_o_opt_out_fica_gravado():
    with (
        patch("app.leads.service.update_lead") as mock_update,
        patch("app.campaigns.worker._aplicar_saida", side_effect=RuntimeError("boom")),
        patch("app.leads.service.append_lead_observation"),
        patch("app.leads.service.save_message"),
    ):
        assert handle_optout_reply(LEAD, "Parar mensagens", "conv-1") is True
    mock_update.assert_called_once()
