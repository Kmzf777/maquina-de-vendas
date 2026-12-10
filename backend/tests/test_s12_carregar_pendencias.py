"""S12: carga das pendências do aviso "João, leia" (decisões H5, H27 a H31 do Rafael, 07/12/2026).

Fica sob teste a DECISÃO do script (função pura `montar`): quem entra, em que tipo de tela, com
que contexto, sugestão e ordem; o que fica de fora; e que nada de contato do cliente vai para a
tabela. O script nunca rodou com `--aplicar`.
"""
import json

import pytest

from scripts import s12_carregar_pendencias as carga

JOAO = "1c3c78ed-0000-4000-8000-000000000001"
P_REP_AT = "79e35e6b-0000-4000-8000-0000000000aa"
P_REP_PL = "9c027143-0000-4000-8000-0000000000bb"
P_ATACADO = "9706a14a-0000-4000-8000-0000000000cc"
ST_CHAMADO = "st-chamado"
ST_PERDIDO = "st-perdido"
ST_NOVO = "st-novo"
AGORA = "2026-12-08T12:00:00+00:00"


def lead(id_, nome="José da Silva", **over):
    return {"id": id_, "name": nome, "segmento": None, "segmento_fonte": None, "opt_out": False,
            "last_customer_message_at": None, "phone": "5534999990000", **over}


def venda(id_, lead_id, valor=100.0, quando="2026-08-20T12:00:00+00:00", produto="Café Clássico 1kg",
          **over):
    return {"id": id_, "lead_id": lead_id, "value": valor, "sold_at": quando, "product": produto,
            "notes": None, "origin": "bling", "tipo": "pedido", "status": "registrada", **over}


def card(id_, lead_id, pipeline=P_REP_AT, etapa=ST_CHAMADO, closed_at=None, **over):
    return {"id": id_, "lead_id": lead_id, "pipeline_id": pipeline, "stage_id": etapa,
            "closed_at": closed_at, "lost_reason": None, "lost_reason_code": None,
            "created_at": "2026-07-01T00:00:00+00:00", **over}


def dados(**over):
    base = {
        "vendedor_id": JOAO,
        "leads": [],
        "vendas": [],
        "itens_praca": [],
        "cards": [],
        "funis": [
            {"id": P_REP_AT, "name": "João - Reposição Atacado"},
            {"id": P_REP_PL, "name": "João - Reposição Private Label"},
            {"id": P_ATACADO, "name": "João - Atacado"},
        ],
        "etapas": [
            {"id": ST_CHAMADO, "key": "chamado_reposicao"},
            {"id": ST_PERDIDO, "key": "fechado_perdido"},
            {"id": ST_NOVO, "key": "novo"},
        ],
    }
    base.update(over)
    return base


def entrada(**over):
    base = {"segmento": [], "marca_propria": [], "confirma_optout": [], "vendas": [],
            "ja_chamado": [], "mesma_pessoa": []}
    base.update(over)
    return base


def montar(d, e=None):
    return carga.montar(d, e or entrada(), lote="s12-teste", agora=AGORA)


def por_tipo(r, tipo):
    return [p for p in r["pendencias"] if p["tipo"] == tipo]


# ── segmento ─────────────────────────────────────────────────────────────────────────
def test_praca_da_moca_pelo_produto_e_pelo_item_entra_com_palpite_private_label():
    d = dados(
        leads=[lead("aaaa0001-x", segmento="atacado", segmento_fonte="automatico"), lead("bbbb0002-x")],
        vendas=[venda("v1", "aaaa0001-x", produto="Café Especial Praça da Moça Suave 1kg +4 itens", valor=10759),
                venda("v2", "bbbb0002-x", produto="Pedido 123")],
        itens_praca=[{"sale_id": "v2", "descricao": "Café Especial Praça da Moça Microlote"}],
    )
    seg = por_tipo(montar(d), "segmento")
    assert sorted(p["lead_id"] for p in seg) == ["aaaa0001-x", "bbbb0002-x"]
    a = next(p for p in seg if p["lead_id"] == "aaaa0001-x")
    assert a["alvo_id"] == "aaaa0001-x"
    assert a["contexto"]["sugestao"] == "private_label"
    assert a["contexto"]["segmento_na_carga"] == "atacado"
    assert a["valor_ordem"] == 10759


