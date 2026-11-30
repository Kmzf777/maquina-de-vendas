"""F2 da investigação do CRM (30/11/2026): o que muda no fluxo de botões da ValerIA v1.

Decisões do Rafael (Canastra-Content-Creator/relatorios/crm-investigacao-2026-11-30/
DECISOES.md): árvore de dezembro atrás de chave (9, 16, 17, 18, 21), resumo e estados no
repasse (20, 22), texto do repasse pelo horário (15), texto livre para a IA (12),
lembrete (13), repasse por tempo na v1 (14), recontato prometido (15), mínimo de R$ 500
(5) e o clique fora do buffer de 15 s.
"""
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest

from app.agent import pricing
from app.buffer.manager import push_to_buffer
from app.button_flow import effects
from app.button_flow import valeria_arvore as arvore
from app.button_flow import valeria_engine as motor
from app.button_flow import valeria_entrada_anuncio as entrada_anuncio
from app.button_flow import valeria_parados as parados
from app.button_flow import valeria_politica as politica
from app.button_flow import valeria_registry as reg
from app.button_flow import valeria_resumo as resumo_lead
from app.button_flow import valeria_runner as runner
from app.button_flow import valeria_texto_livre as texto_livre
from app.button_flow.engine import Clique, Texto
from app.leads import repasse
from app.webhook.parser import IncomingMessage

from tests.test_valeria_encerramento_2026_09_30 import turno  # noqa: F401 — fixture

BRT = timezone(timedelta(hours=-3))


def _brt(dia: int, hora: int) -> datetime:
    """Novembro/2026: dia 30 é segunda, 27 é sexta, 28 é sábado."""
    return datetime(2026, 11, dia, hora, 0, tzinfo=BRT)


@pytest.fixture
def v1(turno, monkeypatch):  # noqa: F811
    chamadas, codigos, estados = [], [], []

    def _aplicar(efeitos, **kw):
        codigos.append(repasse._motivo_do_turno.get())
        estados.append(repasse.estados_do_turno())
        chamadas.append(kw)
        turno.registro["efeitos"].append(efeitos)
        return True
    monkeypatch.setattr(effects, "aplicar", _aplicar)
    monkeypatch.setattr(runner, "_textos_digitados", lambda _cid: ["quanto custa o kg?"])
    turno.chamadas, turno.codigos, turno.estados = chamadas, codigos, estados
    return turno


# ── Padrão: nada muda com as chaves desligadas ──────────────────────────────
def test_sem_chave_a_arvore_e_o_registry_de_producao(monkeypatch):
    monkeypatch.delenv(arvore.CHAVE_ENV, raising=False)
    monkeypatch.delenv(arvore.CHAVE_TEXTO_HORARIO, raising=False)
    assert arvore.nos() is reg.NOS
    assert arvore.terminais() is reg.TERMINAIS


# ── Árvore de dezembro (decisões 9, 16, 17, 18, 21) ─────────────────────────
@pytest.fixture
def dez(monkeypatch):
    monkeypatch.setenv(arvore.CHAVE_ENV, "on")
    return arvore.nos()


def test_arvore_dez_respeita_os_limites_da_meta(dez):
    for no in dez.values():
        assert len(no.botoes) <= (reg.MAX_LINHAS_LISTA if no.tela == "lista" else reg.MAX_BOTOES), no.id
        for b in no.botoes:
            limite = reg.LIMITE_TITULO_LISTA if no.tela == "lista" else reg.LIMITE_ROTULO_BOTAO
            assert len(b.rotulo) <= limite, (no.id, b.rotulo)
            assert len(b.descricao) <= reg.LIMITE_DESC_LISTA
            assert b.destino in dez or b.destino in reg.TERMINAIS, (no.id, b.destino)


def test_arvore_dez_todo_no_e_alcancavel_a_partir_do_menu(dez):
    vistos, fila = set(), ["N0"]
    while fila:
        atual = fila.pop()
        if atual in vistos or atual not in dez:
            continue
        vistos.add(atual)
        fila.extend(b.destino for b in dez[atual].botoes)
    assert vistos == set(dez)


def test_atacado_mostra_preco_minimo_e_frete_na_segunda_tela(dez):
    assert {b.destino for b in dez["N1"].botoes} == {"NP"}
    np_ = dez["NP"]
    assert all(m in np_.corpo for m in ("{preco}", "{minimo}", "{frete}"))
    assert {b.id: b.destino for b in np_.botoes} == {
        "serve": "N2", "falar_joao": "T_HANDOFF", "nao_agora": "T_ADIAR"}
    texto = runner._resolver(np_.corpo, {**politica.contexto(), "preco": "R$ 28,70"})
    assert "R$ 500" in texto and "a partir de R$ 55" in texto and "{" not in texto


