"""Abertura automática (N37, E19) e catálogo dos templates da cadência (D5, P5, E20, R2).

O catálogo (`follow_up/templates_joao.py`) é a FONTE ÚNICA do texto, da categoria, dos botões
e das variáveis de cada template que o código envia. Os documentos para o Rafael e para a
Meta são gerados dele. O que estes testes travam:

- todo template que a cadência nomeia existe no catálogo, e vice-versa (nada prometido sem
  código, nada no código sem texto);
- o número de variáveis do corpo é EXATAMENTE o que o código envia;
- o formato da D5 por posição; os limites da Meta; os fatos da política.
"""
import re
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch
from zoneinfo import ZoneInfo

import pytest

from app.follow_up import cadence_joao as cj
from app.follow_up import service as svc
from app.follow_up import templates_joao as tj

SP = ZoneInfo("America/Sao_Paulo")


def _sp(ano, mes, dia, hora, minuto=0):
    return datetime(ano, mes, dia, hora, minuto, tzinfo=SP).astimezone(timezone.utc)


# ── catálogo × cadência ──────────────────────────────────────────────────────────

def _templates_da_cadencia():
    nomes = set()
    for funil in cj.FUNIS:
        for cadencia in cj.cadencias_do_funil(funil.codigo):
            if cadencia.bloqueio:
                continue
            nomes.update(t.template_name for t in cadencia.touches if t.template_name)
    return nomes


def test_todo_template_da_cadencia_esta_no_catalogo():
    assert _templates_da_cadencia() <= set(tj.CATALOGO)


def test_o_catalogo_nao_tem_template_que_o_codigo_nao_envia():
    enviados = _templates_da_cadencia() | set(tj.ABERTURA_POR_SEGMENTO.values())
    assert set(tj.CATALOGO) == enviados


@pytest.mark.parametrize("nome", sorted(tj.CATALOGO))
def test_variaveis_do_corpo_sao_as_declaradas_e_em_ordem(nome):
    t = tj.CATALOGO[nome]
    no_corpo = [int(n) for n in re.findall(r"\{\{(\d+)\}\}", t.corpo)]
    assert sorted(set(no_corpo)) == list(range(1, len(t.variaveis) + 1))
    assert t.variaveis[0] == tj.VAR_PRIMEIRO_NOME


@pytest.mark.parametrize("nome", sorted(tj.CATALOGO))
def test_limites_da_meta(nome):
    t = tj.CATALOGO[nome]
    assert len(t.corpo) <= 1024
    assert not t.corpo.startswith("{{") and not t.corpo.rstrip().endswith("}}")
    assert len(t.botoes) <= 10
    assert all(len(b.texto) <= 25 for b in t.botoes)
    assert t.categoria in ("UTILITY", "MARKETING")
    assert re.fullmatch(r"[a-z0-9_]+", t.nome) and t.nome == nome


@pytest.mark.parametrize("nome", sorted(tj.CATALOGO))
def test_tom_e_fatos(nome):
    corpo = tj.CATALOGO[nome].corpo
    assert corpo.startswith("Olá, {{1}}")                      # N40
    assert "Medeiros" not in corpo                             # a fazenda é em Pratinha
    assert not re.search(r"\b\d{1,2}\s?h\b", corpo)            # J2: nenhum horário fixo
    assert "válido até" not in corpo and "validade" not in corpo  # J3
    assert "kit" not in corpo.lower() or nome.startswith("joao_kit_")  # N33: só o João oferece


def test_so_as_variaveis_que_o_codigo_sabe_preencher():
    """E20: negócio do lead não existe como dado confiável; nº do orçamento e data existem."""
    usadas = {v for t in tj.CATALOGO.values() for v in t.variaveis}
    assert usadas == {tj.VAR_PRIMEIRO_NOME, tj.VAR_NUMERO_ORCAMENTO, tj.VAR_DATA_ULTIMO_PEDIDO}
    assert tj.CATALOGO["joao_proposta_1"].variaveis == (tj.VAR_PRIMEIRO_NOME, tj.VAR_NUMERO_ORCAMENTO)
    assert tj.CATALOGO["joao_proposta_2"].variaveis == (tj.VAR_PRIMEIRO_NOME, tj.VAR_NUMERO_ORCAMENTO)
    assert tj.CATALOGO["joao_reposicao_45"].variaveis == (
        tj.VAR_PRIMEIRO_NOME, tj.VAR_DATA_ULTIMO_PEDIDO)


# ── D5: formato por posição ──────────────────────────────────────────────────────

def _reguas():
    for funil in cj.FUNIS:
        for cadencia in cj.cadencias_do_funil(funil.codigo):
            if not cadencia.bloqueio:
                yield f"{funil.codigo}/{cadencia.codigo}", cadencia.touches


