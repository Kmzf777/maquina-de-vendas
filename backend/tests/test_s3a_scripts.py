"""S3a: acertos retroativos (K5 e K7). Fica sob teste a DECISÃO de cada script: o que entra no
lote, o que fica de fora e o que o desfazer devolve. Nenhum deles foi executado em produção.
"""
import pytest

import app.leads.degustacao as dg
from scripts import s3a_levar_compradores_de_kit as levar
from scripts import s3a_lista_manuais_kit as manuais
from scripts import s3a_tipo_das_vendas as tipos

KIT = 16637692216
JA = dg.PIPELINE_JOAO_ATACADO
JP = dg.PIPELINE_JOAO_PL
RA = dg.PIPELINE_JOAO_REPOSICAO_ATACADO
DEG = dg.PIPELINE_DEGUSTACAO


def v(id_, lead="L1", tipo=None, status="registrada", quando="2026-08-01T12:00:00+00:00",
      fonte=None, **over):
    return {"id": id_, "lead_id": lead, "tipo": tipo, "tipo_fonte": fonte, "status": status,
            "sold_at": quando, "origin": "bling", **over}


# ── acerto 1: tipo das vendas com item ───────────────────────────────────────────────
def test_tipo_sai_dos_itens():
    itens = {"A": [{"bling_product_id": KIT}, {"bling_product_id": 5}],
             "B": [{"bling_product_id": 5}]}
    lote = tipos.classificar([v("A"), v("B"), v("C")], itens)
    assert lote == [{"id": "A", "tipo": "kit"}, {"id": "B", "tipo": "pedido"}]   # C não tem item


def test_venda_ja_classificada_ou_corrigida_pelo_vendedor_fica_de_fora():
    itens = {"A": [{"bling_product_id": 5}], "B": [{"bling_product_id": 5}]}
    lote = tipos.classificar([v("A", tipo="pedido", fonte="itens"),
                              v("B", tipo="kit", fonte="vendedor")], itens)
    assert lote == []


def test_cancelada_tambem_recebe_tipo():
    # O tipo descreve a venda; quem decide se ela conta é o status.
    assert tipos.classificar([v("A", status="cancelada")], {"A": [{"bling_product_id": KIT}]}) \
        == [{"id": "A", "tipo": "kit"}]


def test_desfazer_do_tipo_so_volta_o_que_o_lote_gravou():
    registro = [{"id": "A", "tipo": "kit"}, {"id": "B", "tipo": "pedido"}, {"id": "C", "tipo": "kit"}]
    agora = {"A": {"tipo": "kit", "tipo_fonte": "itens"},
             "B": {"tipo": "kit", "tipo_fonte": "vendedor"},     # o João corrigiu depois
             "C": {"tipo": "pedido", "tipo_fonte": "itens"}}     # os itens mudaram depois
    assert tipos.a_desfazer(registro, agora) == ["A"]


# ── acerto 2: lista das manuais com "kit" no texto (só leitura) ──────────────────────
@pytest.mark.parametrize("produto, obs, esperado", [
    ("Kit degustação", None, True), ("KIT", None, True), ("Café 5kg", "mandei o kit junto", True),
    ("Café 5kg", None, False), ("Marketing", "", False),
])
def test_kit_no_texto(produto, obs, esperado):
    assert manuais.tem_kit_no_texto({"product": produto, "notes": obs}) is esperado


def test_linha_da_lista_nao_expoe_dado_do_cliente():
    linha = manuais.linha({"id": "0f3c9a1e-aaaa-bbbb-cccc-000000000000", "lead_id": "7d2e4b6a-1111",
                           "product": "kit degustação", "notes": None, "value": 59.9,
                           "sold_at": "2026-09-10T15:00:00+00:00", "sold_by": "joao@x"},
                          {"name": "Maria Aparecida Souza", "phone": "5534999990000"})
    assert linha["venda"] == "0f3c9a1e" and linha["lead"] == "7d2e4b6a"
    assert linha["primeiro_nome"] == "Maria"
    assert "5534999990000" not in str(linha) and "Souza" not in str(linha)


# ── acerto 3: os compradores só de kit vão ao funil novo (K7, E17) ───────────────────
def test_so_entra_quem_comprou_apenas_kit_desde_julho():
    vendas = [
        v("K1", "SO_KIT", tipo="kit"),
        v("K2", "COMPROU_DEPOIS", tipo="kit"), v("P2", "COMPROU_DEPOIS", tipo="pedido"),
        v("K3", "TEM_MANUAL", tipo="kit"), v("M3", "TEM_MANUAL", tipo=None, origin="manual"),
        v("K4", "KIT_CANCELADO", tipo="kit", status="cancelada"),
        v("K5", "KIT_ANTIGO", tipo="kit", quando="2026-05-01T12:00:00+00:00"),
        v("K6", "PEDIDO_CANCELADO", tipo="kit"),
        v("P6", "PEDIDO_CANCELADO", tipo="pedido", status="cancelada"),
    ]
    escolhidos = levar.selecionar(vendas)
    assert {e["lead_id"]: e["sale_id"] for e in escolhidos} == {"SO_KIT": "K1", "PEDIDO_CANCELADO": "K6"}


