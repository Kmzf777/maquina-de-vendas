"""S4 — Valéria de botões: brinde conta como private label (A2, R4, E23).

Decisões do Rafael (DECISOES.md):
  N20 / P6 / R4. regra comercial: sem logo, tabela de atacado e mínimo de R$ 500; com a
      logo de quem presenteia, regras do private label (lote de 100); pode ser no CPF;
  A2. nos relatórios e no funil, brinde conta como private label, sem segmento próprio;
  E23 (05/12/2026). tela nova "com a sua logo ou embalagem Canastra?"; com logo segue as
      telas do private label; sem logo mostra preço de atacado e mínimo; nos dois casos
      gravado como private label, marcado "brinde", card em "João - Private Label".
"""
from __future__ import annotations

import pytest

from app.button_flow import valeria_arvore as arvore
from app.button_flow import valeria_politica as politica
from app.button_flow import valeria_registry as reg
from app.button_flow import valeria_resumo as resumo_lead
from app.button_flow import valeria_runner as runner

from tests.test_crm_f2_botoes_2026_11_30 import v1  # noqa: F401 — fixture
from tests.test_valeria_encerramento_2026_09_30 import turno  # noqa: F401 — fixture

TELAS_DO_BRINDE = ("B0", "B0b", "B1", "B2", "B3")


@pytest.fixture
def dez(monkeypatch):
    monkeypatch.setenv(arvore.CHAVE_ENV, "on")
    return arvore.nos()


def _r(*pares):
    return [{"no": no, "id": bid, "rotulo": bid} for no, bid in pares]


# ── Estrutura ───────────────────────────────────────────────────────────────
def test_menu_leva_o_brinde_a_tela_da_logo(dez):
    assert {b.id: b.destino for b in dez["N0"].botoes}["brinde"] == "B0"
    b0 = dez["B0"]
    assert {b.id: b.destino for b in b0.botoes} == {
        "com_logo": "P2", "canastra": "B1", "nao_sei": "B0b"}
    assert "logo" in b0.corpo and "CPF" in b0.corpo and "CNPJ" in b0.corpo


def test_ainda_nao_sei_mostra_os_dois_jeitos_com_numeros_da_politica(dez):
    b0b = dez["B0b"]
    assert {b.id: b.destino for b in b0b.botoes} == {
        "com_logo": "P2", "canastra": "B1", "falar_joao": "T_HANDOFF_PL"}
    assert all(m in b0b.corpo for m in ("{faixa_pl}", "{lote_pl}", "{preco}", "{minimo}"))
    texto = runner._resolver(b0b.corpo, {
        **politica.contexto(), "quando": "", "preco": "R$ 28,70",
        "faixa_pl": "a partir de R$ 26,70 o pacote de 250 g"})
    assert "R$ 26,70" in texto and "100 unidades" in texto
    assert "R$ 28,70" in texto and "R$ 500" in texto and "{" not in texto


def test_todas_as_telas_do_brinde_sao_private_label_nos_dados(dez):
    for no in TELAS_DO_BRINDE:
        assert dez[no].ramo == "private_label", no
        assert arvore.NOS_TODOS[no].ramo == "private_label", no
    assert all(b.destino != "NC" for n in TELAS_DO_BRINDE for b in dez[n].botoes)
    assert {b.id: b.destino for b in dez["B3"].botoes}["sim"] == "T_HANDOFF_PL"
    assert reg.HANDOFF_DO_RAMO[dez["B3"].ramo] == "T_HANDOFF_PL"


def test_sem_logo_o_preco_e_o_do_atacado(dez):
    # O ramo é private label, mas o preço mostrado é o da tabela de atacado (N20).
    assert arvore.SETOR_DO_PRECO["B3"] == "atacado"
    assert arvore.SETOR_DO_PRECO["B0b"] == "atacado"
    b3 = dez["B3"]
    assert all(m in b3.corpo for m in ("{preco}", "{minimo}", "{frete}"))
    assert "B3" in arvore.NOS_DE_OFERTA and "B3" in arvore.NOS_COM_PRECO


@pytest.mark.parametrize("no,estado,esperado", [
    ("B0", {"ramo": "private_label"}, "B3"),
    ("B0b", {"ramo": "private_label"}, "B3"),
    ("B1", {"ramo": "private_label"}, "B3"),
    ("B2", {"ramo": "private_label",
            "respostas": [{"no": "B0", "id": "canastra"}, {"no": "B1", "id": "ate50"}]}, "B3"),
    # Brinde com logo já está nas telas do private label: a oferta dele é a P4.
    ("P2", {"ramo": "private_label", "respostas": [{"no": "B0", "id": "com_logo"}]}, "P4"),
    ("P3", {"ramo": "private_label",
            "respostas": [{"no": "B0", "id": "nao_sei"}, {"no": "B0b", "id": "com_logo"},
                          {"no": "P2", "id": "ate100"}]}, "P4"),
])
def test_quem_pede_gente_no_brinde_ve_o_preco_do_caminho_dele(no, estado, esperado):
    assert arvore.tela_de_preco(no, estado) == esperado