def test_menu_ganha_brinde_e_humano_a_um_toque(dez):
    menu = {b.id: b.destino for b in dez["N0"].botoes}
    # N38: quem pede gente no menu passa antes pela tela de preço (dois toques).
    assert menu["brinde"] == "B1" and menu["pessoa"] == "NH"
    assert dez["N0"].tela == "lista"
    nh = dez["NH"]
    assert {b.id: b.destino for b in nh.botoes} == {"falar_joao": "T_HANDOFF",
                                                    "nao_agora": "T_ADIAR"}
    assert all(m in nh.corpo for m in ("{preco}", "{minimo}", "{frete}"))
    assert nh.ramo == "entrada"      # passar por aqui não faz do lead um lead de atacado
    assert {b.id: b.destino for b in dez["C1"].botoes}["duvida"] == "NH"


def test_brinde_nao_pergunta_cnpj_e_termina_no_joao(dez):
    caminho = ["B1", "B2", "B3"]
    assert all(dez[n].ramo == "atacado" for n in caminho)
    assert all(b.destino != "NC" for n in caminho for b in dez[n].botoes)
    assert {b.id: b.destino for b in dez["B3"].botoes}["sim"] == "T_HANDOFF"
    assert "CPF" in dez["B1"].corpo


def test_private_label_mostra_preco_do_catalogo_e_lote_minimo(dez, monkeypatch):
    produtos = [
        {"sector": "Private Label", "name": "PL 250g embalagem nossa", "price_formatted": "R$ 26,70"},
        {"sector": "Private Label", "name": "PL 250g embalagem do cliente", "price_formatted": "R$ 25,70"},
        {"sector": "Private Label", "name": "PL 500g", "price_formatted": "R$ 47,70"},
        {"sector": "Atacado", "name": "Clássico 250g", "price_formatted": "R$ 28,70"},
    ]
    monkeypatch.setattr("app.agent.catalog._fetch_active_products", lambda: produtos)
    assert runner.faixa_pl_do_catalogo() == "a partir de R$ 25,70 o pacote de 250 g"
    p4 = dez["P4"]
    texto = runner._resolver(p4.corpo, runner._contexto_de_envio(p4, motor.Decisao(proximo_no="P4")))
    assert "a partir de R$ 25,70 o pacote de 250 g, em lote mínimo de 100 unidades." in texto
    assert "sai do catálogo" not in texto and "{" not in texto


def test_private_label_sem_catalogo_corta_a_linha_de_preco(dez, monkeypatch):
    def _fora():
        raise RuntimeError("catálogo fora")
    monkeypatch.setattr("app.agent.catalog._fetch_active_products", _fora)
    p4 = dez["P4"]
    texto = runner._resolver(p4.corpo, runner._contexto_de_envio(p4, motor.Decisao(proximo_no="P4")))
    assert "lote mínimo" not in texto and "{" not in texto
    assert texto.endswith("gostaria de ser encaminhado ao vendedor?")


# ── Quem pede humano antes de ver preço (Rodada 2, N38 e N4) ────────────────
@pytest.mark.parametrize("no,estado,esperado", [
    ("N0", {}, "NH"),                                         # sem ramo
    ("C1", {"ramo": "consumo"}, "NH"),
    ("N1", {"ramo": "atacado"}, "NP"),
    ("P2", {"ramo": "private_label"}, "P4"),
    ("B1", {"ramo": "atacado"}, "B3"),
    ("E2", {"ramo": "exportacao"}, None),                     # Arthur: sem preço a mostrar
    ("N5", {"ramo": "atacado"}, None),                        # já está vendo preço
    ("N3", {"ramo": "atacado", "respostas": [{"no": "NP", "id": "serve"}]}, None),
])
def test_tela_de_preco_de_quem_pede_humano(no, estado, esperado):
    assert arvore.tela_de_preco(no, estado) == esperado


def test_texto_atendente_antes_do_preco_mostra_o_preco_e_nao_repassa(dez):
    d = motor.decidir("P2", Texto("quero falar com atendente"), {"ramo": "private_label"},
                      dez, reg.TERMINAIS, humano_a_um_toque=True,
                      tela_de_preco=arvore.tela_de_preco)
    assert d.proximo_no == "P4" and d.pediu_humano is True
    assert d.efeitos.handoff is False and d.marcar_nudge is False


def test_texto_atendente_depois_do_preco_vai_direto_ao_vendedor(dez):
    d = motor.decidir("N5", Texto("quero falar com atendente"), {"ramo": "atacado"},
                      dez, reg.TERMINAIS, humano_a_um_toque=True,
                      tela_de_preco=arvore.tela_de_preco)
    assert d.proximo_no == "T_HANDOFF" and d.motivo_codigo == "pediu_vendedor"


@pytest.mark.asyncio
async def test_pessoa_no_menu_em_dois_toques_chega_ao_joao_sem_virar_atacado(v1, monkeypatch):
    monkeypatch.setenv(arvore.CHAVE_ENV, "on")
    estado = await v1("Falar com uma pessoa", payload="pessoa", no="N0")
    assert estado["node"] == "NH" and "ramo" not in estado
    assert v1.registro["efeitos"] == [] or v1.registro["efeitos"][-1].handoff is False
    estado = await v1("Falar com o João", payload="falar_joao")
    assert estado["node"] == "T_HANDOFF"
    assert v1.chamadas[-1]["ramo"] is None            # effects põe o card em João - Atacado
    assert v1.estados[-1] == {"qualificado": False, "pediu_humano": True}