def test_lista_h4_por_id_curto_com_a_sugestao_da_s5():
    d = dados(leads=[lead("ae28b6e0-1111"), lead("dcd85bbe-2222")],
              vendas=[venda("v1", "ae28b6e0-1111", valor=20000)])
    e = entrada(segmento=[{"lead": "ae28b6e0", "sugestao": "Atacado"},
                          {"lead": "dcd85bbe", "sugestao": "Private Label"}])
    seg = {p["lead_id"]: p for p in por_tipo(montar(d, e), "segmento")}
    assert seg["ae28b6e0-1111"]["contexto"]["sugestao"] == "atacado"
    assert seg["dcd85bbe-2222"]["contexto"]["sugestao"] == "private_label"
    assert seg["ae28b6e0-1111"]["contexto"]["segmento_na_carga"] is None


def test_segmento_diferente_do_funil_de_reposicao_entra_com_o_segmento_do_funil():
    d = dados(
        leads=[lead("cccc0003-x", segmento="private_label"), lead("dddd0004-x", segmento="private_label")],
        vendas=[venda("v1", "cccc0003-x"), venda("v2", "dddd0004-x")],
        cards=[card("c1", "cccc0003-x", P_REP_AT),
               card("c2", "dddd0004-x", P_REP_AT), card("c3", "dddd0004-x", P_REP_PL)],
    )
    seg = por_tipo(montar(d), "segmento")
    # Só o que tem card numa Reposição só, de outro segmento; nas duas, não há palpite claro.
    assert [p["lead_id"] for p in seg] == ["cccc0003-x"]
    assert seg[0]["contexto"]["sugestao"] == "atacado"


def test_diferente_do_funil_so_conta_comprador_desde_julho():
    d = dados(leads=[lead("cccc0003-x", segmento="private_label")],
              vendas=[venda("v1", "cccc0003-x", quando="2026-05-01T00:00:00+00:00")],
              cards=[card("c1", "cccc0003-x", P_REP_AT)])
    assert por_tipo(montar(d), "segmento") == []


def test_marca_propria_entra_com_palpite_private_label():
    d = dados(leads=[lead("19477d0e-aaaa", segmento="atacado", segmento_fonte="automatico")])
    seg = por_tipo(montar(d, entrada(marca_propria=["19477d0e"])), "segmento")
    assert seg[0]["contexto"]["sugestao"] == "private_label"


def test_um_cliente_em_varias_listas_vira_uma_tela_so():
    d = dados(leads=[lead("dcd85bbe-2222")],
              vendas=[venda("v1", "dcd85bbe-2222", produto="Praça da Moça Suave")])
    e = entrada(segmento=[{"lead": "dcd85bbe", "sugestao": "Private Label"}], marca_propria=["dcd85bbe"])
    assert len(por_tipo(montar(d, e), "segmento")) == 1


def test_segmento_ja_manual_nao_entra():
    d = dados(leads=[lead("dcd85bbe-2222", segmento="atacado", segmento_fonte="manual")],
              vendas=[venda("v1", "dcd85bbe-2222", produto="Praça da Moça")])
    assert por_tipo(montar(d), "segmento") == []


# ── pediu para parar ─────────────────────────────────────────────────────────────────
def test_confirma_optout_so_quem_esta_bloqueado():
    d = dados(leads=[lead("23a433fe-1", opt_out=True), lead("99999999-2", opt_out=False)])
    r = montar(d, entrada(confirma_optout=["23a433fe", "99999999"]))
    assert [p["lead_id"] for p in por_tipo(r, "confirma_optout")] == ["23a433fe-1"]


