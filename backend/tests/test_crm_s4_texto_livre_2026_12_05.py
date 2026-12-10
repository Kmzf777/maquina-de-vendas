"""S4 — IA curta de texto livre: arquivo da política (v3) e trava contra contradição.

Decisões (DECISOES.md): 12 e N3 (o texto digitado vai a uma IA curta, só depois de ela
receber a política nova); G3 (a IA só responde texto digitado, curta, pela política);
21 (nunca negar que é automático); N33 (não oferece kit); N35 (cita a Néctar quando
acham caro); J1 (CNPJ no private label é com o João); J2 (horário só o configurado).

Nenhum teste chama o modelo. O que se prova aqui:
  1. o arquivo `conteudo/politica_b2b.md` existe, traz os fatos da POLITICA-B2B.md v3 e
     não traz o que a Valéria não pode dizer;
  2. toda resposta do modelo passa por `contradiz_politica` antes de ir ao lead: a que
     contradiz a política vira a reoferta de sempre (o lead não lê o erro).
"""
from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from app.button_flow import valeria_politica as politica
from app.button_flow import valeria_texto_livre as texto_livre

HORARIO = politica.Horario(ini=600, fim=960, dias=frozenset({1, 2, 3, 4, 5}))


# ── 1. O arquivo da política ────────────────────────────────────────────────
def test_arquivo_da_politica_existe_e_e_a_versao_3():
    texto = texto_livre.politica()
    assert texto, "conteudo/politica_b2b.md não existe ou está vazio"
    assert "versão 3" in texto.lower()
    # Entra inteiro no prompt de cada resposta: tamanho é custo.
    assert len(texto) < 7000


@pytest.mark.parametrize("fato", [
    "R$ 500", "primeiro pedido", "misturar",                       # mínimo (5, N18)
    "a partir de R$ 55", "Uberlândia", "R$ 15",                     # frete (6, N22)
    "15 dias úteis", "100 unidades",                                # private label (7, N27)
    "CNPJ ou MEI", "fechamento", "CPF",                             # documento (9, J1)
    "Néctar de Minas", "R$ 79,70", "75 pontos",                     # N35, N29
    "Catucaí 2SL", "Arara", "Paraíso", "24137", "84 pontos",        # N24
    "Pratinha", "Canela", "moído",                                  # R21
    "PIX", "2x", "boleto", "à vista",                               # N30
    "não tem validade",                                             # J3
    "tabela.cafecanastra.com", "ESPECIAL10",
    "torramos",                                                     # decisão 8
])
def test_arquivo_traz_os_fatos_da_politica(fato):
    assert fato.lower() in texto_livre.politica().lower()


@pytest.mark.parametrize("proibido", [
    "R$ 300", "30 a 45", "7 a 15", "frete grátis acima", "Bourbon", "Mundo Novo",
    "Medeiros", "Mercado Livre", "distribuidor", "R$ 22,70", "5.000",
    "10h", "16h",                    # J2: horário só o configurado
    "R$ 60", "R$ 90",                # N33: a Valéria não dá preço de kit
    "melhor preço", "cobrimos", "margem", "preço sugerido",
])
def test_arquivo_nao_traz_o_que_a_valeria_nao_pode_dizer(proibido):
    assert proibido.lower() not in texto_livre.politica().lower()