@pytest.mark.asyncio
async def test_atendente_digitado_no_private_label_fica_marcado_ate_o_repasse(v1, monkeypatch):
    monkeypatch.setenv(arvore.CHAVE_ENV, "on")
    v1.conversa["flow_state"] = {"flow": reg.FLOW_ID, "node": "P2", "nudges": 0,
                                 "ramo": "private_label"}
    estado = await v1("quero falar com um atendente")
    assert estado["node"] == "P4" and estado["nudges"] == 0
    estado = await v1("Sim, quero falar", payload="sim")
    assert estado["node"] == "T_HANDOFF_PL"
    assert v1.estados[-1]["pediu_humano"] is True and v1.estados[-1]["qualificado"] is False


@pytest.mark.asyncio
async def test_arvore_dez_atacado_passa_pela_tela_de_preco_e_qualifica(v1, monkeypatch):
    monkeypatch.setenv(arvore.CHAVE_ENV, "on")
    t = v1
    await t("Pro meu negócio", payload="negocio", no="N0")
    estado = await t("Cafeteria", payload="cafeteria")
    assert estado["node"] == "NP" and estado["ramo"] == "atacado"
    estado = await t("Serve pra mim", payload="serve")
    assert estado["node"] == "N2"
    await t("30 a 100 kg", payload="ate100")
    await t("Sim, tenho CNPJ", payload="cnpj")
    await t("Quero trocar", payload="trocar")
    await t("Este mês ou o outro", payload="mes")
    estado = await t("Sim, quero falar", payload="sim")
    assert estado["node"] == "T_HANDOFF"
    assert t.estados[-1]["qualificado"] is True and t.estados[-1]["pediu_humano"] is False
    assert t.estados[-1]["criterios"] == {
        "tipo_negocio": "Cafeteria", "pedido_500": True, "preco_ok": True,
        "prazo": "Este mês ou o outro", "cnpj_ou_mei": True}
    assert "Preço e mínimo: Serve pra mim" in t.chamadas[-1]["resumo"]


@pytest.mark.asyncio
async def test_arvore_dez_brinde_chega_ao_joao_como_atacado_sem_cnpj(v1, monkeypatch):
    monkeypatch.setenv(arvore.CHAVE_ENV, "on")
    t = v1
    estado = await t("Pra brinde", payload="brinde", no="N0")
    assert estado["node"] == "B1" and estado["ramo"] == "atacado"
    await t("50 a 200", payload="ate200")
    estado = await t("Próximos 15 dias", payload="dias15")
    assert estado["node"] == "B3"
    estado = await t("Sim, quero falar", payload="sim")
    assert estado["node"] == "T_HANDOFF"
    assert t.chamadas[-1]["ramo"] == "atacado"
    assert t.estados[-1]["qualificado"] is True


@pytest.mark.asyncio
async def test_no_da_arvore_nova_segue_funcionando_se_a_chave_for_desligada(v1, monkeypatch):
    """Lead parado na NP quando a chave volta para off: a tela continua valendo para
    ele (senão cairia em T_HUMANO, que é mudo) e o clique segue o caminho declarado."""
    monkeypatch.delenv(arvore.CHAVE_ENV, raising=False)
    v1.conversa["flow_state"] = {"flow": reg.FLOW_ID, "node": "NP", "nudges": 0,
                                 "ramo": "atacado"}
    estado = await v1("Serve pra mim", payload="serve")
    assert estado["node"] == "N2"


# ── Humano a um toque e "é robô?" (decisão 21) ──────────────────────────────
@pytest.mark.parametrize("texto", ["quero falar com atendente", "tem vendedor?",
                                   "prefiro um humano", "posso falar com alguém"])
def test_pedido_de_gente_vai_direto_ao_vendedor_do_ramo(texto):
    d = motor.decidir("P2", Texto(texto), {"ramo": "private_label"}, reg.NOS,
                      reg.TERMINAIS, humano_a_um_toque=True)
    assert d.proximo_no == "T_HANDOFF_PL" and d.motivo_codigo == "pediu_vendedor"
    assert d.efeitos.handoff is True


def test_sem_a_chave_o_pedido_de_gente_segue_virando_reoferta():
    d = motor.decidir("P2", Texto("quero falar com atendente"), {}, reg.NOS, reg.TERMINAIS)
    assert d.marcar_nudge is True and d.proximo_no == "P2"


@pytest.mark.parametrize("texto", ["isso é um robô?", "é bot?", "atendimento automático?"])
def test_pergunta_se_e_robo_recebe_a_verdade_e_os_botoes(texto):
    d = motor.decidir("N5", Texto(texto), {}, reg.NOS, reg.TERMINAIS,
                      humano_a_um_toque=True)
    assert d.proximo_no == "N5" and d.mensagem.corpo == motor.CORPO_SOU_VIRTUAL
    assert d.mensagem.botoes == reg.NOS["N5"].botoes
    assert d.sem_foto is True and d.efeitos.handoff is False
    assert "assistente virtual" in d.mensagem.corpo


