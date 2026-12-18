"""S17 (16/12/2026, H118): gancho da resposta à pesquisa de perda e ao NPS.

Roda no inbound, depois do opt-out e antes dos fluxos de botões e da IA. A pesquisa aberta
(`pesquisa_respostas`, status enviada) é o estado. Consumir = fim do turno (a IA não responde).
  perda: decide pela árvore, grava e manda a próxima pergunta (lista de 8 motivos ou botões);
         texto que não casa segue para o João (nada consumido).
  NPS:   a nota é lida antes da IA da Valéria; mensagem sem nota fecha a pesquisa com o texto
         como comentário e segue o fluxo normal; o comentário depois da nota é consumido.
"""
from __future__ import annotations

import pathlib
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.button_flow import pesquisa_perda as pp
from app.follow_up import recesso, service
from app.pesquisas import resposta

LEAD = {"id": "L1", "phone": "5534999990000", "name": "Ana Souza"}
CONV = {"id": "C1"}
CANAL = {"id": "CH-J"}


def _perda(no=pp.NO_INICIO):
    return {"id": "P1", "lead_id": "L1", "tipo": "perda", "no_atual": no, "status": "enviada",
            "template": "joao_pesquisa_perda", "segmento": None, "escolha": None, "respondida_em": None}


def _nps(no="aguardando_nota", segmento="atacado"):
    return {"id": "N1", "lead_id": "L1", "tipo": "nps", "no_atual": no, "status": "enviada",
            "template": f"valeria_nps_{segmento}", "segmento": segmento}


@pytest.fixture
def ambiente(monkeypatch):
    monkeypatch.setenv("PESQUISA_PERDA_ENVIO", "on")
    monkeypatch.delenv("NPS_POS_VENDA_ENVIO", raising=False)
    g = MagicMock()
    g.gravar_perda.return_value = True
    g.gravar_nota.return_value = True
    g.gravar_comentario.return_value = True
    estado = {"aberta": None, "mesmo_canal": True}
    g.pesquisa_aberta.side_effect = lambda lead_id, agora=None: estado["aberta"]
    monkeypatch.setattr(resposta, "gravacao", g)
    monkeypatch.setattr(resposta, "_mesmo_canal", lambda p, canal: estado["mesmo_canal"])
    monkeypatch.setattr(resposta, "_no_horario", lambda: True)
    monkeypatch.setattr(resposta, "_quando", lambda: "amanhã a partir das 10h")
    monkeypatch.setattr(resposta, "_volta_se_recesso", lambda agora: None)
    persistidas: list[str] = []

    def _persistir(lead, canal, texto, envio):
        persistidas.append(texto)
    monkeypatch.setattr(resposta, "_persistir", _persistir)
    provider = MagicMock()
    for nome in ("send_text", "send_interactive_buttons", "send_interactive_list"):
        setattr(provider, nome, AsyncMock(return_value={"messages": [{"id": "w"}]}))
    return {"g": g, "estado": estado, "provider": provider, "persistidas": persistidas}


async def _tratar(amb, texto):
    return await resposta.tratar_resposta(LEAD, CONV, CANAL, texto, provider=amb["provider"])


async def test_com_as_duas_pesquisas_desligadas_nem_le_o_banco(ambiente, monkeypatch):
    monkeypatch.delenv("PESQUISA_PERDA_ENVIO", raising=False)
    ambiente["estado"]["aberta"] = _perda()
    assert await _tratar(ambiente, "Não vou comprar") is False
    ambiente["g"].pesquisa_aberta.assert_not_called()


async def test_sem_pesquisa_aberta_nao_consome(ambiente):
    assert await _tratar(ambiente, "oi") is False
    ambiente["provider"].send_text.assert_not_awaited()


async def test_resposta_em_outro_numero_nao_consome(ambiente):
    ambiente["estado"].update(aberta=_perda(), mesmo_canal=False)
    assert await _tratar(ambiente, "Não vou comprar") is False
    ambiente["g"].gravar_perda.assert_not_called()


