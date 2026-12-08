"""Régua de reposição pelo ciclo de cada cliente (decisões H56 e H64, 08/12/2026; especificação da S16).

H56: "usa o ciclo medio do cliente, e os proximos toques chamam automaticamente a partir do primeiro
toque, ex media do cliente: 57D > 1 toque 67D > 2 toque >...". H64: 30 dias fixos entre os toques.

- Ciclo: `utils/ciclo_recompra.ciclo_do_cliente` (o MESMO número do alerta ao João). 2 pedidos = o
  intervalo; 1 pedido = 42 (atacado); piso de 14.
- Toques: ciclo + 10, depois + 30 e + 60, contados do último pedido.
- Corte: nenhum toque depois de 3 ciclos ou 180 dias do último pedido (o que vier antes).
- Fora da régua (só no alerta): 3+ pedidos, segmento private label, card aberto em "João - Reposição
  Private Label", pedido com produto "Praça da Moça". Conferido também na hora de enviar.
"""
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import pytest

from app.follow_up import service as svc

AGORA = datetime(2026, 12, 8, 14, 0, tzinfo=timezone.utc)


def _venda(dias_atras, *, kit=False, status=None, praca=False):
    return {"id": f"s{dias_atras}", "sold_at": (AGORA - timedelta(days=dias_atras)).isoformat(),
            "status": status, "kit": kit, "praca": praca}


# ── a régua de cada cliente ──────────────────────────────────────────────────────

def test_exemplo_do_rafael_ciclo_57():
    motivo, regua = svc.regua_de_reposicao([_venda(124), _venda(67)], now=AGORA)
    assert motivo is None
    assert regua.ciclo == 57 and regua.proprio is True
    assert regua.dias == (67, 97, 127)


def test_um_pedido_usa_o_ciclo_do_atacado():
    motivo, regua = svc.regua_de_reposicao([_venda(52)], now=AGORA)
    assert motivo is None
    assert (regua.ciclo, regua.proprio, regua.dias) == (42, False, (52, 82, 112))


def test_antes_do_primeiro_toque_ainda_nao():
    motivo, regua = svc.regua_de_reposicao([_venda(124), _venda(66)], now=AGORA)
    assert motivo == "pedido_recente" and regua is None


def test_piso_de_14_dias_e_o_corte_de_3_ciclos_tiram_toques():
    """Ciclo 14: toques 24, 54, 84; corte em 42 → só o primeiro sai."""
    motivo, regua = svc.regua_de_reposicao([_venda(34), _venda(24)], now=AGORA)
    assert motivo is None
    assert regua.ciclo == 14 and regua.dias == (24,)


def test_corte_de_180_dias():
    """Ciclo 130: toques 140, 170, 200; 3 ciclos = 390, mas 180 vem antes → saem dois."""
    motivo, regua = svc.regua_de_reposicao([_venda(270), _venda(140)], now=AGORA)
    assert motivo is None
    assert regua.ciclo == 130 and regua.dias == (140, 170)


def test_matricula_atrasada_desliza_e_respeita_o_corte():
    """1 pedido há 100 dias (ciclo 42, 1º toque devia ter saído no dia 52): a régua começa agora,
    nos dias 100, 130, 160 — e o corte em 126 deixa só o primeiro."""
    motivo, regua = svc.regua_de_reposicao([_venda(100)], now=AGORA)
    assert motivo is None
    assert regua.dias == (100,)


def test_passou_do_corte_e_parado():
    motivo, regua = svc.regua_de_reposicao([_venda(127)], now=AGORA)
    assert motivo == svc.MOTIVO_INATIVO and regua is None


def test_tres_pedidos_vao_para_o_alerta():
    motivo, _ = svc.regua_de_reposicao([_venda(200), _venda(130), _venda(67)], now=AGORA)
    assert motivo == svc.MOTIVO_ALERTA_DE_CICLO


def test_kit_e_venda_cancelada_nao_contam_no_ciclo():
    motivo, regua = svc.regua_de_reposicao(
        [_venda(124), _venda(100, kit=True), _venda(90, status="cancelada"), _venda(67)], now=AGORA)
    assert motivo is None and regua.ciclo == 57


def test_pedido_de_praca_da_moca_fica_fora():
    motivo, _ = svc.regua_de_reposicao([_venda(70, praca=True)], now=AGORA)
    assert motivo == svc.MOTIVO_PRACA_DA_MOCA


# ── grupo do cliente ─────────────────────────────────────────────────────────────

def test_grupo_private_label_ou_card_no_funil_de_private_label_fica_fora():
    assert svc.motivo_grupo_reposicao(segmento="private_label", card_private_label=False) == \
        svc.MOTIVO_PRIVATE_LABEL
    assert svc.motivo_grupo_reposicao(segmento="atacado", card_private_label=True) == \
        svc.MOTIVO_PRIVATE_LABEL
    assert svc.motivo_grupo_reposicao(segmento="atacado", card_private_label=False) is None
    assert svc.motivo_grupo_reposicao(segmento=None, card_private_label=False) is None


