"""S17 (07/12/2026): pesquisa de perda no formato decidido (N48, D5).

Template com 3 botões (Ainda quero comprar · Não vou comprar · Parar mensagens) e os motivos
em LISTA na segunda mensagem, com "Não tive resposta". "Ainda estou vendo" e "condição"
(frete, mínimo, bônus) oferecem um novo contato em 15 dias, que sai sozinho pelo
`joao_recontato` (resposta 5 C do Rafael, H62).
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
@pytest.mark.parametrize("dentro,quando,trecho", [
    (True, "", "te chamo em seguida"),
    # Fora do horário: a hora vem do perfil do João (sla_seller_config), nunca do código (S4).
    (False, "amanhã a partir das 10h", "Te chamo amanhã a partir das 10h."),
    (False, "", "Te chamo no próximo dia útil."),
])
def test_ainda_quero_comprar_volta_ao_joao(dentro, quando, trecho):
    d = pp.decidir(pp.NO_INICIO, payload="Ainda quero comprar", nome="Ana", no_horario=dentro,
                   quando=quando)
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


def test_recontato_sai_pelo_joao_recontato_com_a_data():
    from datetime import date
    assert pp.TEMPLATE_RECONTATO == "joao_recontato"
    assert pp.variaveis_recontato("  Ana Souza ", date(2026, 12, 22)) == ("Ana", "22/12")
    assert pp.variaveis_recontato("", date(2026, 1, 5)) == ("", "05/01")


def test_condicao_frete_minimo_oferecem_recontato_em_15_dias():
    for rotulo, codigo in (("Frete", "frete"), ("Pedido mínimo alto", "pedido_minimo"),
                           ("Faltou condição/bônus", "condicao_bonificacao")):
        d = pp.decidir(pp.NO_MOTIVO, payload=rotulo)
        assert d.codigo == codigo and d.proximo_no == pp.NO_AVISAR
        assert d.mensagens == ("Obrigado! Isso ajuda muito. Quer que eu te chame de novo daqui a 15 dias?",)
        assert [o.titulo for o in d.botoes] == ["Pode chamar", "Não precisa"]
    sim = pp.decidir(pp.NO_AVISAR, payload="Pode chamar")
    assert sim.recontato_dias == 15 and sim.proximo_no == pp.NO_ENCERRADO
    assert pp.decidir(pp.NO_AVISAR, payload="Não precisa").recontato_dias is None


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
    # 15/12 (H116): o gatilho de envio usa a árvore (nome do template) e o agendador cita o
    # tipo de job "pesquisa_perda" (despacho e isenção de ai_disabled).
    assert quem == ["follow_up/scheduler.py", "pesquisas/envio.py", "pesquisas/gravacao.py",
                    "pesquisas/resposta.py"]


@pytest.mark.parametrize("frase,quando", [
    ("ele te chama amanhã a partir das 10h", "amanhã a partir das 10h"),
    ("ele te chama hoje a partir das 14h", "hoje a partir das 14h"),
    ("", ""),
    ("frase que não é do formato", ""),
])
def test_quando_do_joao_vira_a_frase_da_politica_em_primeira_pessoa(frase, quando):
    # A frase vem de valeria_politica.quando_o_vendedor_chama (terceira pessoa).
    assert pp.quando_do_joao(frase) == quando


# ── 09/12 (textos aprovados, "3 A e perguntar qual marca"): lista sem marcas ──
def test_lista_de_quem_comprou_nao_tem_nome_de_marca():
    assert [o.titulo for o in pp.BOTOES_CONCORRENTE] == [
        "Torrefação da região", "Distribuidor/atacadista", "Outra marca", "Prefiro não dizer"]
    assert all(o.concorrente is None for o in pp.BOTOES_CONCORRENTE)
    assert all(len(o.titulo) <= 24 for o in pp.BOTOES_CONCORRENTE)  # linha de lista do WhatsApp


@pytest.mark.parametrize("rotulo,observacao", [
    ("Torrefação da região", "torrefação da região"),
    ("Distribuidor/atacadista", "distribuidor/atacadista"),
    ("Outra marca", None),
])
def test_depois_da_lista_pergunta_qual_marca(rotulo, observacao):
    d = pp.decidir(pp.NO_CONCORRENTE, payload=rotulo)
    assert d.proximo_no == pp.NO_CONCORRENTE_TEXTO and d.codigo == "comprou_outro"
    assert d.mensagens == ("Qual é a marca? Pode escrever o nome, por favor.",)
    assert d.concorrente is None
    if observacao:
        assert observacao in (d.observacao or "")


def test_prefiro_nao_dizer_encerra_sem_perguntar_a_marca():
    d = pp.decidir(pp.NO_CONCORRENTE, payload="Prefiro não dizer", nome="Ana")
    assert d.proximo_no == pp.NO_ENCERRADO and d.concorrente is None
    assert d.mensagens[-1].startswith("Muito obrigado pela sinceridade, Ana.")


def test_link_da_loja_e_cafecanastra_com():
    assert "cafecanastra.com" in pp.MSG_USO_PROPRIO
    assert "loja.cafecanastra.com" not in pp.MSG_USO_PROPRIO
