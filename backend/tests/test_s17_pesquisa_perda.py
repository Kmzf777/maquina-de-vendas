"""S17 (07/12/2026): pesquisa de perda no formato decidido (N48, D5).

Template com 3 botões (Ainda quero comprar · Não vou comprar · Parar mensagens) e os motivos
em LISTA na segunda mensagem, com "Não tive resposta". Ninguém promete envio automático:
"chamar em 15 dias" e "avisar se mudar" viram dado para o João no painel.
"""
from __future__ import annotations

import pytest

from app.button_flow import pesquisa_perda as pp
from app.leads import motivo_perda as mp


# ── Template ────────────────────────────────────────────────────────────────
def test_template_tem_o_nome_e_o_texto_aprovaveis():
    assert pp.TEMPLATE_NOME == "joao_pesquisa_perda"
    assert pp.TEMPLATE_CORPO.startswith("Olá, {{1}}! Aqui é o João, do Café Canastra.")
    assert "revenda" not in pp.TEMPLATE_CORPO  # serve a atacado e private label
    assert "{{2}}" not in pp.TEMPLATE_CORPO
    assert len(pp.TEMPLATE_CORPO) <= 1024


def test_tres_botoes_do_template_na_ordem():
    assert [o.titulo for o in pp.BOTOES_INICIO] == [
        "Ainda quero comprar", "Não vou comprar", "Parar mensagens"]
    for o in pp.BOTOES_INICIO:
        assert len(o.titulo) <= 20


def test_lista_de_motivos_tem_os_oito_com_sem_resposta():
    assert [o.codigo for o in pp.BOTOES_MOTIVO] == [
        "preco_margem", "frete", "pedido_minimo", "condicao_bonificacao",
        "comprou_outro", "ainda_pesquisando", "consumidor_final", "sem_resposta"]
    assert pp.BOTOES_MOTIVO[-1].titulo == "Não tive resposta"
    for o in pp.BOTOES_MOTIVO:
        assert len(o.titulo) <= 24 and o.codigo in mp.CODIGOS


def test_todo_no_tem_rotulos_nos_limites():
    for no, opcoes in pp.REGISTRO.items():
        teto = 20 if len(opcoes) <= 3 else 24
        for o in opcoes:
            assert len(o.titulo) <= teto, (no, o.titulo)
        assert len({o.id for o in opcoes}) == len(opcoes)


# ── Primeiro clique ─────────────────────────────────────────────────────────
@pytest.mark.parametrize("dentro,trecho", [
    (True, "te chamo em seguida"),
    (False, "próximo dia útil, a partir das 10h"),
])
def test_ainda_quero_comprar_volta_ao_joao(dentro, trecho):
    d = pp.decidir(pp.NO_INICIO, payload="Ainda quero comprar", nome="Ana", no_horario=dentro)
    assert d.proximo_no == pp.NO_ENCERRADO
    assert d.quer_voltar and not d.saiu and d.codigo is None
    assert d.mensagens[0].startswith("Que bom, Ana!") and trecho in d.mensagens[0]


def test_nao_vou_comprar_abre_a_lista():
    d = pp.decidir(pp.NO_INICIO, payload="Não vou comprar")
    assert d.proximo_no == pp.NO_MOTIVO and d.botoes == pp.BOTOES_MOTIVO
    assert d.mensagens == (pp.PERGUNTA_MOTIVO,) and d.lista
    assert pp.PERGUNTA_MOTIVO == "Obrigado por responder! O que pesou mais?"
    assert d.codigo is None  # ainda não sabemos o motivo


def test_parar_mensagens_marca_saida_sem_mensagem():
    d = pp.decidir(pp.NO_INICIO, payload="Parar mensagens", nome="Ana")
    assert d.saiu and d.mensagens == () and d.proximo_no == pp.NO_ENCERRADO
    assert not d.quer_voltar


def test_texto_no_inicio_vai_ao_joao():
    d = pp.decidir(pp.NO_INICIO, payload="qual o preço do kg?")
    assert d.ao_humano and d.proximo_no == pp.NO_INICIO


# ── Lista de motivos ────────────────────────────────────────────────────────
def test_sem_resposta_pede_desculpa_e_oferece_o_joao():
    d = pp.decidir(pp.NO_MOTIVO, payload="Não tive resposta", nome="Ana")
    assert d.codigo == "sem_resposta" and d.proximo_no == pp.NO_SEM_RESPOSTA
    assert d.mensagens[0].startswith("Poxa, Ana, desculpa por isso. A falha foi nossa.")
    assert [o.titulo for o in d.botoes] == ["Pode chamar", "Não precisa"]


def test_pode_chamar_depois_de_sem_resposta_volta_ao_joao():
    d = pp.decidir(pp.NO_SEM_RESPOSTA, payload="Pode chamar", nome="Ana")
    assert d.quer_voltar and d.proximo_no == pp.NO_ENCERRADO
    assert d.mensagens[-1].startswith("Muito obrigado pela sinceridade, Ana.")
    n = pp.decidir(pp.NO_SEM_RESPOSTA, payload="Não precisa")
    assert not n.quer_voltar and n.proximo_no == pp.NO_ENCERRADO


def test_ainda_vendo_pergunta_se_o_joao_chama_em_15_dias():
    d = pp.decidir(pp.NO_MOTIVO, payload="Ainda estou vendo")
    assert d.codigo == "ainda_pesquisando" and d.proximo_no == pp.NO_RECONTATO
    assert d.mensagens == ("Sem pressa! Quer que eu te chame de novo daqui a 15 dias?",)
    assert [o.titulo for o in d.botoes] == ["Pode chamar", "Não precisa"]
    sim = pp.decidir(pp.NO_RECONTATO, payload="Pode chamar")
    assert sim.recontato_dias == 15 and not sim.quer_voltar
    assert pp.decidir(pp.NO_RECONTATO, payload="Não precisa").recontato_dias is None


def test_nenhuma_mensagem_promete_envio_automatico():
    textos = [pp.PERGUNTA_RECONTATO, pp.PERGUNTA_AVISAR, pp.PERGUNTA_SEM_RESPOSTA,
              pp.MSG_USO_PROPRIO, pp.MSG_FECHAMENTO]
    assert not any("te mando" in t for t in textos)


def test_condicao_frete_minimo_perguntam_se_pode_avisar():
    for rotulo, codigo in (("Frete", "frete"), ("Pedido mínimo alto", "pedido_minimo"),
                           ("Faltou condição/bônus", "condicao_bonificacao")):
        d = pp.decidir(pp.NO_MOTIVO, payload=rotulo)
        assert d.codigo == codigo and d.proximo_no == pp.NO_AVISAR


def test_motivo_por_payload_do_fluxo_e_por_id():
    assert pp.decidir(pp.NO_MOTIVO, payload="pesquisa_perda_v1|sem_resposta").codigo == "sem_resposta"
    assert pp.decidir(pp.NO_INICIO, payload="pesquisa_perda_v1|quero_comprar").quer_voltar


def test_ninguem_importa_o_modulo_ainda():
    # Ligar é outra decisão: nada no app chama a pesquisa (só a gravação nova do S17).
    import pathlib
    app = pathlib.Path(__file__).resolve().parents[1] / "app"
    quem = sorted(
        p.relative_to(app).as_posix() for p in app.rglob("*.py")
        if p.name != "pesquisa_perda.py" and "pesquisa_perda" in p.read_text(encoding="utf-8")
    )
    assert quem == ["pesquisas/gravacao.py"]