def test_item_praca_da_moca_e_reconhecido_pela_descricao():
    assert svc.item_e_praca_da_moca({"descricao": "Café PRAÇA DA MOÇA 500g"})
    assert svc.item_e_praca_da_moca({"descricao": "cafe praca da moca"})
    assert not svc.item_e_praca_da_moca({"descricao": "Clássico 500g"})
    assert not svc.item_e_praca_da_moca({"descricao": None})


# ── a matrícula usa os dias do cliente ───────────────────────────────────────────

def test_jobs_da_matricula_saem_nos_dias_do_ciclo():
    cadencia = svc.aplicar_chaves(svc.resolver_para_agendar("reposicao_atacado", "reposicao", {}), {})
    vendas = [_venda(124), _venda(67)]                         # ciclo 57, toques 67, 97, 127
    linha = {"lead_id": "lead-1", "deal_id": "deal-1", "stage_id": "st", "last_message_at": None}
    with patch("app.follow_up.service.carregar_janela_do_joao",
               return_value=svc.Janela(0, 24 * 60, frozenset(range(1, 8)))):
        jobs = svc._montar_jobs_da_matricula(
            cadencia, linha, canal={"id": "canal"}, conversation_id="conv-1", now=AGORA,
            jobs_do_card=[], vendas=vendas, midias={"joao_reposicao_75": "https://exemplo.invalid/a.jpg"})
    toques = [j for j in jobs if j["metadata"].get("acao") != "mover_etapa"]
    ultimo_pedido = AGORA - timedelta(days=67)
    dias = [round((datetime.fromisoformat(j["fire_at"]) - ultimo_pedido) / timedelta(days=1))
            for j in toques]
    assert dias == [67, 97, 127]
    assert toques[-1]["metadata"]["ultimo_toque"] is True


def test_matricula_cortada_tem_menos_toques_e_o_move_conta_do_ultimo():
    cadencia = svc.aplicar_chaves(svc.resolver_para_agendar("reposicao_atacado", "reposicao", {}), {})
    linha = {"lead_id": "lead-1", "deal_id": "deal-1", "stage_id": "st", "last_message_at": None}
    with patch("app.follow_up.service.carregar_janela_do_joao",
               return_value=svc.Janela(0, 24 * 60, frozenset(range(1, 8)))):
        jobs = svc._montar_jobs_da_matricula(
            cadencia, linha, canal={"id": "canal"}, conversation_id="conv-1", now=AGORA,
            jobs_do_card=[], vendas=[_venda(34), _venda(24)], midias={})
    toques = [j for j in jobs if j["metadata"].get("acao") != "mover_etapa"]
    assert [j["metadata"]["template_name"] for j in toques] == ["joao_reposicao_45"]
    assert toques[0]["metadata"]["ultimo_toque"] is True
    mover = [j for j in jobs if j["metadata"].get("acao") == "mover_etapa"]
    assert datetime.fromisoformat(mover[0]["fire_at"]) < AGORA + timedelta(days=2)


# ── na hora de enviar ────────────────────────────────────────────────────────────

ETAPA_PL_ABERTA, ETAPA_PL_PERDIDO = "st-pl-novo", "st-pl-perdido"
ETAPAS_PL = [{"id": ETAPA_PL_ABERTA, "key": "novo"},
             {"id": ETAPA_PL_PERDIDO, "key": "fechado_perdido"},
             {"id": "st-pl-ganho", "key": "fechado_ganho"}]


def _card_pl(stage_id=ETAPA_PL_ABERTA, closed_at=None):
    return {"id": "d-pl", "lead_id": "lead-1", "pipeline_id": svc.PIPELINE_REPOSICAO_PRIVATE_LABEL,
            "stage_id": stage_id, "closed_at": closed_at}


def _sb_envio(*, vendas, segmento=None, cards_pl=(), itens=()):
    sb = MagicMock()

    def tabela(nome):
        t = MagicMock()
        dados = {"sales": vendas, "leads": [{"id": "lead-1", "segmento": segmento}],
                 "deals": list(cards_pl), "sale_items": list(itens),
                 "pipeline_stages": ETAPAS_PL}[nome]
        cadeia = t.select.return_value
        for metodo in ("eq", "in_", "is_", "neq", "limit", "order", "range"):
            getattr(cadeia, metodo).return_value = cadeia
        cadeia.execute.return_value.data = dados
        return t
    sb.table.side_effect = tabela
    return sb


