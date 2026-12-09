"""S16b — cliente que parou de comprar vai para "Em atenção" (H79; respostas 10 A, 11 A, 12, 13 A).

Lado do ALERTA ao João (o lado da régua é da S3b): alerta aberto há 30 dias, sem pedido, sem
orçamento e sem "Falei com ele" / "Adiar" / "Perdido" → o card de Reposição vai para "Em atenção"
e nasce um aviso para o pop-up. Sem card, nasce o aviso pedindo ao João que escolha onde o card
fica. Nada manda mensagem a ninguém.
"""
from datetime import date

import pytest

from app.utils.ciclo_recompra import avaliar_cliente
from app.em_atencao.avisos import registrar_aviso_em_atencao
from app.em_atencao.varredura import (
    DIAS_ABERTO_PARA_EM_ATENCAO,
    Acao,
    executar,
    planejar_alerta,
)

HOJE = date(2026, 12, 9)


def antes(n: int) -> str:
    return date.fromordinal(HOJE.toordinal() - n).isoformat()


def linha(**p):
    base = {
        "lead_id": "L1", "segmento": "atacado", "eh_pdm": False, "opt_out": False, "n_pedidos": 4,
        "dias_pedido": [antes(130), antes(90), antes(50), antes(10)], "valor_12m": 5000,
        "card_id": "D1", "card_funil": "atacado", "ultimo_contato_em": None, "adiar_ate": None,
        "perdido_em": None, "nome": "Carlos", "empresa": "Empório",
    }
    base.update(p)
    return base


# ── avaliar_cliente: a mesma regra do frontend (lib/alerta-ciclo.ts) ─────────────────────────
class TestAvaliarCliente:
    def test_no_ciclo_e_aberto(self):
        assert avaliar_cliente(linha(dias_pedido=[antes(150), antes(110), antes(70), antes(48)]), HOJE)["estado"] == "no_ciclo"
        item = avaliar_cliente(linha(dias_pedido=[antes(169), antes(129), antes(89), antes(49)]), HOJE)
        assert item["estado"] == "aberto"
        assert item["ciclo_dias"] == 40
        assert item["avisa_em"] == HOJE.isoformat()  # 1º dia além de ciclo + folga (40 + 8)

    def test_regua_fica_fora(self):
        assert avaliar_cliente(linha(n_pedidos=2, dias_pedido=[antes(200), antes(100)]), HOJE) is None

    def test_private_label_com_um_pedido_usa_36(self):
        assert avaliar_cliente(linha(segmento="private_label", n_pedidos=1, dias_pedido=[antes(44)]), HOJE)["estado"] == "aberto"
        assert avaliar_cliente(linha(segmento="private_label", n_pedidos=1, dias_pedido=[antes(43)]), HOJE)["estado"] == "no_ciclo"

    def test_parado_contatado_adiado_perdido(self):
        base = [antes(169), antes(129), antes(89), antes(60)]
        assert avaliar_cliente(linha(dias_pedido=[antes(241), antes(201), antes(161), antes(121)]), HOJE)["estado"] == "parado"
        assert avaliar_cliente(linha(dias_pedido=base, ultimo_contato_em=f"{antes(5)}T13:00:00Z"), HOJE)["estado"] == "contatado"
        assert avaliar_cliente(linha(dias_pedido=base, ultimo_contato_em=f"{antes(45)}T13:00:00Z"), HOJE)["estado"] == "aberto"
        assert avaliar_cliente(linha(dias_pedido=base, adiar_ate=antes(-3)), HOJE)["estado"] == "adiado"
        assert avaliar_cliente(linha(dias_pedido=base, adiar_ate=HOJE.isoformat()), HOJE)["estado"] == "aberto"
        assert avaliar_cliente(linha(dias_pedido=base, perdido_em=f"{antes(2)}T13:00:00Z"), HOJE)["estado"] == "perdido"
        assert avaliar_cliente(linha(dias_pedido=base, perdido_em=f"{antes(70)}T13:00:00Z"), HOJE)["estado"] == "aberto"


