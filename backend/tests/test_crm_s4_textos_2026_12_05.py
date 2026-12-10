"""S4 — Valéria de botões: textos da árvore nova e dos lembretes contra a política v3.

Fonte: `Canastra-Content-Creator/produtos/POLITICA-B2B.md` (versão 3) e DECISOES.md:
  E23. tela de preço do atacado com 250 g, 500 g e 1 kg; Clássico com "notas amadeiradas
       e caramelizadas";
  N18. o mínimo de R$ 500 é do PRIMEIRO pedido;
  J1.  a Valéria não pergunta CNPJ no private label (nem no brinde);
  N33. a Valéria não oferece kit degustação nem amostra;
  R21. Canela só 250 g e 500 g, moído (nenhuma tela promete outro tamanho);
  21.  humano a um toque: o lembrete só manda escrever "atendente" quando isso funciona.

Os nomes de produto do catálogo abaixo são os de produção em 05/12/2026 (consulta só
leitura em `products`, setores Atacado e Private Label).
"""
from __future__ import annotations

import pytest

from app.button_flow import valeria_arvore as arvore
from app.button_flow import valeria_engine as motor
from app.button_flow import valeria_parados as parados
from app.button_flow import valeria_politica as politica
from app.button_flow import valeria_registry as reg
from app.button_flow import valeria_runner as runner

CATALOGO = [
    {"sector": "Atacado", "name": "Canastra Canela — Moído 250g", "price_formatted": "R$ 28,70"},
    {"sector": "Atacado", "name": "Canastra Clássico — Em Grãos 1kg", "price_formatted": "R$ 97,70"},
    {"sector": "Atacado", "name": "Canastra Clássico — Em Grãos 250g", "price_formatted": "R$ 31,70"},
    {"sector": "Atacado", "name": "Canastra Clássico — Em Grãos 500g", "price_formatted": "R$ 54,70"},
    {"sector": "Atacado", "name": "Canastra Clássico — Moído 250g", "price_formatted": "R$ 28,70"},
    {"sector": "Atacado", "name": "Canastra Clássico — Moído 500g", "price_formatted": "R$ 52,70"},
    {"sector": "Atacado", "name": "Canastra Suave — Em Grãos 1kg", "price_formatted": "R$ 97,70"},
    {"sector": "Atacado", "name": "Cápsula Canastra Clássico — Display 10 cápsulas", "price_formatted": "R$ 22,90"},
    {"sector": "Atacado", "name": "Granel Canastra Clássico — 2kg em grãos", "price_formatted": "R$ 169,70"},
    {"sector": "Private Label", "name": "Café Canastra 250g — c/ embalagem Canastra", "price_formatted": "R$ 26,70"},
    {"sector": "Private Label", "name": "Café Canastra 250g — embalagem do cliente", "price_formatted": "R$ 25,70"},
    {"sector": "Private Label", "name": "Café Canastra 500g — c/ embalagem Canastra", "price_formatted": "R$ 48,70"},
    {"sector": "Private Label", "name": "Microlote 250g — embalagem do cliente", "price_formatted": "R$ 27,70"},
]


@pytest.fixture
def dez(monkeypatch):
    monkeypatch.setenv(arvore.CHAVE_ENV, "on")
    monkeypatch.setattr(politica, "horario_do_vendedor", lambda *a, **k: None)
    return arvore.nos()


@pytest.fixture
def catalogo(monkeypatch):
    monkeypatch.setattr("app.agent.catalog._fetch_active_products", lambda: list(CATALOGO))


def _tela(dez, no_id: str) -> str:
    no = dez[no_id]
    return runner._resolver(no.corpo, runner._contexto_de_envio(no, motor.Decisao(proximo_no=no_id)))


# ── Tela de preço do atacado: três preços (E23) ─────────────────────────────
@pytest.mark.parametrize("no_id", ["NP", "NH"])
def test_tela_de_preco_mostra_250g_500g_e_1kg(dez, catalogo, no_id):
    texto = _tela(dez, no_id)
    assert "250 g: a partir de R$ 28,70" in texto
    assert "500 g: a partir de R$ 52,70" in texto
    assert "1 kg: R$ 97,70" in texto
    assert "gira em torno de" in texto          # qualificador obrigatório de preço
    assert "{" not in texto


@pytest.mark.parametrize("no_id", ["NP", "NH"])
def test_preco_que_o_catalogo_nao_tem_some_com_a_linha(dez, monkeypatch, no_id):
    sem_1kg = [p for p in CATALOGO if "1kg" not in p["name"]]
    monkeypatch.setattr("app.agent.catalog._fetch_active_products", lambda: sem_1kg)
    texto = _tela(dez, no_id)
    assert "250 g:" in texto and "500 g:" in texto and "1 kg" not in texto and "{" not in texto


def test_sem_catalogo_a_tela_de_preco_nao_deixa_frase_pendurada(dez, monkeypatch):
    def _fora():
        raise RuntimeError("catálogo fora")
    monkeypatch.setattr("app.agent.catalog._fetch_active_products", _fora)
    for no_id in ("NP", "NH"):
        texto = _tela(dez, no_id)
        assert "{" not in texto and "gira em torno de" not in texto and "R$ 500" in texto