def test_no_envio_segmento_private_label_cancela_o_toque():
    sb = _sb_envio(vendas=[{"id": "s1", "sold_at": (AGORA - timedelta(days=60)).isoformat(),
                            "created_at": None, "status": None}], segmento="private_label")
    assert svc.motivo_venda_no_envio(sb, "reposicao", lead_id="lead-1", deal_id="deal-1",
                                     matricula_em=(AGORA - timedelta(days=1)).isoformat(),
                                     now=AGORA) == svc.MOTIVO_PRIVATE_LABEL


def test_no_envio_card_aberto_no_funil_de_private_label_cancela():
    sb = _sb_envio(vendas=[], cards_pl=[_card_pl()])
    assert svc.motivo_venda_no_envio(sb, "reposicao", lead_id="lead-1", deal_id="deal-1",
                                     matricula_em=(AGORA - timedelta(days=1)).isoformat(),
                                     now=AGORA) == svc.MOTIVO_PRIVATE_LABEL


def test_no_envio_praca_da_moca_cancela():
    sb = _sb_envio(vendas=[{"id": "s1", "sold_at": (AGORA - timedelta(days=60)).isoformat(),
                            "created_at": None, "status": None}],
                   itens=[{"sale_id": "s1", "descricao": "Praça da Moça 500g"}])
    assert svc.motivo_venda_no_envio(sb, "reposicao", lead_id="lead-1", deal_id="deal-1",
                                     matricula_em=(AGORA - timedelta(days=1)).isoformat(),
                                     now=AGORA) == svc.MOTIVO_PRACA_DA_MOCA


def test_no_envio_cliente_de_atacado_segue():
    sb = _sb_envio(vendas=[{"id": "s1", "sold_at": (AGORA - timedelta(days=60)).isoformat(),
                            "created_at": (AGORA - timedelta(days=60)).isoformat(), "status": None}],
                   segmento="atacado")
    assert svc.motivo_venda_no_envio(sb, "reposicao", lead_id="lead-1", deal_id="deal-1",
                                     matricula_em=(AGORA - timedelta(days=1)).isoformat(),
                                     now=AGORA) is None


def test_terceiro_pedido_depois_da_matricula_cancela():
    """O 3º pedido é sempre uma venda depois da matrícula: a regra que já existia o cobre."""
    sb = _sb_envio(vendas=[{"id": "s3", "sold_at": AGORA.isoformat(), "created_at": AGORA.isoformat(),
                            "status": None}], segmento="atacado")
    assert svc.motivo_venda_no_envio(sb, "reposicao", lead_id="lead-1", deal_id="deal-1",
                                     matricula_em=(AGORA - timedelta(days=1)).isoformat(),
                                     now=AGORA) == svc.MOTIVO_LEAD_COMPROU


def test_a_varredura_pula_o_grupo_do_alerta():
    """Segmento e card de private label lidos em lote, uma vez por passagem."""
    assert svc.CADENCIA_REPOSICAO in svc.CADENCIAS_COM_GRUPO_DO_ALERTA


# ── card aberto pela ETAPA, nunca por closed_at (achado da S19, 08/12/2026) ──────────
# O Kanban não limpa `closed_at` quando o card volta a uma etapa aberta: 14 cards de
# Reposição estavam assim. O alerta da S16 já decide pela etapa (a00408af); a régua também.

def _envio(cards):
    sb = _sb_envio(vendas=[{"id": "s1", "sold_at": (AGORA - timedelta(days=60)).isoformat(),
                            "created_at": (AGORA - timedelta(days=60)).isoformat(), "status": None}],
                   segmento="atacado", cards_pl=cards)
    return svc.motivo_venda_no_envio(sb, "reposicao", lead_id="lead-1", deal_id="deal-1",
                                     matricula_em=(AGORA - timedelta(days=1)).isoformat(), now=AGORA)


def test_no_envio_card_reaberto_com_closed_at_antigo_ainda_e_private_label():
    assert _envio([_card_pl(closed_at="2026-10-01T12:00:00+00:00")]) == svc.MOTIVO_PRIVATE_LABEL


def test_no_envio_card_na_etapa_perdido_sem_closed_at_nao_e_private_label():
    assert _envio([_card_pl(stage_id=ETAPA_PL_PERDIDO)]) is None


def test_na_varredura_o_card_aberto_tambem_e_decidido_pela_etapa():
    sb = _sb_envio(vendas=[], segmento="atacado", cards_pl=[
        _card_pl(closed_at="2026-10-01T12:00:00+00:00")])
    assert svc._grupo_do_alerta(sb, ["lead-1"]) == {"lead-1": svc.MOTIVO_PRIVATE_LABEL}
    sb = _sb_envio(vendas=[], segmento="atacado", cards_pl=[_card_pl(stage_id=ETAPA_PL_PERDIDO)])
    assert svc._grupo_do_alerta(sb, ["lead-1"]) == {}
