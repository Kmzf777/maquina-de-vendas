"""P6 / Task 6.2 — o envio relê as vendas e cancela com `lead_comprou`."""
from datetime import timedelta
from types import SimpleNamespace

from app.follow_up import scheduler as S
from app.follow_up.cadence_joao import PIPELINE_REPOSICAO_PRIVATE_LABEL
from tests import test_scheduler_joao_2026_09_18 as T

NOW = T.NOW


def _iso(dias):
    return (NOW - timedelta(days=dias)).isoformat()


def _venda(dias, *, id="s1", status="registrada", lead="lead-1"):
    return {"id": id, "lead_id": lead, "sold_at": _iso(dias), "created_at": _iso(dias),
            "status": status}


class _TabelaVendas:
    def __init__(self, vendas):
        self.vendas, self.lead = vendas, None

    def select(self, *a, **k):
        return self

    def eq(self, col, val):
        if col == "lead_id":
            self.lead = val
        return self

    def execute(self):
        return SimpleNamespace(data=[v for v in self.vendas if v["lead_id"] == self.lead])


class _ComVendas(T._FakeSupabase):
    def __init__(self, deals, vendas, stages=None, quebra=False):
        super().__init__(deals, stages)
        self.vendas, self.quebra = vendas, quebra

    def table(self, nome):
        if nome == "sales":
            if self.quebra:
                raise RuntimeError("statement timeout")
            return _TabelaVendas(self.vendas)
        return super().table(nome)


def _db(vendas, *, deal_criado_dias=200, quebra=False):
    return _ComVendas(
        deals={"deal-1": {"id": "deal-1", "pipeline_id": S.PIPELINE_JOAO_ATACADO,
                          "stage_id": T.ETAPA_NOVO_ATACADO,
                          "created_at": _iso(deal_criado_dias)}},
        vendas=vendas, quebra=quebra)


ETAPA_KIT_ENVIADO = "st-kit-enviado-degustacao"


def _db_kit(vendas):
    """Régua de 05/12/2026 (K1): o card do pós-kit mora no funil "João - Degustação",
    etapa "Kit enviado" — não mais em "Cliente Ativo" da Reposição."""
    return _ComVendas(
        deals={"deal-1": {"id": "deal-1", "pipeline_id": S.PIPELINE_JOAO_DEGUSTACAO,
                          "stage_id": ETAPA_KIT_ENVIADO,
                          "created_at": _iso(30)}},
        vendas=vendas,
        stages=T.ETAPAS_COM_REPOSICAO + [
            {"id": ETAPA_KIT_ENVIADO, "key": "kit_enviado",
             "pipeline_id": S.PIPELINE_JOAO_DEGUSTACAO}])


def _job_kit():
    return T._joao_job(job_type="joao_kit", metadata={
        "cadencia": "kit", "funil": "degustacao", "toque": 2,
        "template_name": "joao_kit_serviu", "matricula_em": _iso(7)})


class _TabelaFixa:
    """Tabela só-leitura que devolve sempre as mesmas linhas, com qualquer filtro."""

    def __init__(self, linhas):
        self.linhas = linhas

    def select(self, *a, **k):
        return self

    def eq(self, *a):
        return self

    def in_(self, *a):
        return self

    def limit(self, *a):
        return self

    def order(self, *a, **k):
        return self

    def execute(self):
        return SimpleNamespace(data=[dict(l) for l in self.linhas])


class _TabelaDeals(T._FakeTable):
    """`deals` do dublê, mais a busca do card no funil de Reposição Private Label."""

    def __init__(self, db, nome, cards_pl):
        super().__init__(db, nome)
        self.cards_pl = cards_pl

    def execute(self):
        if self.op == "select" and self.filtros.get("pipeline_id") == PIPELINE_REPOSICAO_PRIVATE_LABEL:
            return SimpleNamespace(data=[dict(c) for c in self.cards_pl])
        return super().execute()


class _ComGrupoDoAlerta(_ComVendas):
    """Régua de 08/12/2026 (H56/H64): no envio da reposição, depois de "venda depois da
    matrícula", o código relê o grupo do alerta — `leads` (segmento), `deals` (card no funil
    de Reposição Private Label) e `sale_items` (Praça da Moça). Aqui com dados NEUTROS:
    segmento atacado, nenhum card de private label, itens sem Praça da Moça."""

    def __init__(self, *a, segmento="atacado", cards_pl=(), itens=None, **k):
        super().__init__(*a, **k)
        self.segmento, self.cards_pl = segmento, list(cards_pl)
        self.itens = itens if itens is not None else [
            {"sale_id": v["id"], "descricao": "Clássico 500g"} for v in self.vendas]
        self.lidas: list[str] = []

    def table(self, nome):
        self.lidas.append(nome)
        if nome == "leads":
            return _TabelaFixa([{"id": "lead-1", "segmento": self.segmento}])
        if nome == "sale_items":
            return _TabelaFixa(self.itens)
        if nome == "deals":
            return _TabelaDeals(self, nome, self.cards_pl)
        return super().table(nome)