# ── planejar_alerta: quem vai para "Em atenção" hoje ─────────────────────────────────────────
ETAPAS = {"P-AT": "S-AT-EM", "P-PL": "S-PL-EM"}


def aberto_ha(dias: int, **p):
    """Cliente com ciclo 40 cujo alerta abriu há `dias` dias (abre no dia 49 sem pedido)."""
    ultimo = 49 + dias
    return linha(dias_pedido=[antes(ultimo + 120), antes(ultimo + 80), antes(ultimo + 40), antes(ultimo)], **p)


def plano(linhas, cards=None, orcamentos=None):
    itens = [i for i in (avaliar_cliente(l, HOJE) for l in linhas) if i]
    return planejar_alerta(itens, cards or {}, orcamentos or {}, ETAPAS, HOJE)


class TestPlanejarAlerta:
    def test_trinta_dias_aberto_com_card_ativo_move(self):
        assert DIAS_ABERTO_PARA_EM_ATENCAO == 30
        acoes = plano([aberto_ha(30)], cards={"L1": ("D1", "P-AT", "novo")})
        assert acoes == [Acao(tipo="mover", lead_id="L1", deal_id="D1", pipeline_id="P-AT",
                              etapa_destino="S-AT-EM", episodio=antes(79))]

    def test_ja_chamado_tambem_move(self):
        acoes = plano([aberto_ha(40)], cards={"L1": ("D1", "P-PL", "chamado_reposicao")})
        assert [(a.tipo, a.etapa_destino) for a in acoes] == [("mover", "S-PL-EM")]

    def test_vinte_e_nove_dias_ainda_nao(self):
        assert plano([aberto_ha(29)], cards={"L1": ("D1", "P-AT", "novo")}) == []

    def test_card_em_proposta_ou_ja_em_atencao_nao_move(self):
        assert plano([aberto_ha(30)], cards={"L1": ("D1", "P-AT", "proposta_enviada")}) == []
        assert plano([aberto_ha(30)], cards={"L1": ("D1", "P-AT", "em_atencao")}) == []

    def test_orcamento_depois_que_o_alerta_abriu_segura(self):
        item = avaliar_cliente(aberto_ha(30), HOJE)
        assert plano([aberto_ha(30)], cards={"L1": ("D1", "P-AT", "novo")}, orcamentos={"L1": item["avisa_em"]}) == []
        # orçamento ANTES de o alerta abrir não segura
        assert len(plano([aberto_ha(30)], cards={"L1": ("D1", "P-AT", "novo")}, orcamentos={"L1": antes(200)})) == 1

    def test_falei_adiar_perdido_seguram(self):
        base = dict(cards={"L1": ("D1", "P-AT", "novo")})
        assert plano([aberto_ha(30, ultimo_contato_em=f"{antes(3)}T12:00:00Z")], **base) == []
        assert plano([aberto_ha(30, adiar_ate=antes(-5))], **base) == []
        assert plano([aberto_ha(30, perdido_em=f"{antes(3)}T12:00:00Z")], **base) == []

    def test_sem_card_o_joao_escolhe(self):
        acoes = plano([aberto_ha(30, card_id=None, card_funil=None)])
        assert acoes == [Acao(tipo="escolher_card", lead_id="L1", deal_id=None, pipeline_id=None,
                              etapa_destino=None, episodio=antes(79))]

    def test_parado_e_no_ciclo_ficam_fora(self):
        assert plano([linha(dias_pedido=[antes(241), antes(201), antes(161), antes(121)])],
                     cards={"L1": ("D1", "P-AT", "novo")}) == []
        assert plano([linha()], cards={"L1": ("D1", "P-AT", "novo")}) == []


