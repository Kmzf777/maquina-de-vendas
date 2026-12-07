"""S17 (07/12/2026): NPS de 0 a 10 (N45) — leitura da nota digitada, faixa, resposta e kit."""
from __future__ import annotations

import pytest

from app.pesquisas import nps


@pytest.mark.parametrize("texto,nota", [
    ("9", 9), (" 10 ", 10), ("0", 0), ("nota 9", 9), ("Nota: 8", 8), ("9/10", 9),
    ("8 de 10", 8), ("nove", 9), ("Dez!", 10), ("zero", 0), ("10!!", 10),
    ("Bom dia\n9", 9), ("nota 7, obrigado", 7), ("Olá João, 10", 10), ("sete", 7),
    ("10 👍", 10),
])
def test_le_a_nota(texto, nota):
    assert nps.ler_nota(texto) == nota


@pytest.mark.parametrize("texto", [
    "", None, "11", "comprei 10 kg", "o café chegou bem", "9 ou 10", "nota 9 mas o frete demorou",
    "2 caixas", "100", "-1", "5 de 5", "10 kg", "dia 9 eu peço de novo",
])
def test_nao_inventa_nota(texto):
    assert nps.ler_nota(texto) is None


@pytest.mark.parametrize("nota,faixa", [
    (0, "detrator"), (6, "detrator"), (7, "neutro"), (8, "neutro"), (9, "promotor"), (10, "promotor"),
])
def test_faixa(nota, faixa):
    assert nps.faixa(nota) == faixa


def test_faixa_fora_de_0_a_10_levanta():
    with pytest.raises(ValueError):
        nps.faixa(11)


def test_resposta_conforme_a_nota():
    baixa = nps.resposta(3, "Ana")
    assert baixa.startswith("Obrigado pela sinceridade, Ana. O que mais pesou para essa nota?")
    assert "Eu vou ler pessoalmente" in baixa
    assert nps.resposta(8, "Ana") == "Obrigado, Ana! O que faltou para ser um 10?"
    assert nps.resposta(10, "Ana") == "Que bom saber disso, Ana! Obrigado."
    assert nps.resposta(10, "") == "Que bom saber disso! Obrigado."


def test_so_nota_baixa_avisa_o_joao_e_espera_comentario():
    assert nps.avisa_joao(6) and not nps.avisa_joao(7)
    assert nps.espera_comentario(6) and nps.espera_comentario(8)
    assert not nps.espera_comentario(9)


def test_calculo_do_nps():
    # 3 promotores, 1 neutro, 2 detratores em 6 → (3-2)/6 = 16,7 → 17
    assert nps.calcular([10, 9, 9, 8, 6, 0]) == 17
    assert nps.calcular([]) is None
    assert nps.calcular([10, 10]) == 100 and nps.calcular([0]) == -100


@pytest.mark.parametrize("rotulo,faixa", [
    ("Serviu", "serviu"), ("Mais ou menos", "mais_ou_menos"), ("Não serviu", "nao_serviu"),
    ("nao serviu", "nao_serviu"), ("SERVIU", "serviu"),
])
def test_clique_do_kit(rotulo, faixa):
    assert nps.faixa_do_kit(rotulo) == faixa


def test_clique_do_kit_desconhecido():
    assert nps.faixa_do_kit("serviu sim, quero pedir") is None
    assert nps.faixa_do_kit(None) is None


def test_template_do_nps_e_o_aprovado():
    assert nps.TEMPLATE_NPS == "nps_semestral"
    assert nps.TEMPLATE_KIT == "joao_kit_serviu"