async def test_nao_vou_comprar_abre_a_lista_de_motivos(ambiente):
    ambiente["estado"]["aberta"] = _perda()
    assert await _tratar(ambiente, "Não vou comprar") is True
    ambiente["g"].gravar_perda.assert_called_once()
    lista = ambiente["provider"].send_interactive_list
    lista.assert_awaited_once()
    args, kwargs = lista.call_args
    corpo = kwargs.get("body", args[1] if len(args) > 1 else None)
    botao = kwargs.get("button", args[2] if len(args) > 2 else None)
    linhas = kwargs.get("rows", args[3] if len(args) > 3 else None)
    assert corpo == pp.PERGUNTA_MOTIVO and botao == "Ver opções"
    assert [t for _, t, _ in linhas] == [o.titulo for o in pp.BOTOES_MOTIVO]
    assert all(rid.startswith("pesquisa_perda_v1|") for rid, _, _ in linhas)
    assert ambiente["persistidas"] == [pp.PERGUNTA_MOTIVO]


async def test_ainda_quero_comprar_responde_e_consome(ambiente):
    ambiente["estado"]["aberta"] = _perda()
    assert await _tratar(ambiente, "Ainda quero comprar") is True
    texto = ambiente["provider"].send_text.call_args.args[1]
    assert texto.startswith("Que bom, Ana!") and "te chamo em seguida" in texto


# ── recesso do João (H120–H122; fechamento 4, 18/12) ──────────────────────
# A última perda sai até 23/12 e vale 7 dias: o clique pode cair no recesso (24/12 a 03/01).
# Aí "te chamo em seguida" é mentira, e "amanhã" também. A data vem de app.follow_up.recesso.
_VOLTA_REAL = resposta._volta_se_recesso


@pytest.fixture
def janela_real(monkeypatch):
    """O recesso de verdade, com a janela padrão do João (sem ler o banco)."""
    def clamp(alvo):
        return service.clamp_na_janela(alvo, service.JANELA_PADRAO)
    monkeypatch.setattr(service, "_clamp_janela_joao", clamp)
    monkeypatch.setattr(recesso, "_clamp_janela_joao", clamp)
    monkeypatch.setattr(resposta, "_volta_se_recesso", _VOLTA_REAL)


async def _quero_comprar_em(amb, agora):
    amb["estado"]["aberta"] = _perda()
    assert await resposta.tratar_resposta(LEAD, CONV, CANAL, "Ainda quero comprar",
                                          provider=amb["provider"], agora=agora) is True
    return amb["provider"].send_text.call_args.args[1]


async def test_ainda_quero_comprar_no_recesso_diz_4_de_janeiro(ambiente, janela_real):
    texto = await _quero_comprar_em(ambiente, datetime(2026, 12, 26, 15, 0, tzinfo=timezone.utc))
    assert texto == "Que bom, Ana! Te chamo no dia 4 de janeiro."


async def test_ainda_quero_comprar_em_23_12_depois_do_horario_ja_diz_4_de_janeiro(ambiente, janela_real):
    # 16h30 de 23/12: a próxima janela do João seria 24/12, dentro do recesso
    texto = await _quero_comprar_em(ambiente, datetime(2026, 12, 23, 19, 30, tzinfo=timezone.utc))
    assert texto == "Que bom, Ana! Te chamo no dia 4 de janeiro."


async def test_ainda_quero_comprar_em_23_12_no_horario_segue_normal(ambiente, janela_real):
    texto = await _quero_comprar_em(ambiente, datetime(2026, 12, 23, 13, 0, tzinfo=timezone.utc))
    assert "te chamo em seguida" in texto


async def test_ainda_quero_comprar_na_volta_segue_normal(ambiente, janela_real):
    texto = await _quero_comprar_em(ambiente, datetime(2027, 1, 4, 13, 0, tzinfo=timezone.utc))
    assert "te chamo em seguida" in texto