# ── executar: chave desligada não faz nada; ligada move e grava o aviso ──────────────────────
class _Consulta:
    def __init__(self, sb, tabela):
        self.sb, self.tabela, self.op = sb, tabela, None

    def update(self, payload):
        self.op = ("update", payload)
        return self

    def upsert(self, payload, **kw):
        self.op = ("upsert", payload, kw)
        return self

    def eq(self, col, val):
        self.op = self.op + (("eq", col, val),)
        return self

    def in_(self, col, vals):
        self.op = self.op + (("in", col, tuple(vals)),)
        return self

    def execute(self):
        self.sb.chamadas.append((self.tabela,) + self.op)
        return type("R", (), {"data": [{"id": "x"}]})()


class SbFalso:
    def __init__(self):
        self.chamadas = []

    def table(self, nome):
        return _Consulta(self, nome)


def _acao_mover():
    return Acao(tipo="mover", lead_id="L1", deal_id="D1", pipeline_id="P-AT", etapa_destino="S-AT-EM", episodio="2026-09-21")


class TestExecutar:
    def test_chave_desligada_nao_toca_no_banco(self):
        sb = SbFalso()
        feitos = executar(sb, [_acao_mover()], ligado=False)
        assert sb.chamadas == []
        assert feitos == {"mover": 0, "escolher_card": 0, "simulado": 1}

    def test_mover_atualiza_so_se_a_etapa_ainda_e_viva_e_grava_o_aviso(self):
        sb = SbFalso()
        feitos = executar(sb, [_acao_mover()], ligado=True)
        assert feitos == {"mover": 1, "escolher_card": 0, "simulado": 0}
        tabela, op, payload, *filtros = sb.chamadas[0]
        assert (tabela, op) == ("deals", "update")
        assert payload["stage_id"] == "S-AT-EM" and payload["stage"] == "em_atencao"
        assert ("eq", "id", "D1") in filtros
        # guarda contra corrida: só move se o card ainda está em Cliente Ativo / Já chamado
        assert ("in", "stage", ("novo", "chamado_reposicao")) in filtros
        assert sb.chamadas[1][0:2] == ("avisos_em_atencao", "upsert")
        assert sb.chamadas[1][2]["origem"] == "alerta" and sb.chamadas[1][2]["deal_id"] == "D1"

    def test_escolher_card_grava_aviso_que_pede_o_card(self):
        sb = SbFalso()
        acao = Acao(tipo="escolher_card", lead_id="L1", deal_id=None, pipeline_id=None, etapa_destino=None, episodio="2026-09-21")
        executar(sb, [acao], ligado=True)
        assert [c[0:2] for c in sb.chamadas] == [("avisos_em_atencao", "upsert")]
        assert sb.chamadas[0][2]["precisa_card"] is True and sb.chamadas[0][2]["deal_id"] is None


class TestRegistrarAviso:
    def test_um_aviso_por_cliente_origem_e_episodio(self):
        sb = SbFalso()
        registrar_aviso_em_atencao(sb, "L1", "D1", "regua", episodio="2026-09-21")
        tabela, op, payload, kw = sb.chamadas[0]
        assert (tabela, op) == ("avisos_em_atencao", "upsert")
        assert payload == {"lead_id": "L1", "deal_id": "D1", "origem": "regua", "episodio": "2026-09-21",
                           "precisa_card": False, "contexto": {}}
        assert kw == {"on_conflict": "lead_id,origem,episodio", "ignore_duplicates": True}

    def test_origem_invalida_levanta(self):
        with pytest.raises(ValueError):
            registrar_aviso_em_atencao(SbFalso(), "L1", "D1", "outra", episodio="2026-09-21")


def test_worker_roda_a_varredura_de_hora_em_hora():
    from app.worker.main import TASK_SPECS
    spec = [s for s in TASK_SPECS if s[0] == "em-atencao-alerta"]
    assert spec and spec[0][1] == "periodic" and spec[0][3] == 3600