@pytest.mark.parametrize("texto", ["aperto qual botão?", "quero o robusta", "ok"])
def test_palavra_parecida_nao_e_pergunta_de_robo(texto):
    assert motor.pergunta_se_e_robo(texto) is False


# ── Resumo e estados (decisões 20 e 22) ─────────────────────────────────────
def _r(*pares):
    return [{"no": n, "id": i, "rotulo": i} for n, i in pares]


def test_atacado_completo_com_cnpj_e_prazo_qualifica():
    r = _r(("N1", "cafeteria"), ("NP", "serve"), ("N2", "ate100"), ("NC", "mei"),
           ("N3", "trocar"), ("N4", "dias15"), ("N5", "sim"))
    e = resumo_lead.estados(r, "fim_dos_botoes")
    assert e["qualificado"] is True and e["pediu_humano"] is False
    assert e["criterios"]["cnpj_ou_mei"] is True


@pytest.mark.parametrize("falta", [("N4", "sem_data"), ("NC", "sem_cnpj")])
def test_sem_prazo_com_data_ou_sem_cnpj_e_repassado_mas_nao_qualificado(falta):
    base = {"N1": "cafeteria", "N2": "ate100", "NC": "cnpj", "N4": "dias15", "N5": "sim"}
    base[falta[0]] = falta[1]
    assert resumo_lead.qualifica(_r(*base.items())) is False


def test_brinde_qualifica_sem_cnpj():
    r = _r(("B1", "ate200"), ("B2", "mes"), ("B3", "sim"))
    assert resumo_lead.qualifica(r) is True
    # Contrato com a F6: no brinde e no private label a chave fica None (não se aplica).
    assert resumo_lead.criterios(r)["cnpj_ou_mei"] is None
    pl = _r(("P1", "tenho_marca"), ("P2", "ate500"), ("P3", "dias30"), ("P4", "sim"))
    assert resumo_lead.criterios(pl)["cnpj_ou_mei"] is None
    assert resumo_lead.criterios(_r(("N1", "cafeteria"))) is None


def test_marca_propria_qualifica_com_lote_prazo_e_aceite():
    assert resumo_lead.qualifica(_r(("P1", "tenho_marca"), ("P2", "ate500"),
                                    ("P3", "dias30"), ("P4", "sim"))) is True
    assert resumo_lead.qualifica(_r(("P1", "tenho_graos"))) is False


def test_quem_pede_gente_passa_marcado_e_nao_qualifica_sozinho():
    r = _r(("N1", "cafeteria"), ("NP", "pessoa"))
    assert resumo_lead.estados(r, "fim_dos_botoes") == {"qualificado": False,
                                                        "pediu_humano": True}
    assert resumo_lead.estados([], "ruido")["pediu_humano"] is True


def test_resumo_diz_o_que_respondeu_o_que_digitou_e_o_estado():
    r = [{"no": "N1", "id": "cafeteria", "rotulo": "Cafeteria"},
         {"no": "N2", "id": "ate100", "rotulo": "30 a 100 kg"}]
    texto = resumo_lead.resumo(r, ["quanto custa o kg?"], "atacado", "pediu_vendedor")
    assert "Negócio: Cafeteria" in texto and "Volume: 30 a 100 kg" in texto
    assert "“quanto custa o kg?”" in texto
    assert "repassado sem qualificar, PEDIU HUMANO" in texto
    assert resumo_lead.resumo([], [], None) == ""


def test_clique_repetido_no_mesmo_no_substitui_a_resposta():
    estado = {"respostas": _r(("N1", "cafeteria"))}
    novo = resumo_lead.com_resposta(estado, "N1", "loja", "Loja ou empório")
    assert novo == [{"no": "N1", "id": "loja", "rotulo": "Loja ou empório"}]
    assert resumo_lead.respostas_do({"respostas": "lixo"}) == []


@pytest.mark.asyncio
async def test_turnos_guardam_as_respostas_e_o_repasse_leva_ramo_resumo_e_estados(v1):
    t = v1
    await t("Pro meu negócio", payload="negocio", no="N0")
    await t("Cafeteria", payload="cafeteria")
    await t("30 a 100 kg", payload="ate100")
    await t("Sou MEI", payload="mei")
    await t("Quero trocar", payload="trocar")
    estado = await t("Próximos 15 dias", payload="dias15")
    assert [r["no"] for r in estado["respostas"]] == ["N0", "N1", "N2", "NC", "N3", "N4"]
    estado = await t("Sim, quero falar", payload="sim")
    assert estado["node"] == "T_HANDOFF"
    kw = t.chamadas[-1]
    assert kw["ramo"] == "atacado"
    assert "Negócio: Cafeteria" in kw["resumo"] and "quanto custa o kg?" in kw["resumo"]
    assert "QUALIFICADO pela regra" in kw["resumo"]
    assert t.estados[-1]["qualificado"] is True and t.estados[-1]["pediu_humano"] is False


