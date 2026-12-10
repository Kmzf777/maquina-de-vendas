"""O que conta como KIT DE DEGUSTAÇÃO (P6 / Task 6.3, refeito pela decisão KIT de 04/12/2026).

Decisão do Rafael: kit é identificado SÓ pelo id do produto no Bling. Descrição não decide.
Eram quatro ids (04/12/2026); em 06/12/2026 ele incluiu o "Kit degustação personalizado"
(`16719862354`, conta `secundaria`). Ficam de fora por escolha dele: `16536419853` e `9256328993`
(sem venda desde julho).
"""
import pytest

from app.follow_up import kit as K

PERSONALIZADO = 16719862354
OS_CINCO = [16637692216, 16658150270, 16697411791, 16701798396, PERSONALIZADO]
OS_QUATRO = OS_CINCO   # nome antigo, usado abaixo
FORA_POR_DECISAO = [16536419853, 9256328993]


def test_skus_de_kit_das_duas_contas_bling():
    assert K.SKUS_KIT["default"] == frozenset({16637692216, 16658150270})
    assert K.SKUS_KIT["secundaria"] == frozenset({16697411791, 16701798396, PERSONALIZADO})
    assert K.SKUS_KIT_TODOS == frozenset(OS_QUATRO)


@pytest.mark.parametrize("sku", OS_QUATRO)
def test_sku_de_kit_e_kit_mesmo_com_descricao_qualquer(sku):
    assert K.item_e_kit({"bling_product_id": sku, "descricao": "Pedido 123"})
    assert K.venda_e_kit([{"bling_product_id": sku, "descricao": "Pedido 123"}])


def test_sku_em_texto_tambem_casa():
    assert K.venda_e_kit([{"bling_product_id": "16637692216", "descricao": None}])


@pytest.mark.parametrize("sku", FORA_POR_DECISAO)
def test_os_dois_ids_antigos_nao_sao_kit(sku):
    assert not K.venda_e_kit([{"bling_product_id": sku, "descricao": "KIT DEGUSTAÇÃO"}])


@pytest.mark.parametrize("descricao", [
    "Kit Degustação", "KIT DEGUSTAÇÃO 1°", "kit degustacao", "Kit  Degustação 2",
    "Meu KIT degust. especial",
    "Kit Café Filtrado Drip Coffee Canastra Suave 30un", "Café Clássico Moído 250g", "", None,
])
@pytest.mark.parametrize("sku", [0, None, "", 123])
def test_descricao_nao_decide(descricao, sku):
    assert not K.item_e_kit({"bling_product_id": sku, "descricao": descricao})
    assert not K.venda_e_kit([{"bling_product_id": sku, "descricao": descricao}])


def test_venda_com_kit_e_outro_produto_e_venda_de_kit():
    # E2 (05/12/2026), palavras do Rafael: "qualquer venda que tenha um kit degustação".
    assert K.venda_e_kit([{"bling_product_id": 1, "descricao": "Café Clássico"},
                          {"bling_product_id": 16637692216, "descricao": "KIT DEGUSTAÇÃO"}])
    assert K.venda_e_kit([{"bling_product_id": None, "descricao": "frete"},
                          {"bling_product_id": "16701798396"}])


def test_so_existe_uma_pergunta_sobre_kit():
    # A regra "venda SÓ de kit" (05/12 de manhã) foi trocada pela E2: não pode sobrar no módulo.
    assert not hasattr(K, "venda_so_de_kit")


def test_venda_sem_itens_nao_e_kit():
    for vazio in ([], None):
        assert not K.venda_e_kit(vazio)


def test_a_lista_do_seletor_de_produtos_do_crm_e_a_mesma():
    # O seletor de produtos (frontend/src/components/sales/kits.ts) põe os kits em destaque e no
    # topo (decisão E4, 05/12/2026). A lista de ids de lá tem de ser a daqui: uma fonte só.
    import re
    from pathlib import Path
    texto = (Path(__file__).resolve().parents[2] / "frontend" / "src" / "components" / "sales"
             / "kits.ts").read_text(encoding="utf-8")
    bloco = re.search(r"IDS_KIT_DEGUSTACAO[^=]*=\s*new Set(?:<number>)?\(\[(.*?)\]\)", texto, re.S)
    assert bloco, "IDS_KIT_DEGUSTACAO não encontrado em kits.ts"
    assert {int(n) for n in re.findall(r"\b\d{9,}\b", bloco.group(1))} == set(K.SKUS_KIT_TODOS)


def test_kit_personalizado_e_kit_desde_06_12():
    # Decisão do Rafael em 06/12/2026 ("2 A"): o personalizado entra na lista.
    assert K.item_e_kit({"bling_product_id": PERSONALIZADO, "descricao": "qualquer"})
    assert K.venda_e_kit([{"bling_product_id": 1}, {"bling_product_id": str(PERSONALIZADO)}])
    assert len(K.SKUS_KIT_TODOS) == 5