@pytest.mark.parametrize("onde,toques", list(_reguas()))
def test_formato_da_d5(onde, toques):
    primeiro, segundo, ultimo = (tj.CATALOGO[t.template_name] for t in toques)
    assert primeiro.botoes == () and primeiro.cabecalho is None, onde
    assert segundo.botoes and segundo.cabecalho == tj.CABECALHO_IMAGEM, onde   # R2: toque 2 com foto
    assert [b.texto for b in ultimo.botoes] == ["Parar mensagens"], onde
    assert ultimo.cabecalho is None, onde


@pytest.mark.parametrize("onde,toques", list(_reguas()))
def test_todo_toque_dois_tem_uma_saida(onde, toques):
    rotulos = {b.texto for b in tj.CATALOGO[toques[1].template_name].botoes}
    assert rotulos & {"Não tenho interesse", "Parar mensagens"} or onde == "degustacao/kit", onde


def test_botao_de_estoque_so_onde_o_codigo_adia():
    for _onde, toques in _reguas():
        for toque in toques:
            tem = "Ainda tenho estoque" in {b.texto for b in tj.CATALOGO[toque.template_name].botoes}
            assert tem == toque.aceita_adiamento, toque.template_name


def test_categorias():
    utilidade = {n for n, t in tj.CATALOGO.items() if t.categoria == "UTILITY"}
    assert utilidade == {"joao_abertura_atacado", "joao_abertura_pl", "joao_abertura_geral",
                         "joao_kit_chegou"}


def test_abertura_tem_pergunta_neutra_e_uma_variavel_so():
    """E19/C1: pergunta neutra. E o envio manda UM parâmetro: o template tem de ter só {{1}}."""
    for nome in tj.ABERTURA_POR_SEGMENTO.values():
        t = tj.CATALOGO[nome]
        assert t.variaveis == (tj.VAR_PRIMEIRO_NOME,)
        assert "moído" not in t.corpo and "logo" not in t.corpo
        assert "pedido de atendimento" not in t.corpo     # falso para quem parou na oferta
        assert "já vi o que você conversou" not in t.corpo  # afirma leitura que ninguém fez


FOTOS_NOVAS = "relatorios/crm-investigacao-2026-11-30/previa-templates-joao/fotos-novas/"


def test_fotos_do_toque_dois_estao_listadas_com_existe_ou_falta():
    for nome, t in tj.CATALOGO.items():
        if t.cabecalho == tj.CABECALHO_IMAGEM:
            assert t.imagem is None or t.imagem.startswith(
                ("saida-teste/catalogo-estudio/", FOTOS_NOVAS)), nome
            assert t.imagem_descricao, nome


def test_fotos_escolhidas_pelo_rafael_em_06_12():
    """Escolhas "1 A 2 A 3 B" (pela coordenadora): geradas pela sessão de fotos, 1200 x 628."""
    assert tj.CATALOGO["joao_novo_pl_2"].imagem == FOTOS_NOVAS + "novo_pl_2-a.jpg"
    assert tj.CATALOGO["joao_conversa_pl_2"].imagem == FOTOS_NOVAS + "conversa_pl_2-a.jpg"
    assert tj.CATALOGO["joao_reposicao_75"].imagem == FOTOS_NOVAS + "reposicao_75-b.jpg"


def test_todo_template_com_foto_tem_a_foto_escolhida():
    """07/12/2026 (H53): a foto do Kit Degustação é a das três amostras, gerada no ChatGPT com as
    fotos reais do Rafael como referência (opção A). Nenhum toque com foto ficou sem imagem."""
    faltam = [n for n, t in tj.CATALOGO.items()
              if t.cabecalho == tj.CABECALHO_IMAGEM and t.imagem is None]
    assert faltam == []
    assert tj.CATALOGO["joao_kit_serviu"].imagem == FOTOS_NOVAS + "kit_serviu-a.jpg"


def test_recortes_deitados_das_tres_fotos_antigas():
    """07/12/2026: as três fotos do catálogo eram em pé; a sessão das fotos fez o recorte
    deitado (1200 x 628), conferido, e é ele que foi hospedado e vai à Meta."""
    assert tj.CATALOGO["joao_novo_atacado_2"].imagem == FOTOS_NOVAS + "novo_atacado_2-recorte.jpg"
    assert tj.CATALOGO["joao_conversa_atacado_2"].imagem == FOTOS_NOVAS + "conversa_atacado_2-recorte.jpg"
    assert tj.CATALOGO["joao_proposta_2"].imagem == FOTOS_NOVAS + "proposta_2-recorte.jpg"