@pytest.mark.asyncio
async def test_duvida_do_consumo_passa_como_pediu_humano(v1):
    await v1("Tenho uma dúvida", payload="duvida", no="C1")
    assert v1.estados[-1] == {"qualificado": False, "pediu_humano": True}
    assert v1.chamadas[-1]["ramo"] == "consumo"


# ── Texto do repasse pelo horário (decisões 15 e 27) ────────────────────────
@pytest.mark.parametrize("agora,esperado", [
    (_brt(30, 11), "em alguns minutos"),           # segunda, dentro de 10h–16h
    (_brt(30, 8), "hoje a partir das 10h"),        # segunda cedo
    (_brt(30, 19), "amanhã a partir das 10h"),     # segunda à noite
    (_brt(27, 17), "na segunda a partir das 10h"),  # sexta depois das 16h
    (_brt(28, 11), "na segunda a partir das 10h"),  # sábado
])
def test_quando_o_vendedor_chama_diz_a_verdade(agora, esperado):
    assert esperado in politica.quando_o_vendedor_chama(agora)


def test_terminal_de_repasse_usa_o_horario_so_com_a_chave(monkeypatch):
    assert "em instantes" in arvore.terminais()["T_HANDOFF"].corpo
    monkeypatch.setenv(arvore.CHAVE_TEXTO_HORARIO, "on")
    corpo = arvore.terminais()["T_HANDOFF"].corpo
    assert "em instantes" not in corpo
    texto = runner._resolver(corpo, politica.contexto(_brt(28, 11)))
    assert texto.endswith("ele te chama na segunda a partir das 10h")


# ── Pular o menu pelo anúncio (decisão 18) ──────────────────────────────────
def test_anuncio_mapeado_entra_direto_no_ramo(monkeypatch):
    assert entrada_anuncio.entrada_do_anuncio({"meta_ad_id": "123"}, "oi") is None
    monkeypatch.setenv(entrada_anuncio.ENV_ANUNCIO, '{"123": "N1", "999": "N0"}')
    monkeypatch.setenv(entrada_anuncio.ENV_FRASE, '{"Quero café com a minha marca": "P1"}')
    assert entrada_anuncio.entrada_do_anuncio({"meta_ad_id": "123"}, "oi") == "N1"
    assert entrada_anuncio.entrada_do_anuncio({"meta_ad_id": "999"}, "oi") is None
    assert entrada_anuncio.entrada_do_anuncio({}, "quero cafe com a minha marca!") == "P1"
    d = runner._decidir(None, Texto("oi"), {}, reg.NOS, reg.TERMINAIS, None,
                        entrada_do_anuncio="N1")
    assert d.proximo_no == "N1" and d.mensagem.botoes == reg.NOS["N1"].botoes


@pytest.mark.parametrize("texto,esperado", [
    ("Oi! Quero o café de vocês pra revender. Meu negócio é uma cafeteria em BH", "N1"),
    ("oi quero o cafe de voces pra revender", "N1"),               # apagou o fim
    ("OI!  QUERO O CAFÉ DE VOCÊS PRA REVENDER, tenho empório", "N1"),
    ("Oi! Quero café com a minha marca. Meu negócio é", "P1"),
    ("Oi! Quero café", None),                                       # só o começo comum
    ("Bom dia, oi! quero o café de vocês pra revender", None),      # não começa com a frase
    ("oi", None),
])
def test_frase_aberta_do_anuncio_casa_pelo_comeco(monkeypatch, texto, esperado):
    monkeypatch.setenv(entrada_anuncio.ENV_FRASE, (
        '{"Oi! Quero o café de vocês pra revender": "N1",'
        ' "Oi! Quero café com a minha marca": "P1", "oi": "N1"}'))
    assert entrada_anuncio.entrada_do_anuncio({}, texto) == esperado


def test_json_invalido_no_mapa_de_anuncios_nao_quebra(monkeypatch):
    monkeypatch.setenv(entrada_anuncio.ENV_ANUNCIO, "{quebrado")
    assert entrada_anuncio.entrada_do_anuncio({"meta_ad_id": "123"}, "oi") is None


# ── Texto livre para a IA (decisão 12) ──────────────────────────────────────
@pytest.mark.asyncio
async def test_ia_fica_muda_sem_chave_e_sem_politica(monkeypatch, tmp_path):
    with patch("app.button_flow.valeria_texto_livre.generate", new_callable=AsyncMock) as g:
        assert await texto_livre.responder("quanto custa?", ramo="atacado", lead_id="l") is None
        monkeypatch.setenv(texto_livre.CHAVE_ENV, "on")
        monkeypatch.setattr(texto_livre, "ARQUIVO_POLITICA", tmp_path / "nao_existe.md")
        assert await texto_livre.responder("quanto custa?", ramo="atacado", lead_id="l") is None
    g.assert_not_called()