# ── venda ────────────────────────────────────────────────────────────────────────────
def test_venda_sem_tipo_desde_julho_entra_e_kit_no_texto_vira_palpite():
    d = dados(leads=[lead("L1")], vendas=[
        venda("s1", "L1", tipo=None, origin="manual", produto="Kit Deg.", valor=60),
        venda("s2", "L1", tipo=None, origin="manual", produto="Café Especial", valor=564),
        venda("s3", "L1", tipo=None, origin="manual", status="cancelada"),
        venda("s4", "L1", tipo="pedido", origin="manual"),
        venda("s5", "L1", tipo=None, origin="manual", quando="2026-06-10T00:00:00+00:00"),
    ])
    vendas = {p["alvo_id"]: p for p in por_tipo(montar(d), "venda")}
    assert sorted(vendas) == ["s1", "s2"]
    assert vendas["s1"]["contexto"]["sugestao"] == "kit"
    assert vendas["s2"]["contexto"]["sugestao"] is None
    assert vendas["s1"]["lead_id"] == "L1"


def test_vendas_da_entrada_entram_mesmo_antes_de_julho_e_as_sem_par_no_bling_dizem_isso():
    d = dados(leads=[lead("L1")], vendas=[
        venda("829056c6-aaaa", "L1", tipo=None, origin="manual", quando="2026-06-17T00:00:00+00:00", produto="Kit Degustação"),
        venda("ee7ef39c-bbbb", "L1", tipo=None, origin="manual", quando="2026-06-10T00:00:00+00:00"),
    ])
    e = entrada(vendas=[{"venda": "829056c6", "sem_par_no_bling": False},
                        {"venda": "ee7ef39c-bbbb", "sem_par_no_bling": True}])
    vendas = {p["alvo_id"]: p for p in por_tipo(montar(d, e), "venda")}
    assert sorted(vendas) == ["829056c6-aaaa", "ee7ef39c-bbbb"]
    assert any("Bling" in l for l in vendas["ee7ef39c-bbbb"]["contexto"]["linhas"])
    assert not any("Bling" in l for l in vendas["829056c6-aaaa"]["contexto"]["linhas"])


def test_venda_da_entrada_que_ja_tem_tipo_nao_entra():
    d = dados(leads=[lead("L1")], vendas=[venda("31e03c8d-x", "L1", tipo="kit")])
    assert por_tipo(montar(d, entrada(vendas=[{"venda": "31e03c8d"}])), "venda") == []


# ── já chamado ───────────────────────────────────────────────────────────────────────
def test_ja_chamado_uma_tela_por_pessoa_preferindo_o_card_aberto():
    d = dados(leads=[lead("893dc806-x", last_customer_message_at="2026-11-09T12:00:00+00:00")], cards=[
        card("8471a9fb-1", "893dc806-x", closed_at="2026-06-25T00:00:00+00:00"),
        card("cf073180-2", "893dc806-x"),
    ])
    r = montar(d, entrada(ja_chamado=["8471a9fb", "cf073180"]))
    jc = por_tipo(r, "ja_chamado")
    assert [p["alvo_id"] for p in jc] == ["cf073180-2"]
    assert any("09/11" in l for l in jc[0]["contexto"]["linhas"])


def test_ja_chamado_que_saiu_da_etapa_nao_entra():
    d = dados(leads=[lead("L1")], cards=[card("e3854662-1", "L1", etapa=ST_NOVO)])
    assert por_tipo(montar(d, entrada(ja_chamado=["e3854662"])), "ja_chamado") == []


# ── mesma pessoa ─────────────────────────────────────────────────────────────────────
def test_mesma_pessoa_mostra_os_dois_cadastros_e_o_alvo_e_o_repetido():
    d = dados(
        leads=[lead("04accd75-a", "Wolmy Souza"), lead("fa3dff70-b", "Wolmy")],
        vendas=[venda("v1", "fa3dff70-b", valor=141.81), venda("v2", "fa3dff70-b", valor=247.27)],
    )
    mp = por_tipo(montar(d, entrada(mesma_pessoa=[["04accd75", "fa3dff70"]])), "mesma_pessoa")
    assert len(mp) == 1
    assert mp[0]["lead_id"] == "04accd75-a"
    assert mp[0]["alvo_id"] == "fa3dff70-b"
    assert mp[0]["outro_lead_id"] == "fa3dff70-b"
    assert mp[0]["contexto"]["outro"]["primeiro_nome"] == "Wolmy"
    assert any("2 vendas" in l for l in mp[0]["contexto"]["outro"]["linhas"])