def _db_reposicao(vendas):
    return _ComGrupoDoAlerta(
        deals={"deal-1": {"id": "deal-1", "pipeline_id": S.PIPELINE_JOAO_REPOSICAO_ATACADO,
                          "stage_id": T.ETAPA_JA_CHAMADO_REPOSICAO,
                          "created_at": _iso(200)}},
        vendas=vendas, stages=T.ETAPAS_COM_REPOSICAO)


def _job_reposicao(**metadata):
    return T._joao_job(job_type="joao_reposicao", metadata={
        "cadencia": "reposicao", "funil": "reposicao_atacado", "toque": 2,
        "template_name": "joao_reposicao_75", "matricula_em": _iso(30), **metadata})


def test_toque_de_prospeccao_e_cancelado_quando_o_lead_comprou():
    calls = T._run_handler(T._joao_job(), sb=_db([_venda(2)]))
    calls["cancel"].assert_called_once_with("job-joao-1", "lead_comprou")
    calls["meta"].send_template.assert_not_awaited()


def test_venda_depois_da_criacao_do_card_cancela_mesmo_antiga():
    calls = T._run_handler(T._joao_job(), sb=_db([_venda(60)], deal_criado_dias=90))
    calls["cancel"].assert_called_once_with("job-joao-1", "lead_comprou")


def test_sem_venda_o_toque_sai():
    calls = T._run_handler(T._joao_job(), sb=_db([]))
    calls["meta"].send_template.assert_awaited_once()
    calls["cancel"].assert_not_called()


def test_venda_cancelada_nao_segura_o_toque():
    calls = T._run_handler(T._joao_job(), sb=_db([_venda(2, status="cancelada")]))
    calls["meta"].send_template.assert_awaited_once()


def test_falha_ao_ler_vendas_adia_sem_estado_terminal():
    calls = T._run_handler(T._joao_job(), sb=_db([], quebra=True))
    calls["meta"].send_template.assert_not_awaited()
    calls["cancel"].assert_not_called()
    calls["sent"].assert_not_called()


def test_kit_cancela_se_o_lead_comprou_depois_da_matricula():
    calls = T._run_handler(_job_kit(), sb=_db_kit([_venda(27, id="kit"), _venda(1, id="nova")]))
    calls["cancel"].assert_called_once_with("job-joao-1", "lead_comprou")
    calls["meta"].send_template.assert_not_awaited()


def test_kit_sem_compra_nova_sai():
    calls = T._run_handler(_job_kit(), sb=_db_kit([_venda(27, id="kit")]))
    calls["meta"].send_template.assert_awaited_once()


# Substitui `test_reposicao_nao_e_afetada_pela_regra`: desde a régua de 05/12/2026 (A4) a
# Reposição do Atacado é contada do ÚLTIMO PEDIDO, e por isso passou a reler as vendas no
# envio — a mesma regra do kit: pedido novo depois da matrícula encerra a régua.
def test_reposicao_cancela_se_o_cliente_pediu_de_novo_depois_da_matricula():
    calls = T._run_handler(
        _job_reposicao(), sb=_db_reposicao([_venda(75, id="antigo"), _venda(1, id="novo")]))
    calls["cancel"].assert_called_once_with("job-joao-1", "lead_comprou")
    calls["meta"].send_template.assert_not_awaited()


def test_reposicao_sem_pedido_novo_sai():
    """O pedido que DISPAROU a régua (anterior à matrícula) não a encerra. Régua de 08/12/2026
    (H56/H64): o envio também relê o grupo do alerta; com cliente de atacado neutro, sai."""
    sb = _db_reposicao([_venda(75, id="antigo")])
    calls = T._run_handler(_job_reposicao(), sb=sb)
    calls["meta"].send_template.assert_awaited_once()
    assert calls["meta"].send_template.await_args.args[1] == "joao_reposicao_75"
    calls["cancel"].assert_not_called()
    assert {"leads", "sale_items"} <= set(sb.lidas)


def test_reposicao_com_pedido_novo_cancelado_sai():
    """Régua de 08/12/2026 (H56/H64): o grupo do alerta é relido com dados neutros."""
    sb = _db_reposicao([_venda(75, id="antigo"), _venda(1, id="novo", status="cancelada")])
    calls = T._run_handler(_job_reposicao(), sb=sb)
    calls["meta"].send_template.assert_awaited_once()
    assert {"leads", "sale_items"} <= set(sb.lidas)