@pytest.fixture
def ia(monkeypatch, tmp_path):
    arquivo = tmp_path / "politica_b2b.md"
    arquivo.write_text("Pedido mínimo do atacado: R$ 500.", encoding="utf-8")
    monkeypatch.setenv(texto_livre.CHAVE_ENV, "on")
    monkeypatch.setattr(texto_livre, "ARQUIVO_POLITICA", arquivo)
    monkeypatch.setattr(texto_livre, "_precos", lambda _ramo: "- Clássico 250g: R$ 28,70")
    monkeypatch.setattr(texto_livre._llm_comum, "budget_estourado", lambda *_a: False)
    monkeypatch.setattr(texto_livre._llm_comum, "contabilizar", lambda *a, **k: None)
    with patch("app.button_flow.valeria_texto_livre.generate", new_callable=AsyncMock) as g:
        yield g


@pytest.mark.asyncio
async def test_ia_responde_com_a_politica_no_prompt(ia):
    ia.return_value.text = "o pedido mínimo é de R$ 500"
    resposta = await texto_livre.responder("qual o mínimo?", ramo="atacado", lead_id="l")
    assert resposta == "o pedido mínimo é de R$ 500"
    sistema = ia.call_args.kwargs["system_instruction"]
    assert "R$ 500" in sistema and "Clássico 250g" in sistema
    assert "tools" not in ia.call_args.kwargs


@pytest.mark.asyncio
@pytest.mark.parametrize("saida", ["NAO_SEI", "nao_sei.", "", None])
async def test_ia_sem_resposta_devolve_none(ia, saida):
    ia.return_value.text = saida
    assert await texto_livre.responder("e o tempo aí?", ramo=None, lead_id="l") is None


@pytest.mark.asyncio
async def test_erro_da_ia_nao_sobe(ia):
    ia.side_effect = RuntimeError("gemini fora")
    assert await texto_livre.responder("quanto custa?", ramo="atacado", lead_id="l") is None


def test_audio_e_foto_nao_vao_para_a_ia():
    assert texto_livre.e_pergunta_em_texto("quanto custa?", None) is True
    assert texto_livre.e_pergunta_em_texto("[audio: media_url=x]", "audio") is False
    assert texto_livre.e_pergunta_em_texto("quanto custa?", "audio") is False


@pytest.mark.asyncio
async def test_resposta_da_ia_sai_na_mesma_tela_sem_gastar_reoferta(v1, monkeypatch):
    monkeypatch.setenv(texto_livre.CHAVE_ENV, "on")
    monkeypatch.setattr(texto_livre, "responder",
                        AsyncMock(return_value="gira em torno de R$ 28,70 a unidade"))
    v1.conversa["flow_state"] = {"flow": reg.FLOW_ID, "node": "N2", "nudges": 0,
                                 "ramo": "atacado"}
    estado = await v1("quanto custa o de 250g?")
    assert estado["node"] == "N2" and estado["nudges"] == 0
    assert estado["respostas_ia"] == 1
    enviado = v1.registro["enviadas"][-1] if "enviadas" in v1.registro else None
    if enviado is not None:
        assert "R$ 28,70" in str(enviado)


@pytest.mark.asyncio
async def test_sem_resposta_da_ia_a_reoferta_de_sempre(v1, monkeypatch):
    monkeypatch.setenv(texto_livre.CHAVE_ENV, "on")
    monkeypatch.setattr(texto_livre, "responder", AsyncMock(return_value=None))
    v1.conversa["flow_state"] = {"flow": reg.FLOW_ID, "node": "N2", "nudges": 0}
    estado = await v1("blz")
    assert estado["node"] == "N2" and estado["nudges"] == 1
    assert "respostas_ia" not in estado


def test_teto_de_respostas_da_ia_devolve_o_lead_a_reoferta(monkeypatch):
    monkeypatch.setenv(texto_livre.CHAVE_ENV, "on")
    d = motor.decidir("N2", Texto("e o frete?"), {}, reg.NOS, reg.TERMINAIS)
    assert runner._cabe_resposta_da_ia(d, Texto("e o frete?"), {}, "e o frete?", None)
    cheio = {"respostas_ia": texto_livre.TETO_RESPOSTAS}
    assert not runner._cabe_resposta_da_ia(d, Texto("e o frete?"), cheio, "e o frete?", None)


# ── Lembretes (decisão 13) ──────────────────────────────────────────────────
@pytest.mark.parametrize("horas,enviados,hora_local,esperado", [
    (1.0, 0, 11, None),      # cedo demais
    (3.5, 0, 11, 1),
    (3.5, 1, 11, None),      # o 1º já saiu
    (21.0, 1, 11, 2),
    (21.0, 0, 11, 2),        # o 1º caiu de madrugada: o 2º ainda sai
    (21.0, 2, 11, None),
    (23.8, 1, 11, None),     # janela de 24 h fechando
    (3.5, 0, 23, None),      # fora de 8h–21h
    (None, 0, 11, None),
])
def test_qual_lembrete_cabe(horas, enviados, hora_local, esperado):
    assert parados.toque_devido(horas, enviados, _brt(30, hora_local)) == esperado