# ── Regra de qualificado e resumo ───────────────────────────────────────────
def test_brinde_sem_logo_qualifica_sem_cnpj():
    r = _r(("B0", "canastra"), ("B1", "ate200"), ("B2", "mes"), ("B3", "sim"))
    assert resumo_lead.e_brinde(r) is True
    assert resumo_lead.qualifica(r) is True
    c = resumo_lead.criterios(r)
    assert c["cnpj_ou_mei"] is None and c["tipo_negocio"].startswith("brinde")
    assert resumo_lead.qualifica(_r(("B0", "canastra"), ("B1", "ate200"),
                                    ("B2", "sem_data"), ("B3", "sim"))) is False


def test_brinde_com_logo_qualifica_pela_regra_do_private_label():
    r = _r(("B0", "com_logo"), ("P2", "ate500"), ("P3", "dias30"), ("P4", "sim"))
    assert resumo_lead.e_brinde(r) is True
    assert resumo_lead.qualifica(r) is True
    assert resumo_lead.criterios(r) == {
        "tipo_negocio": "brinde com a logo do cliente", "pedido_500": True,
        "preco_ok": True, "prazo": "dias30", "cnpj_ou_mei": None}
    sem_prazo = _r(("B0", "com_logo"), ("P2", "ate500"), ("P3", "sem_data"), ("P4", "sim"))
    assert resumo_lead.qualifica(sem_prazo) is False
    # Passou pelo "ainda não sei" e escolheu a logo: vale a última escolha.
    assert resumo_lead.qualifica(_r(("B0", "nao_sei"), ("B0b", "com_logo"), ("P2", "ate100"),
                                    ("P3", "meses23"), ("P4b", "sim"))) is True


def test_private_label_comum_nao_vira_brinde():
    pl = _r(("P1", "tenho_marca"), ("P2", "ate500"), ("P3", "dias30"), ("P4", "sim"))
    assert resumo_lead.e_brinde(pl) is False
    assert "brinde" not in resumo_lead.estados(pl, None)
    assert "BRINDE" not in resumo_lead.resumo(pl, [], "private_label")


def test_estados_e_resumo_marcam_o_brinde():
    r = _r(("B0", "canastra"), ("B1", "ate50"), ("B2", "dias15"), ("B3", "sim"))
    assert resumo_lead.estados(r, None)["brinde"] is True
    texto = resumo_lead.resumo(r, [], "private_label")
    assert "BRINDE" in texto and "embalagem" in texto.lower()
    assert "Ramo: marca própria" in texto


# ── Conversa inteira ────────────────────────────────────────────────────────
@pytest.mark.asyncio
async def test_brinde_sem_logo_chega_ao_joao_como_private_label_marcado(v1, monkeypatch):  # noqa: F811
    monkeypatch.setenv(arvore.CHAVE_ENV, "on")
    t = v1
    estado = await t("Pra brinde", payload="brinde", no="N0")
    assert estado["node"] == "B0" and estado["ramo"] == "private_label"
    estado = await t("Embalagem Canastra", payload="canastra")
    assert estado["node"] == "B1"
    await t("50 a 200", payload="ate200")
    estado = await t("Próximos 15 dias", payload="dias15")
    assert estado["node"] == "B3"
    estado = await t("Sim, quero falar", payload="sim")
    assert estado["node"] == "T_HANDOFF_PL"
    assert t.chamadas[-1]["ramo"] == "private_label"
    assert t.estados[-1]["qualificado"] is True and t.estados[-1]["brinde"] is True
    assert "BRINDE" in t.chamadas[-1]["resumo"]
    assert arvore.TAG_BRINDE in t.registro["efeitos"][-1].tags


@pytest.mark.asyncio
async def test_brinde_com_logo_segue_as_telas_do_private_label(v1, monkeypatch):  # noqa: F811
    monkeypatch.setenv(arvore.CHAVE_ENV, "on")
    t = v1
    await t("Pra brinde", payload="brinde", no="N0")
    estado = await t("Com a minha logo", payload="com_logo")
    assert estado["node"] == "P2" and estado["ramo"] == "private_label"
    await t("100 a 500", payload="ate500")
    estado = await t("Próximos 30 dias", payload="dias30")
    assert estado["node"] == "P4"
    estado = await t("Sim, quero falar", payload="sim")
    assert estado["node"] == "T_HANDOFF_PL"
    assert t.chamadas[-1]["ramo"] == "private_label"
    assert t.estados[-1]["brinde"] is True and t.estados[-1]["qualificado"] is True
    assert "com a logo" in t.chamadas[-1]["resumo"]
    assert arvore.TAG_BRINDE in t.registro["efeitos"][-1].tags


@pytest.mark.asyncio
async def test_private_label_comum_nao_ganha_a_marca_de_brinde(v1, monkeypatch):  # noqa: F811
    monkeypatch.setenv(arvore.CHAVE_ENV, "on")
    t = v1
    await t("Com a minha marca", payload="marca", no="N0")
    await t("Já tenho a marca", payload="tenho_marca")
    await t("100 a 500", payload="ate500")
    await t("Próximos 30 dias", payload="dias30")
    estado = await t("Sim, quero falar", payload="sim")
    assert estado["node"] == "T_HANDOFF_PL"
    assert "brinde" not in t.estados[-1]
    assert arvore.TAG_BRINDE not in t.registro["efeitos"][-1].tags
