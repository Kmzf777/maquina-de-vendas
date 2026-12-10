"""S3a: funil "João - Degustação" (decisões K1, K8, G1, E2, E17 e E21 do Rafael, 04 e 05/12/2026).

O banco é trocado inteiro pelas funções de módulo de `degustacao` (mesmo estilo de
`test_f8_card_comercial.py`): fica sob teste a DECISÃO de entrar, ficar ou sair do funil.

Regras:
- ENTRA: venda válida COM kit, de lead sem pedido anterior que não seja kit. O MESMO card
  aberto vai para "Kit enviado"; sem card, cria ali.
- NÃO ENTRA: quem já é cliente; quem tem venda antiga sem tipo (manual sem item).
- SAI: primeira venda válida SEM kit de quem tem card aberto na Degustação: o card fecha como
  Ganho e a Reposição do segmento abre.
- Segmento do card (E17): `leads.segmento`; senão o funil de onde o card veio; senão o ramo
  dos botões; senão "a definir" (None).
"""
import pytest

import app.leads.degustacao as dg
import app.leads.reposicao as rep

DEG = rep.PIPELINE_DEGUSTACAO
JA = "9706a14a-3d9a-413b-bceb-26838fc2cc45"
JP = "24fb6ce8-6b7b-4612-970d-8debb8c041b7"
VA = "bda5a3c1-d12b-4df8-bf94-f0e1b9bb0bdb"
VP = "4b70553e-a111-4679-8fa1-e79c12b3c17b"
RA = "79e35e6b-01d1-482a-bdf0-64c733ff1ca4"
RP = "9c027143-72f6-42d6-861f-a494ba5bbb4f"
FRIOS = "a9487d77-ae93-42fe-89b8-9747d5e9cdf4"
ARTHUR = "4a0c9f7f-47ac-45b1-a760-e2ffc976ccf9"


def card(id_, funil, etapa="respondeu", criado="2026-11-01", fechado=None, categoria=None):
    return {"id": id_, "pipeline_id": funil, "stage_id": f"s-{etapa}", "etapa_key": etapa,
            "category": categoria, "value": None, "closed_at": fechado, "created_at": criado}


def venda(id_="S1", tipo="kit", status="registrada", quando="2026-12-05T12:00:00+00:00", **over):
    base = {"id": id_, "lead_id": "L1", "deal_id": None, "value": 89.9, "status": status,
            "sold_at": quando, "tipo": tipo}
    base.update(over)
    return base


@pytest.fixture
def db(monkeypatch):
    e = {"vendas": {}, "cards": [], "lead": {"id": "L1", "name": "Empório X", "segmento": None},
         "ramo": None, "funil_existe": True,
         "updates": [], "criados": [], "vinculos": [], "segmentos": [], "reposicao": []}

    monkeypatch.setattr(dg, "_venda", lambda s: e["vendas"].get(s))
    monkeypatch.setattr(dg, "_vendas_do_lead", lambda _l: list(e["vendas"].values()))
    monkeypatch.setattr(dg, "_cards_do_lead", lambda _l: list(e["cards"]))
    monkeypatch.setattr(dg, "_etapa_id",
                        lambda funil, key: f"{funil[:4]}:{key}" if e["funil_existe"] else None)
    monkeypatch.setattr(dg, "_atualizar_card", lambda d, c: e["updates"].append((d, c)))
    monkeypatch.setattr(dg, "_lead", lambda _l: e["lead"])
    monkeypatch.setattr(dg, "_ramo_dos_botoes", lambda _l: e["ramo"])
    monkeypatch.setattr(dg, "_gravar_segmento_do_lead",
                        lambda l, s: e["segmentos"].append((l, s)))
    monkeypatch.setattr(dg, "_vincular_venda", lambda s, d: e["vinculos"].append((s, d)))
    monkeypatch.setattr(dg, "_abrir_reposicao", lambda l, d: e["reposicao"].append((l, d)))

    def _criar(lead_id, titulo, segmento):
        e["criados"].append((lead_id, titulo, segmento))
        return {"id": "NOVO"}
    monkeypatch.setattr(dg, "_criar_card", _criar)
    return e


