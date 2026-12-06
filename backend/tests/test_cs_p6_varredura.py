"""P6 — a varredura do João consulta `sales` (paginando) antes de matricular.

Régua de 05/12/2026: o cenário ganhou o que a varredura passou a exigir para um card de
prospecção entrar — conversa recente (trava de base fria), orçamento registrado antes
da última mensagem (Proposta) e a foto dos templates com imagem — para que "não
matriculou" continue querendo dizer "por causa da venda". E o kit roda no funil
`degustacao`, 14 dias depois da venda (N43, K1).
"""
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from app.follow_up import service as S
from tests.test_agendador_joao_2026_09_18 import (
    JOAO_CHANNEL, _ligada, _linha_rpc as _linha_rpc_do_agendador,
    _midias_dos_templates_com_foto)
from tests.test_followup_joao_duplicacao_2026_10_05 import (
    _BancoComTeto, _leads_matriculados)

# Terça 06/10/2026 12:00 BRT — dentro da janela comercial.
NOW = datetime(2026, 10, 6, 15, 0, tzinfo=timezone.utc)
# Os templates do kit vêm do código desde 05/12/2026: ligar não exige mais preencher.
KIT_LIGADO = {"degustacao": {"kit": {"ativa": True}}}


def _iso(dias):
    return (NOW - timedelta(days=dias)).isoformat()


def _venda(lead, dias, *, id=None, status="registrada", deal=None):
    return {"id": id or f"s-{lead}-{dias}", "lead_id": lead, "deal_id": deal,
            "sold_at": _iso(dias), "created_at": _iso(dias), "status": status}


def _linha_rpc(*, ultima_mensagem_dias=3, **kw):
    """A linha da RPC com a última mensagem recente (trava de base fria, 14 dias)."""
    linha = _linha_rpc_do_agendador(**kw)
    linha["last_message_at"] = _iso(ultima_mensagem_dias)
    return linha


def _orcamentos(_sb, lead_ids):
    """Todo lead da Proposta tem orçamento, criado ANTES da última mensagem."""
    return {lead: {"numero": "4321", "criado_em": _iso(5)} for lead in lead_ids}


def _rodar(banco, overrides):
    with (
        patch("app.follow_up.service.get_supabase", return_value=banco),
        patch("app.follow_up.service.carregar_overrides_joao", return_value=overrides),
        patch("app.follow_up.service.carregar_ajustes_joao",
              return_value={**S.AJUSTES_PADRAO, "teto_diario_disparos": 100}),
        patch("app.follow_up.service.carregar_midias_joao",
              return_value=_midias_dos_templates_com_foto()),
        patch("app.follow_up.service._orcamentos_dos_leads", side_effect=_orcamentos),
        patch("app.follow_up.service._tick_em_atencao"),
        patch("app.follow_up.service._tick_cobrancas"),
        patch("app.follow_up.service.get_channel_by_provider_config",
              return_value=JOAO_CHANNEL),
        patch("app.follow_up.service.get_or_create_conversation",
              side_effect=lambda lead_id, ch: {"id": f"conv-{lead_id}"}),
        patch("app.leads.service.is_lead_blacklisted", return_value=False),
        patch("app.follow_up.service.emit_event"),
    ):
        return S.agendar_cadencias_joao(now=NOW, teto=500)


def _proposta_so_no_atacado():
    return {"atacado": _ligada("proposta")["atacado"]}


def test_caso_real_proposta_nao_matricula_quem_comprou_em_outro_deal():
    banco = _BancoComTeto({
        "sales": [_venda("lead-comprou", 3, deal="deal-de-outro-card")],
        "deals": [{"id": "deal-comprou", "created_at": _iso(10)},
                  {"id": "deal-livre", "created_at": _iso(10)}],
    }, rpc_rows=[_linha_rpc(lead="lead-comprou", deal="deal-comprou"),
                 _linha_rpc(lead="lead-livre", deal="deal-livre")])
    _rodar(banco, _proposta_so_no_atacado())
    assert _leads_matriculados(banco) == {"lead-livre"}


def test_venda_depois_da_criacao_do_card_tambem_pula():
    banco = _BancoComTeto({
        "sales": [_venda("lead-a", 60)],
        "deals": [{"id": "deal-a", "created_at": _iso(90)}],
    }, rpc_rows=[_linha_rpc(lead="lead-a", deal="deal-a")])
    _rodar(banco, _proposta_so_no_atacado())
    assert banco.inserts == []


