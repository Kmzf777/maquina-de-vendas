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