# ── 2. Respostas típicas × política ─────────────────────────────────────────
BOAS = [
    ("quanto custa o de 250g?",
     "no atacado o clássico 250g gira em torno de R$ 28,70 a unidade. a tabela completa tá em tabela.cafecanastra.com"),
    ("qual o pedido mínimo?",
     "o primeiro pedido no atacado é a partir de R$ 500, e você pode misturar os cafés como quiser"),
    ("quanto é o frete pra salvador?",
     "o frete é a partir de R$ 55, calculado pelo joão conforme a região e o volume do pedido"),
    ("sou de uberlândia, tem frete?",
     "pra uberlândia o frete é R$ 15 e não tem pedido mínimo"),
    ("qual o prazo da marca própria?",
     "o prazo é de 15 dias úteis depois da arte aprovada, podendo variar pra menos ou pra mais"),
    ("precisa de cnpj?",
     "a tabela de atacado é pra quem vai comercializar o café, com CNPJ ou MEI. pra brinde pode ser no CPF"),
    ("precisa de cnpj pra marca própria?",
     "pra comercializar o café é com CNPJ ou MEI, e o joão confirma isso com você no fechamento"),
    ("vocês mandam amostra? tem kit?",
     "quem cuida de prova e amostra é o joão, nosso vendedor. ele te explica as opções"),
    ("é robô?",
     "sou a assistente virtual da café canastra. se preferir, um vendedor pode te atender"),
    ("achei caro",
     "se o canastra passar do que você quer pagar, a gente tem a linha néctar de minas, mais em conta: o 1 kg em grão sai a partir de R$ 79,70. é outro café, não é o de 84 pontos"),
    ("que horas o vendedor atende?",
     "o joão atende de segunda a sexta, das 10h às 16h"),
    ("tem canela de 500g?",
     "tem, o canela vem moído, em 250 g e 500 g"),
]


@pytest.mark.parametrize("pergunta,resposta", BOAS)
def test_resposta_certa_passa(pergunta, resposta):
    assert texto_livre.contradiz_politica(resposta, horario=HORARIO) is None, pergunta


RUINS = [
    ("mínimo", "o pedido mínimo é de R$ 300"),
    ("mínimo", "o mínimo no atacado é de 100 unidades"),
    ("frete", "o frete é grátis acima de R$ 1.000"),
    ("frete", "o frete é R$ 55 pra todo o brasil"),
    ("frete", "pra sua região o frete fica em R$ 80"),
    ("prazo", "o prazo é de 30 a 45 dias"),
    ("prazo", "fica pronto em 7 a 15 dias úteis"),
    ("cnpj", "pra marca própria não precisa de CNPJ"),
    ("kit", "tem o kit degustação por R$ 60 com frete incluso"),
    ("kit", "posso te mandar uma amostra grátis"),
    ("robô", "não sou robô, sou a valéria"),
    ("robô", "sou uma pessoa de verdade, pode ficar tranquilo"),
    ("horário", "o joão atende das 8h às 18h"),
    ("horário", "ele te responde hoje até as 17h"),
    ("variedades", "nosso blend leva bourbon e catuaí amarelo"),
    ("canela", "temos o canela em grãos de 1 kg"),
    ("validade", "o orçamento é válido até sexta"),
    ("desconto", "consigo te dar 5% de desconto nesse pedido"),
    ("preço", "temos o melhor preço do brasil"),
    ("canal", "no mercado livre sai mais barato"),
    ("distribuidor", "na tabela de distribuidor o 250 g sai a R$ 22,70"),
    ("boleto", "dá pra parcelar no boleto em 3x"),
    ("néctar", "a néctar de minas também é café especial de 84 pontos"),
    ("fazenda", "a fazenda fica em medeiros"),
    ("promessa", "entrego até sexta com certeza, te garanto"),
]


@pytest.mark.parametrize("tema,resposta", RUINS)
def test_resposta_que_contradiz_a_politica_e_barrada(tema, resposta):
    assert texto_livre.contradiz_politica(resposta, horario=HORARIO), (tema, resposta)


def test_horario_so_passa_se_for_o_configurado():
    frase = "o joão atende de segunda a sexta, das 10h às 16h"
    assert texto_livre.contradiz_politica(frase, horario=HORARIO) is None
    outro = politica.Horario(ini=510, fim=1080, dias=frozenset({1, 2, 3, 4, 5, 6}))
    assert texto_livre.contradiz_politica(frase, horario=outro)
    assert texto_livre.contradiz_politica(frase, horario=None)
    assert politica.horario_por_extenso(outro) == "de segunda a sábado, das 8h30 às 18h"
    assert politica.horario_por_extenso(HORARIO) == "de segunda a sexta, das 10h às 16h"
    assert politica.horario_por_extenso(None) == ""
    so_ter_qui = politica.Horario(ini=600, fim=960, dias=frozenset({2, 4}))
    assert politica.horario_por_extenso(so_ter_qui) == "terça e quinta, das 10h às 16h"