def test_leitura_de_vendas_pagina_acima_de_1000_linhas():
    # 1.200 vendas CANCELADAS antigas na frente; a venda que conta é a 1.201ª.
    antigas = [_venda("lead-a", 400, id=f"c{i:05d}", status="cancelada") for i in range(1200)]
    recente = _venda("lead-a", 2, id="z-recente")
    banco = _BancoComTeto({
        "sales": antigas + [recente],
        "deals": [{"id": "deal-a", "created_at": _iso(10)}],
    }, rpc_rows=[_linha_rpc(lead="lead-a", deal="deal-a")])
    _rodar(banco, _proposta_so_no_atacado())
    assert banco.inserts == []


def test_vendas_pedidas_em_lotes_de_ate_200_leads():
    linhas = [_linha_rpc(lead=f"lead-{i}", deal=f"deal-{i}") for i in range(450)]
    banco = _BancoComTeto({"sales": [], "deals": []}, rpc_rows=linhas)
    _rodar(banco, _proposta_so_no_atacado())
    lotes = [len(val) for nome, filtros, _f in banco.selects if nome == "sales"
             for op, col, val in filtros if op == "in" and col == "lead_id"]
    assert lotes and max(lotes) <= 200


def test_falha_ao_ler_vendas_nao_matricula_ninguem():
    class _SemVendas(_BancoComTeto):
        def table(self, nome):
            if nome == "sales":
                raise RuntimeError("statement timeout")
            return super().table(nome)

    banco = _SemVendas({"deals": []}, rpc_rows=[_linha_rpc(lead="lead-a", deal="deal-a")])
    _rodar(banco, _proposta_so_no_atacado())
    assert banco.inserts == []


def test_kit_matricula_so_quem_tem_kit_como_ultima_compra_ha_14_dias():
    """N43/K1 (05/12/2026): 14 dias da venda (eram 20), no funil `degustacao`, três
    toques com os templates do código e, no fim, o job de mover a "Em atenção" (E21)."""
    banco = _BancoComTeto({
        "sales": [_venda("lead-kit", 14, id="s-kit"), _venda("lead-normal", 25, id="s-cafe"),
                  _venda("lead-recente", 13, id="s-kit-novo")],
        "sale_items": [
            {"id": "i1", "sale_id": "s-kit", "bling_product_id": 16637692216,
             "descricao": "Kit Degustação"},
            {"id": "i2", "sale_id": "s-cafe", "bling_product_id": 1,
             "descricao": "Café Clássico Moído 250g"},
            {"id": "i3", "sale_id": "s-kit-novo", "bling_product_id": 16697411791,
             "descricao": "KIT DEGUSTAÇÃO"},
        ],
    # Ninguém escreveu desde a venda (última mensagem há 30 dias): o 1º toque sai.
    }, rpc_rows=[_linha_rpc(lead="lead-kit", deal="deal-kit", ultima_mensagem_dias=30),
                 _linha_rpc(lead="lead-normal", deal="deal-normal", ultima_mensagem_dias=30),
                 _linha_rpc(lead="lead-recente", deal="deal-recente", ultima_mensagem_dias=30)])
    _rodar(banco, KIT_LIGADO)

    assert _leads_matriculados(banco) == {"lead-kit"}
    jobs = [row for _t, rows in banco.inserts for row in rows]
    assert [j["job_type"] for j in jobs] == ["joao_kit"] * 4
    toques = [j for j in jobs if j["metadata"].get("acao") != "mover_etapa"]
    mover = [j for j in jobs if j["metadata"].get("acao") == "mover_etapa"]
    assert [j["metadata"]["template_name"] for j in toques] == \
        ["joao_kit_chegou", "joao_kit_serviu", "joao_kit_primeiro_pedido"]
    assert [j["metadata"]["etapa_final_key"] for j in mover] == ["em_atencao"]
    assert {j["metadata"]["funil"] for j in jobs} == {"degustacao"}


def test_kit_desligado_nao_varre_nem_le_vendas():
    banco = _BancoComTeto({"sales": [_venda("lead-kit", 30)]},
                          rpc_rows=[_linha_rpc(lead="lead-kit", deal="deal-kit")])
    assert _rodar(banco, {}) == 0
    assert banco.inserts == []
    assert not any(nome == "sales" for nome, _f, _r in banco.selects)