def test_com_dois_kits_vale_o_mais_recente():
    vendas = [v("K1", tipo="kit", quando="2026-08-01T12:00:00+00:00"),
              v("K2", tipo="kit", quando="2026-10-01T12:00:00+00:00")]
    assert levar.selecionar(vendas) == [{"lead_id": "L1", "sale_id": "K2",
                                         "sold_at": "2026-10-01T12:00:00+00:00"}]


def card(id_, funil, etapa="respondeu", fechado=None, categoria=None):
    return {"id": id_, "pipeline_id": funil, "stage_id": f"s-{etapa}", "etapa_key": etapa,
            "category": categoria, "closed_at": fechado, "created_at": "2026-09-01",
            "entered_stage_at": "2026-09-02T00:00:00+00:00"}


def test_plano_move_o_mesmo_card_e_guarda_de_onde_veio():
    p = levar.plano({"id": "L1", "name": "Carla Dias", "segmento": None}, [card("D1", JP)], None)
    assert p["acao"] == "mover" and p["deal_id"] == "D1" and p["segmento"] == "private_label"
    assert p["antes"] == {"pipeline_id": JP, "stage_id": "s-respondeu", "category": None,
                          "entered_stage_at": "2026-09-02T00:00:00+00:00"}
    assert p["grava_segmento_no_lead"] is True
    assert p["primeiro_nome"] == "Carla"


def test_plano_move_o_card_de_cliente_ativo_da_reposicao():
    p = levar.plano({"id": "L1", "name": "Ana", "segmento": "atacado"},
                    [card("R1", RA, etapa="novo"), card("R0", RA, etapa="fechado_ganho", fechado="x")], None)
    assert p["acao"] == "mover" and p["deal_id"] == "R1"
    assert p["grava_segmento_no_lead"] is False


def test_plano_cria_quando_nao_ha_card_e_fica_a_definir_sem_segmento():
    p = levar.plano({"id": "L1", "name": None, "segmento": "exportacao"}, [], None)
    assert p["acao"] == "criar" and p["deal_id"] is None and p["segmento"] is None
    assert p["grava_segmento_no_lead"] is False
    assert p["primeiro_nome"] == ""


def test_plano_pula_quem_ja_esta_na_degustacao():
    p = levar.plano({"id": "L1", "name": "Ana", "segmento": None},
                    [card("G1", DEG, etapa="kit_enviado")], None)
    assert p["acao"] == "ja_na_degustacao"


def test_desfazer_devolve_o_card_movido_se_ele_ainda_esta_em_kit_enviado():
    reg = {"lead_id": "L1", "acao": "mover", "deal_id": "D1", "grava_segmento_no_lead": True,
           "segmento": "private_label",
           "antes": {"pipeline_id": JP, "stage_id": "s-respondeu", "category": None,
                     "entered_stage_at": "2026-09-02T00:00:00+00:00"}}
    agora = {"pipeline_id": DEG, "etapa_key": "kit_enviado", "closed_at": None}
    passo = levar.passo_de_desfazer(reg, agora, segmento_do_lead="private_label")
    assert passo == {"acao": "devolver", "deal_id": "D1", "campos": reg["antes"],
                     "limpar_segmento_do_lead": True}


def test_desfazer_nao_mexe_em_card_que_o_joao_ja_andou():
    reg = {"lead_id": "L1", "acao": "mover", "deal_id": "D1", "grava_segmento_no_lead": False,
           "segmento": "atacado", "antes": {"pipeline_id": JA, "stage_id": "s", "category": None,
                                            "entered_stage_at": None}}
    for agora in ({"pipeline_id": DEG, "etapa_key": "respondeu", "closed_at": None},
                  {"pipeline_id": DEG, "etapa_key": "fechado_ganho", "closed_at": "2026-12-20"},
                  {"pipeline_id": JA, "etapa_key": "respondeu", "closed_at": None},
                  None):
        assert levar.passo_de_desfazer(reg, agora, segmento_do_lead="atacado")["acao"] == "manter"


def test_desfazer_apaga_o_card_criado_e_nao_limpa_segmento_que_mudou():
    reg = {"lead_id": "L1", "acao": "criar", "deal_id": "N1", "grava_segmento_no_lead": True,
           "segmento": "atacado", "antes": None}
    agora = {"pipeline_id": DEG, "etapa_key": "kit_enviado", "closed_at": None}
    passo = levar.passo_de_desfazer(reg, agora, segmento_do_lead="private_label")
    assert passo == {"acao": "apagar", "deal_id": "N1", "campos": None,
                     "limpar_segmento_do_lead": False}