# ── Mínimo é do primeiro pedido (N18) ───────────────────────────────────────
@pytest.mark.parametrize("no_id", ["NP", "NH", "B3", "B0b"])
def test_minimo_e_dito_como_do_primeiro_pedido(dez, catalogo, no_id):
    texto = _tela(dez, no_id)
    assert "R$ 500" in texto and "primeiro pedido" in texto
    assert "pedido mínimo é de" not in texto


# ── Descrição do Clássico (E23, ficha do João) ──────────────────────────────
@pytest.mark.parametrize("no_id", ["N5", "B3"])
def test_classico_tem_a_descricao_da_ficha(dez, no_id):
    assert "notas amadeiradas e caramelizadas" in dez[no_id].corpo
    assert "caramelo e chocolate" not in dez[no_id].corpo
    assert "84 pontos" in dez[no_id].corpo


def test_sem_a_chave_a_tela_de_producao_nao_muda(monkeypatch):
    monkeypatch.delenv(arvore.CHAVE_ENV, raising=False)
    assert arvore.nos() is reg.NOS


# ── Private label: preço da política, sem CNPJ (decisão 17, J1) ─────────────
def test_private_label_cita_o_preco_com_a_embalagem_e_a_logo(dez, catalogo):
    # POLITICA-B2B.md §3: "a partir de R$ 26,70 o pacote de 250 g, já com embalagem e a
    # sua logo, em lote mínimo de 100 unidades". R$ 25,70 é com a embalagem do cliente.
    assert runner.faixa_pl_do_catalogo() == (
        "a partir de R$ 26,70 o pacote de 250 g, já com embalagem e a sua logo")
    for no_id in ("P4", "P4b"):
        texto = _tela(dez, no_id)
        assert "a partir de R$ 26,70" in texto and "lote mínimo de 100 unidades" in texto
        assert "25,70" not in texto and "{" not in texto


def test_ninguem_pergunta_cnpj_no_private_label_nem_no_brinde(dez):
    for no in dez.values():
        if no.ramo != "private_label":
            continue
        assert all(b.destino != "NC" for b in no.botoes), no.id
        assert not {b.id for b in no.botoes} & {"cnpj", "mei", "sem_cnpj"}, no.id
        assert "CNPJ?" not in no.corpo and "tem CNPJ" not in no.corpo, no.id


# ── O que nenhuma tela diz (política §6) ────────────────────────────────────
_PROIBIDO = ("kit", "amostra", "degusta", "frete grátis", "válido até", "melhor preço",
             "R$ 300", "30 a 45", "Bourbon", "Mundo Novo", "Catuaí", "Medeiros",
             "em instantes")


def test_nenhuma_tela_da_arvore_nova_diz_o_que_a_politica_proibe(dez, monkeypatch):
    monkeypatch.setenv(arvore.CHAVE_TEXTO_HORARIO, "on")
    textos = {no.id: no.corpo for no in dez.values()}
    textos.update({t.id: t.corpo for t in arvore.terminais().values()})
    textos.update({f"lembrete{n}": c for n, c in parados.CORPO_LEMBRETE.items()})
    textos["repasse_auto"] = parados.MSG_REPASSE_AUTO
    textos["sou_virtual"] = motor.CORPO_SOU_VIRTUAL
    for onde, corpo in textos.items():
        baixo = (corpo or "").lower()
        for termo in _PROIBIDO:
            assert termo.lower() not in baixo, (onde, termo)
        # R21: nenhuma tela promete tamanho ou moagem de Canela.
        assert "canela" not in baixo, onde


def test_resposta_a_e_robo_nunca_nega(dez):
    texto = motor.CORPO_SOU_VIRTUAL.lower()
    assert "assistente virtual" in texto and "pessoa" in texto
    assert "não sou" not in texto


# ── Lembretes (decisão 13) ──────────────────────────────────────────────────
def test_lembrete_so_manda_escrever_atendente_quando_isso_funciona(monkeypatch):
    no = reg.NOS["N1"]
    monkeypatch.delenv(arvore.CHAVE_ENV, raising=False)
    sem = parados.corpo_do_lembrete(2, no)
    assert "atendente" not in sem and sem.endswith(no.corpo.split("\n\n")[-1])
    monkeypatch.setenv(arvore.CHAVE_ENV, "on")
    com = parados.corpo_do_lembrete(2, no)
    assert 'escreve "atendente"' in com and com.endswith(no.corpo.split("\n\n")[-1])


def test_lembrete_da_tela_de_preco_repete_so_a_pergunta(dez):
    # N5: na tela de preço do começo do atacado, só lembrete. Ele não repete números.
    texto = parados.corpo_do_lembrete(1, dez["NP"])
    assert texto.endswith("esse formato serve pra você?") and "R$" not in texto and "{" not in texto
