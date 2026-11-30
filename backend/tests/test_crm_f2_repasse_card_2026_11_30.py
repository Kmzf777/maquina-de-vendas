"""F2 da investigação do CRM (30/11/2026): o repasse dos botões chega ao quadro do João.

De 431 leads repassados pelo fluxo de botões em out+nov/2026, 41 tinham card: o repasse
(`effects._aplicar_handoff`) não criava card, não gravava `leads.segmento` e, em
novembro, não gravava responsável. O repasse da IA (`agent/tools.encaminhar_humano`)
sempre fez os três. Relatório:
Canastra-Content-Creator/relatorios/crm-investigacao-2026-11-30/F2-valeria-mecanismo.md.

Também aqui: o resumo do que o lead respondeu na nota (decisão 20) e os três estados
no evento e no carimbo do repasse (decisão 22).
"""
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app.button_flow import effects
from app.button_flow.engine import Efeitos
from app.leads import repasse

JOAO = "11111111-1111-1111-1111-111111111111"


@pytest.fixture(autouse=True)
def _card_ligado(monkeypatch):
    monkeypatch.setenv("VALERIA_REPASSE_CRIA_CARD", "on")


@pytest.fixture
def lead() -> dict:
    return {"id": "lead-1", "phone": "5534999990000", "name": "Ana", "metadata": {},
            "segmento": None, "stage": "pending", "assigned_to": None}


@contextmanager
def _crm(*, mover=None, mover_lp=None, criar=None, responsavel=JOAO, criar_erro=None):
    criar = {"id": "deal-novo"} if criar is None and criar_erro is None else criar
    with patch("app.button_flow.effects.add_tags_to_lead"), \
         patch("app.button_flow.effects.update_lead") as update, \
         patch("app.button_flow.effects.append_lead_observation") as obs, \
         patch("app.button_flow.effects.save_message",
               return_value={"id": "m1", "created_at": "2026-11-30T12:00:00+00:00"}), \
         patch("app.button_flow.effects.get_open_deal", return_value=None), \
         patch("app.button_flow.effects.move_deal_to_stage_key",
               return_value=True) as quer_repor, \
         patch("app.button_flow.effects.vendor_user_id_for_segment",
               return_value=responsavel), \
         patch("app.button_flow.effects.move_deal_to_vendor_pipeline",
               return_value=mover) as mover_vendedor, \
         patch("app.button_flow.effects.move_open_deal_for_handoff",
               return_value=mover_lp) as mover_card_lp, \
         patch("app.button_flow.effects.create_deal", return_value=criar,
               side_effect=criar_erro) as criar_card, \
         patch("app.button_flow.effects.atribuir_vendedor_ao_deal") as atribuir, \
         patch("app.leads.repasse.vendedor_do_repasse",
               return_value=(JOAO, "João Brás")), \
         patch("app.leads.repasse.registrar_repasse") as evento, \
         patch("app.button_flow.effects._agendar_contato_do_vendedor"):
        yield SimpleNamespace(update=update, obs=obs, quer_repor=quer_repor,
                              mover_vendedor=mover_vendedor, mover_card_lp=mover_card_lp,
                              criar_card=criar_card, atribuir=atribuir, evento=evento)


def _colunas(m) -> dict:
    """Tudo que o repasse gravou em `leads`, menos o metadata."""
    gravado: dict = {}
    for chamada in m.update.call_args_list:
        gravado.update({k: v for k, v in chamada.kwargs.items() if k != "metadata"})
    return gravado


def _repassar(lead, **kw):
    return effects.aplicar(Efeitos(handoff=True, vendedor="Joao Bras"), lead=lead,
                           conversation_id="c1", fluxo=effects.FLUXO_VALERIA, **kw)


def test_repasse_do_atacado_grava_segmento_responsavel_e_cria_card(lead):
    with _crm() as m:
        assert _repassar(lead, ramo="atacado") is True

    assert _colunas(m)["segmento"] == "atacado"
    assert _colunas(m)["assigned_to"] == JOAO
    m.mover_vendedor.assert_called_once()
    assert m.mover_vendedor.call_args.args[:2] == ("lead-1", "atacado")
    m.criar_card.assert_called_once()
    assert m.criar_card.call_args.kwargs["category"] == "atacado"
    assert m.criar_card.call_args.kwargs["dedupe_open"] is True
    m.atribuir.assert_called_once_with({"id": "deal-novo"}, JOAO)
    # O card foi ao funil do vendedor: o desfecho antigo ("Quer repor") não roda.
    m.quer_repor.assert_not_called()
    assert m.evento.call_args.kwargs["segmento"] == "atacado"
    assert lead["metadata"]["handoff"]["segmento"] == "atacado"


