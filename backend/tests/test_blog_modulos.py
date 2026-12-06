"""Todo módulo do robô do blog importa (um erro de sintaxe num prompt derrubaria o serviço `blog` sem nenhum teste ver)."""
import importlib

import pytest

MODULOS = ["agente", "avaliacao", "coleta", "em_alta", "fluxo", "fontes", "janela", "navegador", "previa", "receitas",
           "regras", "repo", "roteador", "selecao", "shopify", "temas", "tipos", "transcricao", "whatsapp", "worker"]


@pytest.mark.parametrize("nome", MODULOS)
def test_modulo_importa(nome):
    importlib.import_module(f"app.blog.{nome}")


def test_prompts_pedem_a_chamada_para_acao():
    from app.blog import agente
    for modelo in (agente.MODELO_GUIA, agente.MODELO_EM_ALTA, agente.MODELO_RECEITA):
        assert 'class="cta"' in modelo and "/products/" in modelo


def test_dado_com_fonte_linkada_entra_sem_verificar():
    # Decisão do Rafael (06/12/2026, opção A): fato de fora com o link da fonte entra limpo; [VERIFICAR] só sem fonte.
    from app.blog import agente
    r = agente.REGRAS
    assert "link da fonte" in r and "sem [VERIFICAR]" in r
    assert "Pratinha/MG" in r and "Medeiros" in r