def test_lembrete_repete_a_pergunta_da_tela():
    corpo = parados.corpo_do_lembrete(1, reg.NOS["N0"])
    assert corpo.startswith(parados.CORPO_LEMBRETE[1])
    assert corpo.endswith("o café é pra qual caso?")


def test_tela_de_oferta_sai_do_lembrete_quando_o_repasse_por_tempo_esta_ligado(monkeypatch):
    assert "N5" in parados.nos_de_lembrete()
    monkeypatch.setenv(parados.ENV_REPASSE, "on")
    nos = parados.nos_de_lembrete()
    assert not (set(nos) & arvore.NOS_DE_OFERTA) and "N0" in nos


@pytest.mark.asyncio
async def test_rotinas_de_quem_parou_nascem_desligadas(monkeypatch):
    for chave in (parados.ENV_REPASSE, parados.ENV_LEMBRETE, parados.ENV_RECONTATO):
        monkeypatch.delenv(chave, raising=False)
    with patch("app.button_flow.valeria_parados.get_supabase") as sb:
        assert await parados.varrer() == {"repasses": 0, "lembretes": 0, "recontatos": 0}
    sb.assert_not_called()


@pytest.mark.asyncio
async def test_recontato_ligado_sem_template_nao_envia(monkeypatch):
    monkeypatch.setenv(parados.ENV_RECONTATO, "on")
    monkeypatch.delenv(parados.ENV_RECONTATO_TEMPLATE, raising=False)
    with patch("app.button_flow.valeria_parados.get_supabase") as sb:
        assert await parados.cumprir_recontatos() == 0
    sb.assert_not_called()


def _conv(node: str, **estado) -> dict:
    return {"id": "c1", "channel_id": "canal", "stage": None,
            "flow_state": {"flow": reg.FLOW_ID, "node": node, "nudges": 0, **estado}}


@pytest.fixture
def parado(monkeypatch):
    """Rotinas de quem parou com banco, catálogo e envio simulados."""
    lead = {"id": "lead-1", "phone": "5534999990000", "name": "Ana", "metadata": {}}
    provider = AsyncMock()
    provider.send_text.return_value = {"messages": [{"id": "wamid.1"}]}
    provider.send_interactive_buttons.return_value = {"messages": [{"id": "wamid.2"}]}
    provider.send_interactive_list.return_value = {"messages": [{"id": "wamid.3"}]}
    aplicados = []

    def _aplicar(efeitos, **kw):
        aplicados.append({"efeitos": efeitos, **kw,
                          "codigo": repasse._motivo_do_turno.get()})
        return True
    monkeypatch.setattr(effects, "aplicar", _aplicar)
    monkeypatch.setattr(parados, "_guardas", AsyncMock(return_value=None))
    monkeypatch.setattr(parados, "_travar_repasse", lambda *a: True)
    monkeypatch.setattr(parados, "_travar_lembrete", lambda *a: True)
    monkeypatch.setattr(runner, "_carregar_conteudo",
                        lambda: (reg.NOS, reg.TERMINAIS, None, None, {}))
    monkeypatch.setattr(runner, "_textos_digitados", lambda _cid: [])
    monkeypatch.setattr(runner, "preco_do_no", lambda _no: "R$ 28,70")
    monkeypatch.setattr(runner, "_persistir_mensagem", AsyncMock())
    monkeypatch.setattr(runner, "_persistir_estado", AsyncMock())
    monkeypatch.setattr(runner, "_enviar_cartao", AsyncMock())
    monkeypatch.setattr(runner, "resolve_send_target", lambda lead, fone: fone)
    return type("P", (), {"lead": lead, "provider": provider, "aplicados": aplicados})


@pytest.mark.asyncio
async def test_quem_parou_na_oferta_vai_ao_joao_com_motivo_automatico(parado):
    conv = _conv("N5", ramo="atacado",
                 respostas=[{"no": "N1", "id": "cafeteria", "rotulo": "Cafeteria"}])
    ok = await parados.repassar_parado(lead=parado.lead, conversation=conv, channel={},
                                       provider=parado.provider, horas=3.2)
    assert ok is True
    kw = parado.aplicados[0]
    assert kw["efeitos"].handoff is True and kw["ramo"] == "atacado"
    assert kw["codigo"] == repasse.MOTIVO_AUTOMATICO
    assert kw["motivo_texto"] == "repasse automático — parado há 3h em N5"
    assert "Negócio: Cafeteria" in kw["resumo"]
    texto = parado.provider.send_text.call_args.args[1]
    assert "João Brás" in texto and "{" not in texto
    runner._enviar_cartao.assert_awaited_once()
    assert runner._persistir_estado.call_args.args[2]["node"] == "T_HANDOFF"


@pytest.mark.asyncio
async def test_quem_parou_no_meio_nao_e_repassado_por_tempo(parado):
    ok = await parados.repassar_parado(lead=parado.lead, conversation=_conv("N2"),
                                       channel={}, provider=parado.provider, horas=3)
    assert ok is False and parado.aplicados == []
    parado.provider.send_text.assert_not_called()