def nada_gravado(db):
    return not (db["updates"] or db["criados"] or db["vinculos"] or db["reposicao"])


# ── tipo da venda (puro) ─────────────────────────────────────────────────────────────
def test_tipo_kit_quando_ha_um_dos_quatro_ids_mesmo_com_outro_produto():
    itens = [{"bling_product_id": 16637692216}, {"bling_product_id": 111}]
    assert dg.tipo_da_venda(itens) == "kit"          # E2


def test_tipo_pedido_quando_ha_itens_e_nenhum_e_kit():
    assert dg.tipo_da_venda([{"bling_product_id": 111}]) == "pedido"


def test_descricao_nao_decide_o_tipo():
    assert dg.tipo_da_venda([{"bling_product_id": None, "descricao": "Kit Degustação"}]) == "pedido"


@pytest.mark.parametrize("itens", [None, []])
def test_venda_sem_item_nao_tem_tipo(itens):
    assert dg.tipo_da_venda(itens) is None


# ── segmento do card (puro, E17) ─────────────────────────────────────────────────────
def test_segmento_do_lead_vem_primeiro():
    assert dg.segmento_inferido({"segmento": "private_label"}, JA, "atacado") == "private_label"


@pytest.mark.parametrize("funil, esperado", [
    (JA, "atacado"), (JP, "private_label"), (VA, "atacado"), (VP, "private_label"),
    (RA, "atacado"), (RP, "private_label"),
])
def test_sem_segmento_vale_o_funil_de_onde_o_card_veio(funil, esperado):
    assert dg.segmento_inferido({"segmento": None}, funil, None) == esperado


def test_sem_segmento_e_sem_funil_vale_o_ramo_dos_botoes():
    assert dg.segmento_inferido({"segmento": ""}, None, "private_label") == "private_label"


def test_sem_nada_fica_a_definir():
    assert dg.segmento_inferido({"segmento": None}, None, None) is None
    assert dg.segmento_inferido({"segmento": None}, ARTHUR, "consumo") is None


@pytest.mark.parametrize("seg", ["exportacao", "consumo"])
def test_exportacao_e_consumo_ficam_a_definir(seg):
    # E17: kit de lead de exportação ou consumo entra como "a definir".
    assert dg.segmento_inferido({"segmento": seg}, None, None) is None


def test_exportacao_com_card_no_funil_do_joao_herda_o_funil():
    assert dg.segmento_inferido({"segmento": "exportacao"}, JA, None) == "atacado"


# ── ENTRADA ──────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("funil, seg", [(JA, "atacado"), (JP, "private_label")])
def test_kit_move_o_mesmo_card_do_joao_para_kit_enviado(db, funil, seg):
    db["vendas"] = {"S1": venda()}
    db["cards"] = [card("D1", funil)]
    r = dg.apos_venda("S1")
    assert r == {"acao": "entrou_movido", "deal_id": "D1"}
    (deal, campos), = db["updates"]
    assert deal == "D1"
    assert campos["pipeline_id"] == DEG
    assert campos["stage_id"] == f"{DEG[:4]}:kit_enviado"
    assert campos["category"] == seg
    assert "closed_at" not in campos             # G1: kit não fecha o card
    assert db["criados"] == [] and db["reposicao"] == [] and db["vinculos"] == []


def test_card_so_na_valeria_tambem_e_movido(db):
    db["vendas"] = {"S1": venda()}
    db["cards"] = [card("V1", VP)]
    assert dg.apos_venda("S1") == {"acao": "entrou_movido", "deal_id": "V1"}
    assert db["updates"][0][1]["category"] == "private_label"


def test_card_do_joao_vence_o_da_valeria(db):
    db["vendas"] = {"S1": venda()}
    db["cards"] = [card("V1", VA, criado="2026-11-20"), card("J1", JP, criado="2026-10-01")]
    assert dg.apos_venda("S1")["deal_id"] == "J1"