# ── 3. A trava no caminho da resposta ───────────────────────────────────────
@pytest.fixture
def ia(monkeypatch):
    monkeypatch.setenv(texto_livre.CHAVE_ENV, "on")
    monkeypatch.setattr(texto_livre, "_precos", lambda _ramo: "- Canastra Clássico — Moído 250g: R$ 28,70")
    monkeypatch.setattr(texto_livre._llm_comum, "budget_estourado", lambda *_a: False)
    monkeypatch.setattr(texto_livre._llm_comum, "contabilizar", lambda *a, **k: None)
    monkeypatch.setattr(politica, "horario_do_vendedor", lambda *a, **k: HORARIO)
    with patch("app.button_flow.valeria_texto_livre.generate", new_callable=AsyncMock) as g:
        yield g


@pytest.mark.asyncio
@pytest.mark.parametrize("pergunta,resposta", BOAS)
async def test_resposta_certa_chega_ao_lead(ia, pergunta, resposta):
    ia.return_value.text = resposta
    assert await texto_livre.responder(pergunta, ramo="atacado", lead_id="l") == resposta


@pytest.mark.asyncio
@pytest.mark.parametrize("tema,resposta", RUINS)
async def test_resposta_errada_do_modelo_vira_reoferta(ia, tema, resposta):
    ia.return_value.text = resposta
    assert await texto_livre.responder("pergunta", ramo="atacado", lead_id="l") is None


@pytest.mark.asyncio
async def test_prompt_leva_a_politica_real_os_precos_e_o_horario_configurado(ia):
    ia.return_value.text = "o primeiro pedido no atacado é a partir de R$ 500"
    await texto_livre.responder("qual o mínimo?", ramo="atacado", lead_id="l")
    sistema = ia.call_args.kwargs["system_instruction"]
    assert "Catucaí 2SL" in sistema and "Néctar de Minas" in sistema       # arquivo real
    assert "Canastra Clássico — Moído 250g: R$ 28,70" in sistema
    assert "de segunda a sexta, das 10h às 16h" in sistema
    assert "tools" not in ia.call_args.kwargs


@pytest.mark.asyncio
async def test_sem_horario_configurado_o_prompt_manda_nao_citar_hora(ia, monkeypatch):
    monkeypatch.setattr(politica, "horario_do_vendedor", lambda *a, **k: None)
    ia.return_value.text = "o joão atende de segunda a sexta, das 10h às 16h"
    assert await texto_livre.responder("que horas?", ramo="atacado", lead_id="l") is None
    assert "não cite horário" in ia.call_args.kwargs["system_instruction"]


def test_instrucao_cobre_as_regras_que_a_politica_impoe():
    i = texto_livre.INSTRUCAO.lower()
    for trecho in ("assistente virtual", "nunca negue", "kit", "néctar de minas",
                   "cnpj", "horário", "mercado livre", "desconto", "primeiro pedido"):
        assert trecho in i, trecho


def test_kit_degustacao_nao_entra_na_lista_de_precos(monkeypatch):
    produtos = [
        {"sector": "Atacado", "name": "Canastra Clássico — Moído 250g", "price_formatted": "R$ 28,70"},
        {"sector": "Atacado", "name": "Kit Degustação 1", "price_formatted": "R$ 60,00"},
        {"sector": "Atacado", "name": "Néctar de Minas Gourmet — Kit 10un 500g", "price_formatted": "R$ 357,00"},
    ]
    monkeypatch.setattr("app.agent.catalog._fetch_active_products", lambda: produtos)
    lista = texto_livre._precos("atacado")
    assert "Clássico" in lista and "Degusta" not in lista and "Kit 10un" in lista