def test_data_da_volta_por_extenso():
    assert resposta._dia_por_extenso(datetime(2027, 1, 4, 9, 0, tzinfo=timezone.utc)) == "no dia 4 de janeiro"


async def test_motivo_de_preco_manda_tres_botoes(ambiente):
    ambiente["estado"]["aberta"] = _perda(pp.NO_MOTIVO)
    assert await _tratar(ambiente, "Preço não fechou") is True
    botoes = ambiente["provider"].send_interactive_buttons
    botoes.assert_awaited_once()
    args, kwargs = botoes.call_args
    pares = kwargs.get("buttons", args[2] if len(args) > 2 else None)
    assert [t for _, t in pares] == ["Outro fornecedor", "Preço no ML/site", "Não dava a margem"]


async def test_ultima_resposta_fecha_com_agradecimento(ambiente):
    ambiente["estado"]["aberta"] = _perda(pp.NO_AVISAR)
    assert await _tratar(ambiente, "Pode chamar") is True
    texto = ambiente["provider"].send_text.call_args.args[1]
    assert texto.startswith("Muito obrigado pela sinceridade, Ana.")


async def test_texto_livre_na_perda_segue_para_o_joao(ambiente):
    ambiente["estado"]["aberta"] = _perda()
    assert await _tratar(ambiente, "qual o preço do kg do clássico?") is False
    ambiente["g"].gravar_perda.assert_not_called()
    ambiente["provider"].send_text.assert_not_awaited()


async def test_parar_mensagens_fecha_sem_responder(ambiente):
    # o opt-out já rodou antes no processor; aqui só a pesquisa fecha como "saiu"
    ambiente["estado"]["aberta"] = _perda()
    assert await _tratar(ambiente, "Parar mensagens") is False
    ambiente["g"].gravar_perda.assert_called_once()
    ambiente["provider"].send_text.assert_not_awaited()


async def test_nota_do_nps_e_lida_antes_da_ia(ambiente):
    ambiente["estado"]["aberta"] = _nps(segmento="private_label")
    assert await _tratar(ambiente, "nota 4") is True
    ambiente["g"].gravar_nota.assert_called_once()
    assert ambiente["g"].gravar_nota.call_args.args[1] == 4
    texto = ambiente["provider"].send_text.call_args.args[1]
    assert "o café, a embalagem, o prazo ou o atendimento?" in texto


async def test_mensagem_sem_nota_fecha_e_segue_o_fluxo_normal(ambiente):
    ambiente["estado"]["aberta"] = _nps()
    assert await _tratar(ambiente, "o café chegou bem, obrigado") is False
    ambiente["g"].gravar_comentario.assert_called_once()
    ambiente["g"].gravar_nota.assert_not_called()
    ambiente["provider"].send_text.assert_not_awaited()


async def test_comentario_depois_da_nota_e_consumido_sem_resposta(ambiente):
    ambiente["estado"]["aberta"] = _nps(no="aguardando_comentario")
    assert await _tratar(ambiente, "demorou para chegar") is True
    ambiente["g"].gravar_comentario.assert_called_once()
    ambiente["provider"].send_text.assert_not_awaited()


async def test_falha_ao_enviar_nao_derruba_o_inbound(ambiente):
    ambiente["estado"]["aberta"] = _nps()
    ambiente["provider"].send_text.side_effect = RuntimeError("meta fora")
    assert await _tratar(ambiente, "10") is True  # a nota foi gravada; a IA não responde por cima


def test_processor_chama_o_gancho_depois_do_opt_out_e_antes_da_ia():
    fonte = (pathlib.Path(__file__).resolve().parents[1] / "app/buffer/processor.py").read_text(encoding="utf-8")
    optout = fonte.index("handle_optout_reply(lead, resolved_text")
    gancho = fonte.index("tratar_resposta(")
    reacao = fonte.index("if _is_reaction_only_turn(resolved_text, _message_type):")
    assert optout < gancho < reacao