def test_card_aberto_em_reposicao_de_quem_so_comprou_kit_e_o_que_move(db):
    # E17 (os 9 em "Cliente Ativo" que só compraram kit): o mesmo card vai para Kit enviado.
    db["vendas"] = {"S1": venda()}
    db["cards"] = [card("R1", RA, etapa="novo")]
    assert dg.apos_venda("S1") == {"acao": "entrou_movido", "deal_id": "R1"}
    assert db["updates"][0][1]["category"] == "atacado"


def test_sem_card_cria_em_kit_enviado(db):
    db["vendas"] = {"S1": venda()}
    db["lead"]["segmento"] = "atacado"
    r = dg.apos_venda("S1")
    assert r == {"acao": "entrou_criado", "deal_id": "NOVO"}
    assert db["criados"] == [("L1", "Empório X - Degustação", "atacado")]
    assert db["updates"] == []


@pytest.mark.parametrize("c", [
    card("x", JA, etapa="fechado_perdido"),
    card("x", JA, fechado="2026-11-01"),
    card("x", FRIOS),
    card("x", ARTHUR, etapa="morno"),
])
def test_card_fechado_ou_de_funil_fora_da_lista_nao_e_movido(db, c):
    db["vendas"] = {"S1": venda()}
    db["cards"] = [c]
    assert dg.apos_venda("S1")["acao"] == "entrou_criado"
    assert db["updates"] == []


def test_lead_sem_segmento_e_sem_card_entra_a_definir(db):
    db["vendas"] = {"S1": venda()}
    assert dg.apos_venda("S1")["acao"] == "entrou_criado"
    assert db["criados"][0][2] is None           # K8
    assert db["segmentos"] == []


def test_lead_de_exportacao_entra_a_definir_e_o_segmento_do_lead_nao_muda(db):
    db["vendas"] = {"S1": venda()}
    db["lead"]["segmento"] = "exportacao"
    db["cards"] = [card("A1", ARTHUR, etapa="morno")]
    assert dg.apos_venda("S1")["acao"] == "entrou_criado"
    assert db["criados"][0][2] is None
    assert db["segmentos"] == []
    assert db["updates"] == []                   # o card do Arthur não é tocado


def test_segmento_inferido_pelo_funil_e_gravado_no_lead_que_estava_vazio(db):
    db["vendas"] = {"S1": venda()}
    db["cards"] = [card("D1", JP)]
    dg.apos_venda("S1")
    assert db["segmentos"] == [("L1", "private_label")]


def test_segmento_ja_gravado_no_lead_nunca_e_sobrescrito(db):
    db["vendas"] = {"S1": venda()}
    db["lead"]["segmento"] = "atacado"
    db["cards"] = [card("D1", JP)]
    dg.apos_venda("S1")
    assert db["segmentos"] == []
    assert db["updates"][0][1]["category"] == "atacado"


def test_ramo_dos_botoes_decide_quando_nao_ha_segmento_nem_card(db):
    db["vendas"] = {"S1": venda()}
    db["ramo"] = "private_label"
    dg.apos_venda("S1")
    assert db["criados"][0][2] == "private_label"
    assert db["segmentos"] == [("L1", "private_label")]


def test_kit_de_quem_ja_e_cliente_nao_entra(db):
    db["vendas"] = {"S1": venda(), "S0": venda("S0", tipo="pedido", quando="2026-09-01T12:00:00+00:00")}
    db["cards"] = [card("R1", RA, etapa="novo")]
    assert dg.apos_venda("S1") == {"acao": "ja_cliente", "deal_id": None}
    assert nada_gravado(db)


def test_pedido_anterior_cancelado_nao_faz_cliente(db):
    db["vendas"] = {"S1": venda(), "S0": venda("S0", tipo="pedido", status="cancelada")}
    db["cards"] = [card("D1", JA)]
    assert dg.apos_venda("S1")["acao"] == "entrou_movido"