def test_card_aberto_em_outro_funil_e_movido_e_nao_duplicado(lead):
    with _crm(mover={"id": "deal-lp"}) as m:
        _repassar(lead, ramo="private_label")
    m.criar_card.assert_not_called()
    m.mover_card_lp.assert_not_called()
    m.atribuir.assert_called_once_with({"id": "deal-lp"}, JOAO)
    assert _colunas(m)["segmento"] == "private_label"


def test_ramo_clicado_vence_o_segmento_antigo_do_lead(lead):
    lead["segmento"] = "consumo"
    with _crm() as m:
        _repassar(lead, ramo="atacado")
    assert _colunas(m)["segmento"] == "atacado"


def test_quem_pede_humano_sem_ramo_vai_para_joao_atacado_sem_virar_atacado(lead):
    """Rodada 2, N4: card em "João - Atacado"; `leads.segmento` não vira atacado."""
    with _crm() as m:
        _repassar(lead, ramo="consumo")
    assert m.mover_vendedor.call_args.args[:2] == ("lead-1", "atacado")
    assert "pediu humano" in m.mover_vendedor.call_args.kwargs["title"]
    assert m.criar_card.call_args.kwargs["pipeline_name"] == "João - Atacado"
    assert _colunas(m)["segmento"] == "consumo"
    with _crm() as m:
        _repassar(lead, ramo=None)
    assert m.mover_vendedor.call_args.args[:2] == ("lead-1", "atacado")


def test_exportacao_sem_segmento_nao_cai_no_funil_do_joao(lead):
    assert effects._vai_para_o_joao("João Brás") is True
    assert effects._vai_para_o_joao("Arthur") is False
    with _crm() as m, patch("app.leads.repasse.vendedor_do_repasse",
                            return_value=(None, "Arthur")):
        effects.aplicar(Efeitos(handoff=True, vendedor="Arthur"), lead=lead,
                        conversation_id="c1", fluxo=effects.FLUXO_VALERIA, ramo=None)
    m.mover_vendedor.assert_not_called()


def test_falha_ao_criar_card_nao_derruba_o_repasse_e_cai_no_desfecho_antigo(lead):
    with _crm(criar_erro=RuntimeError("supabase fora")) as m:
        assert _repassar(lead, ramo="atacado") is True
    m.evento.assert_called_once()
    assert lead["metadata"]["handoff"]["vendedor"] == "João Brás"


def test_chave_desligada_volta_ao_comportamento_de_antes(lead, monkeypatch):
    monkeypatch.setenv("VALERIA_REPASSE_CRIA_CARD", "off")
    with _crm() as m:
        _repassar(lead, ramo="atacado")
    m.criar_card.assert_not_called()
    m.mover_vendedor.assert_not_called()
    assert "segmento" not in _colunas(m)


def test_recuperacao_nao_cria_card_no_funil_do_vendedor(lead):
    """A Recuperação roda no número do vendedor e tem o funil próprio (Reativação Bling)."""
    with _crm() as m:
        effects.aplicar(Efeitos(handoff=True), lead=lead, conversation_id="c1",
                        fluxo=effects.FLUXO_RECUPERACAO, ramo="atacado")
    m.criar_card.assert_not_called()
    m.mover_vendedor.assert_not_called()
    assert "segmento" not in _colunas(m)


def test_resumo_entra_na_nota_no_lugar_de_abordar_direto(lead):
    with _crm() as m:
        _repassar(lead, ramo="atacado", resumo="📋 Respondeu nos botões — Negócio: Cafeteria.")
    nota = m.obs.call_args.args[1]
    assert "Negócio: Cafeteria" in nota
    assert "abordar direto" not in nota


def test_sem_resumo_a_nota_e_a_de_sempre(lead):
    with _crm() as m:
        _repassar(lead, ramo="atacado")
    assert "abordar direto" in m.obs.call_args.args[1]