@pytest.mark.asyncio
async def test_lembrete_reenvia_a_tela_sem_foto_e_sem_repassar(parado):
    ok = await parados.lembrar_parado(lead=parado.lead, conversation=_conv("N5"),
                                      channel={}, provider=parado.provider, toque=1)
    assert ok is True and parado.aplicados == []
    args, kwargs = parado.provider.send_interactive_buttons.call_args
    assert args[1].startswith(parados.CORPO_LEMBRETE[1])
    assert kwargs["image_url"] is None
    assert [par[0] for par in args[2]] == [b.id for b in reg.NOS["N5"].botoes]


@pytest.mark.asyncio
async def test_lembrete_respeita_as_guardas_do_turno(parado, monkeypatch):
    monkeypatch.setattr(parados, "_guardas", AsyncMock(return_value="humano no controle"))
    ok = await parados.lembrar_parado(lead=parado.lead, conversation=_conv("N0"),
                                      channel={}, provider=parado.provider, toque=1)
    assert ok is False
    parado.provider.send_interactive_list.assert_not_called()


@pytest.mark.asyncio
async def test_quem_volta_a_falar_zera_os_lembretes(v1):
    v1.conversa["flow_state"] = {"flow": reg.FLOW_ID, "node": "N1", "nudges": 0,
                                 "ramo": "atacado", "lembretes": 2}
    estado = await v1("Cafeteria", payload="cafeteria")
    assert estado["node"] == "N2" and "lembretes" not in estado


# ── Mínimo de R$ 500 (decisão 5) ────────────────────────────────────────────
def test_pedido_minimo_do_atacado_e_500_em_todas_as_regioes():
    assert {r.pedido_minimo for r in pricing.FREIGHT_TABLE.values()} == {500.0}
    assert politica.PEDIDO_MINIMO == "R$ 500"


# ── Clique fora do buffer de 15 s ───────────────────────────────────────────
def _msg(tipo: str, texto: str = "oi", metadata=None) -> IncomingMessage:
    return IncomingMessage(
        from_number="5511999999999", remote_jid="5511999999999@s.whatsapp.net",
        message_id="wamid.x", timestamp="1", type=tipo, text=texto,
        channel_id="chan", metadata=metadata)


@pytest.mark.asyncio
async def test_clique_abre_o_buffer_com_espera_curta(fake_redis, monkeypatch):
    monkeypatch.setattr("app.buffer.manager.settings.buffer_click_timeout", 2, raising=False)
    await fake_redis.set("config:buffer_enabled", "1")
    ttls = {}
    original = fake_redis.set

    async def _set(chave, valor, ex=None, **kw):
        ttls[chave] = ex
        return await original(chave, valor, ex=ex, **kw)
    with patch("app.buffer.manager.asyncio.create_task") as tarefa, \
         patch("app.buffer.manager._wait_and_flush", new=lambda *a: None), \
         patch.object(fake_redis, "exists", AsyncMock(return_value=0)), \
         patch.object(fake_redis, "set", _set):
        await push_to_buffer(fake_redis, _msg("button", "Cafeteria", {"payload": "cafeteria"}))
    assert ttls["buffer:5511999999999:chan:lock"] == 2
    tarefa.assert_called_once()


@pytest.mark.asyncio
async def test_clique_encurta_um_buffer_ja_aberto(fake_redis, monkeypatch):
    monkeypatch.setattr("app.buffer.manager.settings.buffer_click_timeout", 2, raising=False)
    await fake_redis.set("config:buffer_enabled", "1")
    expirados = []

    async def _expire(chave, ttl):
        expirados.append((chave, ttl))
    with patch("app.buffer.manager.asyncio.create_task") as tarefa, \
         patch.object(fake_redis, "exists", AsyncMock(return_value=1)), \
         patch.object(fake_redis, "expire", _expire):
        await push_to_buffer(fake_redis, _msg("button", "Cafeteria", {"payload": "cafeteria"}))
    assert expirados == [("buffer:5511999999999:chan:lock", 2)]
    tarefa.assert_not_called()


@pytest.mark.asyncio
async def test_texto_continua_esperando_os_15_segundos(fake_redis, monkeypatch):
    monkeypatch.setattr("app.buffer.manager.settings.buffer_base_timeout", 15)
    await fake_redis.set("config:buffer_enabled", "1")
    ttls = {}
    original = fake_redis.set

    async def _set(chave, valor, ex=None, **kw):
        ttls[chave] = ex
        return await original(chave, valor, ex=ex, **kw)
    with patch("app.buffer.manager.asyncio.create_task"), \
         patch("app.buffer.manager._wait_and_flush", new=lambda *a: None), \
         patch.object(fake_redis, "exists", AsyncMock(return_value=0)), \
         patch.object(fake_redis, "set", _set):
        await push_to_buffer(fake_redis, _msg("text", "quanto custa?"))
    assert ttls["buffer:5511999999999:chan:lock"] == 15