def test_venda_antiga_sem_tipo_segura_a_entrada(db):
    # Manual sem item: não se sabe se foi kit ou pedido. Espera a conferência (mesma cautela da K7).
    db["vendas"] = {"S1": venda(), "S0": venda("S0", tipo=None)}
    db["cards"] = [card("D1", JA)]
    assert dg.apos_venda("S1") == {"acao": "venda_sem_tipo", "deal_id": None}
    assert nada_gravado(db)


def test_kit_anterior_nao_faz_cliente(db):
    db["vendas"] = {"S1": venda(), "S0": venda("S0", tipo="kit", quando="2026-10-01T12:00:00+00:00")}
    db["cards"] = [card("D1", JA)]
    assert dg.apos_venda("S1")["acao"] == "entrou_movido"


@pytest.mark.parametrize("etapa", ["kit_enviado", "respondeu", "proposta_enviada", "em_atencao"])
def test_segundo_kit_com_card_aberto_na_degustacao_nao_mexe_em_nada(db, etapa):
    db["vendas"] = {"S1": venda(), "S0": venda("S0", tipo="kit")}
    db["cards"] = [card("G1", DEG, etapa=etapa), card("J1", JA)]
    assert dg.apos_venda("S1") == {"acao": "ja_na_degustacao", "deal_id": "G1"}
    assert nada_gravado(db)


def test_segundo_kit_com_card_da_degustacao_perdido_abre_ciclo_novo(db):
    db["vendas"] = {"S1": venda(), "S0": venda("S0", tipo="kit")}
    db["cards"] = [card("G1", DEG, etapa="fechado_perdido", fechado="2026-11-01")]
    assert dg.apos_venda("S1")["acao"] == "entrou_criado"


def test_venda_de_kit_cancelada_nao_entra(db):
    db["vendas"] = {"S1": venda(status="cancelada")}
    db["cards"] = [card("D1", JA)]
    assert dg.apos_venda("S1") == {"acao": "cancelada", "deal_id": None}
    assert nada_gravado(db)


def test_chamar_duas_vezes_para_o_mesmo_kit_nao_duplica(db):
    db["vendas"] = {"S1": venda()}
    db["cards"] = [card("D1", JA)]
    assert dg.apos_venda("S1")["acao"] == "entrou_movido"
    db["cards"] = [card("D1", DEG, etapa="kit_enviado")]
    db["updates"].clear()
    assert dg.apos_venda("S1")["acao"] == "ja_na_degustacao"
    assert nada_gravado(db)


# ── SAÍDA ────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("etapa", ["kit_enviado", "respondeu", "proposta_enviada", "em_atencao"])
def test_primeiro_pedido_sem_kit_fecha_como_ganho_e_abre_reposicao(db, etapa):
    db["vendas"] = {"S0": venda("S0", tipo="kit"),
                    "S2": venda("S2", tipo="pedido", value=1500.0,
                                quando="2026-12-20T12:00:00+00:00")}
    db["cards"] = [card("G1", DEG, etapa=etapa, categoria="private_label")]
    r = dg.apos_venda("S2")
    assert r == {"acao": "saiu", "deal_id": "G1"}
    (deal, campos), = db["updates"]
    assert deal == "G1"
    assert campos["stage_id"] == f"{DEG[:4]}:fechado_ganho"
    assert campos["value"] == 1500.0
    assert campos["closed_at"] == "2026-12-20T12:00:00+00:00"
    assert "pipeline_id" not in campos           # fecha DENTRO da Degustação
    assert db["vinculos"] == [("S2", "G1")]
    assert db["reposicao"] == [("L1", "G1")]


def test_pedido_de_quem_nao_esta_na_degustacao_nao_e_comigo(db):
    db["vendas"] = {"S2": venda("S2", tipo="pedido")}
    db["cards"] = [card("J1", JA)]
    assert dg.apos_venda("S2") == {"acao": "nada", "deal_id": None}
    assert nada_gravado(db)