def test_repasse_automatico_diz_o_motivo_verdadeiro_e_mantem_o_prefixo_do_fluxo(lead):
    with _crm() as m:
        _repassar(lead, ramo="atacado",
                  motivo_texto="repasse automático — parado há 3h em N5")
    motivo = m.evento.call_args.kwargs["motivo"]
    assert motivo.startswith("bot de botões da ValerIA: repasse automático")
    assert repasse.classificar_motivo(motivo) == repasse.MOTIVO_AUTOMATICO


# ── Os três estados (decisão 22) ────────────────────────────────────────────
def test_estados_do_runner_vao_para_o_carimbo_do_lead(lead):
    with _crm():
        with repasse.motivo_do_repasse("fim_dos_botoes",
                                       {"qualificado": True, "pediu_humano": False}):
            _repassar(lead, ramo="atacado")
    assert lead["metadata"]["handoff"]["qualificado_regra"] is True
    assert lead["metadata"]["handoff"]["pediu_humano"] is False
    assert "qualificacao" not in lead["metadata"]      # sem critérios, sem carimbo


CRITERIOS = {"tipo_negocio": "Cafeteria", "pedido_500": True, "preco_ok": True,
             "prazo": "Próximos 15 dias", "cnpj_ou_mei": True}


def test_carimbo_de_qualificacao_no_formato_da_f6_e_gravado_uma_vez(lead):
    estados = {"qualificado": True, "pediu_humano": False, "criterios": CRITERIOS}
    with _crm():
        with repasse.motivo_do_repasse("fim_dos_botoes", estados):
            _repassar(lead, ramo="atacado")
    q = lead["metadata"]["qualificacao"]
    assert q["segmento"] == "atacado" and q["criterios"] == CRITERIOS
    assert q["at"] == lead["metadata"]["handoff"]["at"]
    primeiro = q["at"]
    with _crm():
        with repasse.motivo_do_repasse("fim_dos_botoes", estados):
            _repassar(lead, ramo="atacado")
    assert lead["metadata"]["qualificacao"]["at"] == primeiro


def test_pediu_humano_sem_fechar_a_regra_nao_ganha_carimbo(lead):
    with _crm():
        with repasse.motivo_do_repasse("pediu_vendedor",
                                       {"qualificado": False, "pediu_humano": True}):
            _repassar(lead, ramo="atacado")
    assert "qualificacao" not in lead["metadata"]


def _registrar(estados, monkeypatch, *, flag: str | None = None):
    if flag is not None:
        monkeypatch.setenv(repasse.FLAG_QUALIFICADO_PELA_REGRA, flag)
    with patch("app.leads.repasse.get_supabase") as sb, \
         patch("app.leads.qualificado.registrar_qualificado") as qualificado:
        with repasse.motivo_do_repasse("fim_dos_botoes", estados):
            repasse.registrar_repasse(
                lead_id="lead-1", conversation_id="c1", message_id="m1", occurred_at=None,
                source="button_flow", vendedor="João Brás", segmento="atacado",
                motivo="bot de botões da ValerIA: lead pediu atendimento do vendedor")
    inserido = sb.return_value.table.return_value.insert.call_args.args[0]
    return inserido, qualificado


def test_evento_repasse_carrega_qualificado_e_pediu_humano(monkeypatch):
    evento, _ = _registrar({"qualificado": False, "pediu_humano": True}, monkeypatch)
    assert evento["metadata"]["qualificado_regra"] is False
    assert evento["metadata"]["pediu_humano"] is True
    assert evento["metadata"]["motivo_codigo"] == "fim_dos_botoes"


def test_sem_a_chave_todo_repasse_segue_gravando_qualificado(monkeypatch):
    _, qualificado = _registrar({"qualificado": False, "pediu_humano": True}, monkeypatch)
    qualificado.assert_called_once()


def test_com_a_chave_so_quem_fecha_a_regra_vira_qualificado(monkeypatch):
    _, nao = _registrar({"qualificado": False, "pediu_humano": True}, monkeypatch, flag="on")
    nao.assert_not_called()
    _, sim = _registrar({"qualificado": True, "pediu_humano": False}, monkeypatch, flag="on")
    sim.assert_called_once()


def test_repasse_da_ia_nao_muda_com_a_chave(monkeypatch):
    """Sem estados no contexto (repasse da IA), a chave não tira qualificado de ninguém."""
    _, qualificado = _registrar(None, monkeypatch, flag="on")
    qualificado.assert_called_once()