def test_mesma_pessoa_com_cadastro_que_ja_nao_existe_nao_entra():
    d = dados(leads=[lead("04accd75-a")])
    r = montar(d, entrada(mesma_pessoa=[["04accd75", "fa3dff70"]]))
    assert por_tipo(r, "mesma_pessoa") == []
    assert any("fa3dff70" in a for a in r["avisos"])


# ── motivo da perda ──────────────────────────────────────────────────────────────────
def test_perdido_sem_motivo_entra_com_motivo_nao():
    d = dados(leads=[lead("L1")], cards=[
        card("d1", "L1", P_ATACADO, ST_PERDIDO, closed_at="2026-10-01T00:00:00+00:00"),
        card("d2", "L1", P_ATACADO, ST_PERDIDO, closed_at="2026-10-01T00:00:00+00:00", lost_reason_code="frete"),
    ])
    mp = por_tipo(montar(d), "motivo_perda")
    assert [p["alvo_id"] for p in mp] == ["d1"]
    assert any("João - Atacado" in l for l in mp[0]["contexto"]["linhas"])


# ── regras gerais ────────────────────────────────────────────────────────────────────
def test_cada_linha_tem_dono_lote_e_nasce_aberta_e_nada_repete_tipo_e_alvo():
    d = dados(leads=[lead("dcd85bbe-2222", opt_out=True)],
              vendas=[venda("v1", "dcd85bbe-2222", produto="Praça da Moça", tipo=None, origin="manual")])
    r = montar(d, entrada(confirma_optout=["dcd85bbe"]))
    assert r["pendencias"]
    chaves = [(p["tipo"], p["alvo_id"]) for p in r["pendencias"]]
    assert len(chaves) == len(set(chaves))
    for p in r["pendencias"]:
        assert p["vendedor_id"] == JOAO and p["lote"] == "s12-teste" and p["estado"] == "aberta"


def test_so_primeiro_nome_e_nenhum_contato_vai_para_a_tabela():
    d = dados(leads=[lead("dcd85bbe-2222", "Bruna Ferreira Costa")],
              vendas=[venda("v1", "dcd85bbe-2222", produto="Praça da Moça")])
    texto = json.dumps(montar(d)["pendencias"], ensure_ascii=False)
    assert "Bruna" in texto
    assert "Ferreira" not in texto and "Costa" not in texto
    assert "5534999990000" not in texto


def test_id_curto_ambiguo_ou_inexistente_vira_aviso_e_nao_entra():
    d = dados(leads=[lead("abcd1234-1"), lead("abcd1234-2")])
    r = montar(d, entrada(marca_propria=["abcd1234", "00000000"]))
    assert por_tipo(r, "segmento") == []
    assert len(r["avisos"]) == 2


def test_contagem_por_tipo_no_resumo():
    d = dados(leads=[lead("L1")], vendas=[venda("s1", "L1", tipo=None, origin="manual")])
    assert montar(d)["contagem"] == {"venda": 1}


def test_vendedor_unico_que_recebe_atacado():
    vs = [{"id": JOAO, "ativo": True, "atende_no_crm": True, "segmentos": ["atacado", "private_label"]},
          {"id": "arthur", "ativo": True, "atende_no_crm": False, "segmentos": ["exportacao"]}]
    assert carga.escolher_vendedor(vs) == JOAO
    with pytest.raises(SystemExit):
        carga.escolher_vendedor(vs + [{"id": "x", "ativo": True, "atende_no_crm": True, "segmentos": ["atacado"]}])