def test_plano_aponta_o_card_de_reposicao_que_sobra_sem_mexer_nele():
    # Medido em 05/12/2026: os 9 que estão em "Cliente Ativo" tendo comprado só kit têm TAMBÉM
    # um card aberto no funil do João. O do João é o que vai para "Kit enviado"; o de Reposição
    # sobra como "cliente ativo" falso. O acerto só aponta: o que fazer com ele é do Rafael.
    p = levar.plano({"id": "L1", "name": "Ana", "segmento": None},
                    [card("J1", JP), card("R1", RA, etapa="novo"),
                     card("R0", RA, etapa="fechado_ganho", fechado="x")], None)
    assert p["acao"] == "mover" and p["deal_id"] == "J1"
    assert p["sobra_em_reposicao"] == ["R1"]


def test_plano_sem_sobra_quando_o_card_movido_e_o_da_reposicao():
    p = levar.plano({"id": "L1", "name": "Ana", "segmento": None}, [card("R1", RA, etapa="novo")], None)
    assert p["deal_id"] == "R1" and p["sobra_em_reposicao"] == []


# ── sobra em Reposição (E29, E33): apagada pelo acerto, e só se for "vazia" ──────────────
def _sobra(**over):
    base = {"id": "R1", "pipeline_id": RA, "etapa_key": "novo", "closed_at": None, "value": 0,
            "title": "Reposição"}
    base.update(over)
    return base


def test_sobra_vazia_pode_ser_apagada():
    assert levar.sobra_apagavel(_sobra(), vendas_ligadas=0, orcamentos_ligados=0) is True
    assert levar.sobra_apagavel(_sobra(value=None), vendas_ligadas=0, orcamentos_ligados=0) is True


@pytest.mark.parametrize("card, vendas, orcs", [
    (_sobra(value=350.0), 0, 0),                    # alguém pôs valor
    (_sobra(etapa_key="chamado_reposicao"), 0, 0),  # o João já andou
    (_sobra(closed_at="2026-11-01"), 0, 0),
    (_sobra(pipeline_id=JP), 0, 0),                 # não é Reposição
    (_sobra(), 1, 0),                               # tem venda apontando para ele
    (_sobra(), 0, 1),                               # tem orçamento apontando para ele
])
def test_sobra_com_qualquer_sinal_de_uso_fica(card, vendas, orcs):
    assert levar.sobra_apagavel(card, vendas_ligadas=vendas, orcamentos_ligados=orcs) is False


def test_o_padrao_e_apagar_a_sobra():
    # E33 (Rafael, 06/12/2026, "6 A"): apagar, com registro e desfazer. `--sobra manter` desliga.
    assert levar.MODOS_DA_SOBRA == ("apagar", "manter")
    assert levar.modo_da_sobra([]) == "apagar"
    assert levar.modo_da_sobra(["--aplicar"]) == "apagar"
    assert levar.modo_da_sobra(["--sobra", "manter"]) == "manter"
    assert levar.modo_da_sobra(["--sobra", "qualquer"]) == "apagar"


def test_desfazer_recria_a_sobra_apagada_so_se_ela_nao_existe():
    linha = {"id": "R1", "lead_id": "L1", "title": "Reposição"}
    assert levar.passo_de_desfazer_sobra(linha, existe=False) == {"acao": "recriar", "linha": linha}
    assert levar.passo_de_desfazer_sobra(linha, existe=True) == {"acao": "manter", "linha": None}


# ── teto de 1.000 linhas do PostgREST (achado da S2 no acerto 4, 06/12/2026) ───────────────
class _TabelaComTeto:
    """Imita o PostgREST: devolve no máximo 1.000 linhas por pedido, respeitando `range`."""
    TETO = 1000

    def __init__(self, linhas):
        self._linhas, self._ini, self._fim, self._filtro = linhas, 0, None, None

    def select(self, *_a, **_k): return self
    def gte(self, *_a): return self
    def order(self, *_a, **_k): return self
    def limit(self, _n): return self

    def in_(self, coluna, valores):
        self._filtro = (coluna, set(valores)); return self

    def range(self, ini, fim):
        self._ini, self._fim = ini, fim; return self

    def execute(self):
        linhas = self._linhas
        if self._filtro:
            linhas = [l for l in linhas if l[self._filtro[0]] in self._filtro[1]]
        fim = len(linhas) if self._fim is None else self._fim + 1
        dados = linhas[self._ini:min(fim, self._ini + self.TETO)]
        return type("R", (), {"data": dados})()


class _BancoComTeto:
    def __init__(self, tabelas): self._t = tabelas
    def table(self, nome): return _TabelaComTeto(self._t[nome])


def test_itens_sao_lidos_inteiros_mesmo_passando_de_mil_linhas():
    ids = [f"S{i}" for i in range(100)]
    itens = [{"sale_id": s, "bling_product_id": n} for s in ids for n in range(25)]   # 2.500 linhas
    lidos = tipos._itens(_BancoComTeto({"sale_items": itens}), ids)
    assert sum(len(v) for v in lidos.values()) == 2500


def test_vendas_recentes_sao_lidas_inteiras_mesmo_passando_de_mil():
    vendas = [{"id": f"S{i}", "lead_id": f"L{i}", "sold_at": "2026-08-01"} for i in range(2300)]
    assert len(levar._leads_com_venda_recente(_BancoComTeto({"sales": vendas}))) == 2300