def test_pedido_com_card_da_degustacao_ja_fechado_nao_e_comigo(db):
    db["vendas"] = {"S2": venda("S2", tipo="pedido")}
    db["cards"] = [card("G1", DEG, etapa="fechado_ganho", fechado="2026-12-01")]
    assert dg.apos_venda("S2")["acao"] == "nada"
    assert nada_gravado(db)


def test_kit_com_outro_produto_nao_e_saida(db):
    # E2: kit + café na mesma venda é venda de kit. Não fecha, não abre Reposição.
    db["vendas"] = {"S1": venda(tipo="kit")}
    db["cards"] = [card("G1", DEG, etapa="respondeu")]
    assert dg.apos_venda("S1")["acao"] == "ja_na_degustacao"
    assert db["reposicao"] == []


def test_pedido_cancelado_nao_e_saida(db):
    db["vendas"] = {"S2": venda("S2", tipo="pedido", status="cancelada")}
    db["cards"] = [card("G1", DEG)]
    assert dg.apos_venda("S2")["acao"] == "cancelada"
    assert nada_gravado(db)


def test_venda_sem_tipo_nao_e_entrada_nem_saida(db):
    db["vendas"] = {"S3": venda("S3", tipo=None)}
    db["cards"] = [card("G1", DEG)]
    assert dg.apos_venda("S3")["acao"] == "nada"
    assert nada_gravado(db)


# ── banco antigo, erro e contrato ────────────────────────────────────────────────────
def test_sem_o_funil_no_banco_nada_acontece(db):
    # O código sobe antes da migração: sem a etapa "Kit enviado" não se move card nenhum.
    db["funil_existe"] = False
    db["vendas"] = {"S1": venda()}
    db["cards"] = [card("D1", JA)]
    assert dg.apos_venda("S1") == {"acao": "funil_ausente", "deal_id": None}
    assert nada_gravado(db)


@pytest.mark.parametrize("sale_id", [None, "", "nao-existe"])
def test_venda_inexistente_e_erro_sem_excecao(db, sale_id):
    assert dg.apos_venda(sale_id) == {"acao": "erro", "deal_id": None}


def test_nunca_levanta(db, monkeypatch):
    def boom(_s):
        raise RuntimeError("banco fora")
    monkeypatch.setattr(dg, "_venda", boom)
    assert dg.apos_venda("S1") == {"acao": "erro", "deal_id": None}


def test_chaves_das_etapas_sao_o_contrato_com_a_cadencia():
    assert DEG == "28512569-84d4-4319-ac3d-d4eef6843027"
    assert dg.ETAPA_KIT_ENVIADO == "kit_enviado"
    assert dg.ETAPA_EM_ATENCAO == "em_atencao"
    assert dg.ETAPAS == ("kit_enviado", "respondeu", "proposta_enviada", "em_atencao",
                         "fechado_ganho", "fechado_perdido")


# ── troca de segmento à mão (contrato com a sessão do "lead bom", E17 e E25) ─────────
def test_trocar_segmento_de_quem_esta_na_degustacao_so_muda_o_card(db):
    db["cards"] = [card("G1", DEG, etapa="respondeu", categoria=None)]
    assert dg.ao_trocar_segmento("L1", "private_label") is True
    (deal, campos), = db["updates"]
    assert deal == "G1" and campos["category"] == "private_label"
    assert "pipeline_id" not in campos and "stage_id" not in campos   # fica na Degustação


def test_trocar_para_exportacao_deixa_o_card_a_definir(db):
    db["cards"] = [card("G1", DEG, categoria="atacado")]
    assert dg.ao_trocar_segmento("L1", "exportacao") is True
    assert db["updates"][0][1]["category"] is None


def test_trocar_segmento_de_quem_nao_esta_na_degustacao_devolve_false(db):
    db["cards"] = [card("J1", JA), card("G0", DEG, etapa="fechado_perdido", fechado="2026-11-01")]
    assert dg.ao_trocar_segmento("L1", "atacado") is False
    assert db["updates"] == []
