"""S17 (07/12/2026): gravação das respostas da pesquisa de perda e do NPS.

A linha aberta em `pesquisa_respostas` é o estado: a resposta que chega depois do envio é
casada com ela. Tudo fail-soft (erro de banco nunca derruba o inbound) e nada aqui envia.
"""
from __future__ import annotations

from datetime import date, datetime, timezone

from app.button_flow import pesquisa_perda as pp
from app.pesquisas import gravacao as g

AGORA = datetime(2026, 12, 7, 18, 0, tzinfo=timezone.utc)  # 15h em Brasília


class _Q:
    def __init__(self, sb, tabela):
        self.sb, self.tabela, self.op, self.payload, self.filtros = sb, tabela, "select", None, []

    def select(self, *_a, **_k):
        self.op = "select"
        return self

    def insert(self, payload):
        self.op, self.payload = "insert", payload
        return self

    def update(self, payload):
        self.op, self.payload = "update", payload
        return self

    def __getattr__(self, nome):  # eq, lt, gte, is_, order, limit…
        def filtro(*args, **_k):
            self.filtros.append((nome, *args))
            return self
        return filtro

    def execute(self):
        if self.sb.falha:
            raise RuntimeError("banco fora")
        self.sb.ops.append((self.tabela, self.op, self.payload, tuple(self.filtros)))
        if self.op == "select":
            return type("R", (), {"data": self.sb.dados.get(self.tabela, [])})()
        if self.op == "insert":
            return type("R", (), {"data": [{"id": "nova", **(self.payload or {})}]})()
        return type("R", (), {"data": [self.payload]})()


class FakeSB:
    def __init__(self, dados=None, falha=False):
        self.dados, self.ops, self.falha = dados or {}, [], falha

    def table(self, nome):
        return _Q(self, nome)

    def de(self, tabela, op):
        return [o for o in self.ops if o[0] == tabela and o[1] == op]


def _aberta(**extra):
    base = {"id": "P1", "lead_id": "L1", "deal_id": "D1", "tipo": "perda", "status": "enviada",
            "no_atual": pp.NO_INICIO, "escolha": None, "respondida_em": None}
    base.update(extra)
    return base


# ── abrir / achar a aberta ──────────────────────────────────────────────────
def test_abrir_grava_linha_enviada():
    sb = FakeSB()
    assert g.abrir("L1", "perda", template="joao_pesquisa_perda", ocasiao="piloto",
                   deal_id="D1", vendedor_id="V1", agora=AGORA, sb=sb) == "nova"
    (_, _, linha, _), = sb.de("pesquisa_respostas", "insert")
    assert linha["status"] == "enviada" and linha["tipo"] == "perda"
    assert linha["no_atual"] == pp.NO_INICIO and linha["enviada_em"] == AGORA.isoformat()
    assert linha["ocasiao"] == "piloto" and linha["vendedor_id"] == "V1"


def test_abrir_nps_comeca_esperando_a_nota_pela_valeria():
    sb = FakeSB()
    g.abrir("L1", "nps", template="valeria_nps_atacado", ocasiao="pos_venda", segmento="atacado",
            agora=AGORA, sb=sb)
    linha = sb.de("pesquisa_respostas", "insert")[0][2]
    assert linha["no_atual"] == g.NO_NOTA and linha["segmento"] == "atacado"
    assert linha["canal"] == "valeria"


def test_abrir_perda_sai_pelo_joao():
    sb = FakeSB()
    g.abrir("L1", "perda", template="joao_pesquisa_perda", ocasiao="lote", agora=AGORA, sb=sb)
    linha = sb.de("pesquisa_respostas", "insert")[0][2]
    assert linha["canal"] == "joao" and linha["segmento"] is None


def test_nps_com_template_do_joao_nao_abre():
    sb = FakeSB()
    assert g.abrir("L1", "nps", template="nps_semestral", ocasiao="pos_venda", segmento="atacado",
                   agora=AGORA, sb=sb) is None
    assert g.abrir("L1", "nps", template="valeria_nps_atacado", ocasiao="pos_venda",
                   segmento="private_label", agora=AGORA, sb=sb) is None  # template do outro segmento
    assert sb.ops == []
    assert g.CANAL_POR_TIPO["nps"] == "valeria"


def test_nps_sem_segmento_nao_abre():
    sb = FakeSB()
    assert g.abrir("L1", "nps", template="x", ocasiao="pos_venda", agora=AGORA, sb=sb) is None
    assert g.abrir("L1", "nps", template="x", ocasiao="pos_venda", segmento="consumo",
                   agora=AGORA, sb=sb) is None
    assert sb.ops == []


def test_abrir_recusa_tipo_desconhecido():
    sb = FakeSB()
    assert g.abrir("L1", "satisfacao", template="x", ocasiao="lote", agora=AGORA, sb=sb) is None
    assert sb.ops == []


def test_pesquisa_aberta_so_dos_ultimos_7_dias():
    sb = FakeSB({"pesquisa_respostas": [_aberta()]})
    assert g.pesquisa_aberta("L1", agora=AGORA, sb=sb)["id"] == "P1"
    (_, _, _, filtros), = sb.de("pesquisa_respostas", "select")
    assert ("eq", "status", "enviada") in filtros and ("eq", "lead_id", "L1") in filtros
    assert ("gte", "enviada_em", datetime(2026, 11, 30, 18, 0, tzinfo=timezone.utc).isoformat()) in filtros


def test_pesquisa_aberta_fail_soft():
    assert g.pesquisa_aberta("L1", agora=AGORA, sb=FakeSB(falha=True)) is None
    assert g.pesquisa_aberta("L1", agora=AGORA, sb=FakeSB()) is None


# ── perda ───────────────────────────────────────────────────────────────────
def _update(sb):
    (_, _, payload, filtros), = sb.de("pesquisa_respostas", "update")
    assert ("eq", "id", "P1") in filtros
    return payload


def test_quero_comprar_fecha_e_marca_volta():
    sb = FakeSB()
    d = pp.decidir(pp.NO_INICIO, payload="Ainda quero comprar")
    assert g.gravar_perda(_aberta(), d, agora=AGORA, sb=sb)
    up = _update(sb)
    assert up["escolha"] == "quero_comprar" and up["quer_voltar"] is True
    assert up["status"] == "respondida" and up["respondida_em"] == AGORA.isoformat()
    assert up["no_atual"] == pp.NO_ENCERRADO
    assert sb.de("deals", "update") == []  # não mexe no motivo do card
    nota = sb.de("lead_notes", "insert")[0][2]
    assert nota["lead_id"] == "L1" and "quer voltar a falar com o João" in nota["content"]


def test_nao_vou_comprar_fica_aberta_no_no_da_lista():
    sb = FakeSB()
    g.gravar_perda(_aberta(), pp.decidir(pp.NO_INICIO, payload="Não vou comprar"), agora=AGORA, sb=sb)
    up = _update(sb)
    assert up["escolha"] == "nao_vou_comprar" and up["no_atual"] == pp.NO_MOTIVO
    assert "status" not in up  # continua aberta até o fim da árvore
    assert up["respondida_em"] == AGORA.isoformat()


def test_motivo_grava_na_linha_e_no_card():
    sb = FakeSB()
    aberta = _aberta(no_atual=pp.NO_MOTIVO, escolha="nao_vou_comprar", respondida_em="x")
    g.gravar_perda(aberta, pp.decidir(pp.NO_MOTIVO, payload="Frete"), agora=AGORA, sb=sb)
    up = _update(sb)
    assert up["motivo_code"] == "frete" and up["no_atual"] == pp.NO_AVISAR
    assert "escolha" not in up and "respondida_em" not in up  # já gravados no 1º clique
    (_, _, card, filtros), = sb.de("deals", "update")
    assert card == {"lost_reason_code": "frete", "lost_competitor": None}
    assert ("eq", "id", "D1") in filtros


def test_condicao_e_vendo_gravam_data_do_recontato():
    sb = FakeSB()
    g.gravar_perda(_aberta(no_atual=pp.NO_AVISAR, escolha="nao_vou_comprar", respondida_em="x"),
                   pp.decidir(pp.NO_AVISAR, payload="Pode chamar"), agora=AGORA, sb=sb)
    up = _update(sb)
    assert up["chamar_em"] == date(2026, 12, 22).isoformat() and "avisar_se_mudar" not in up
    sb2 = FakeSB()
    g.gravar_perda(_aberta(no_atual=pp.NO_RECONTATO, escolha="nao_vou_comprar", respondida_em="x"),
                   pp.decidir(pp.NO_RECONTATO, payload="Pode chamar"), agora=AGORA, sb=sb2)
    up = _update(sb2)
    assert up["chamar_em"] == date(2026, 12, 22).isoformat() and up["status"] == "respondida"
    assert any("chamar em 22/12/2026" in o[2]["content"] for o in sb2.de("lead_notes", "insert"))


def test_concorrente_vai_para_a_linha():
    sb = FakeSB()
    g.gravar_perda(_aberta(no_atual=pp.NO_CONCORRENTE_TEXTO, escolha="nao_vou_comprar", respondida_em="x"),
                   pp.decidir(pp.NO_CONCORRENTE_TEXTO, texto="Orfeu"), agora=AGORA, sb=sb)
    up = _update(sb)
    assert up["concorrente"] == "Orfeu" and up["motivo_code"] == "comprou_outro"


def test_parar_mensagens_marca_saiu():
    sb = FakeSB()
    g.gravar_perda(_aberta(), pp.decidir(pp.NO_INICIO, payload="Parar mensagens"), agora=AGORA, sb=sb)
    up = _update(sb)
    assert up["status"] == "saiu" and up["escolha"] == "parar" and up["no_atual"] == pp.NO_ENCERRADO


def test_texto_livre_nao_grava_nada():
    sb = FakeSB()
    assert g.gravar_perda(_aberta(), pp.decidir(pp.NO_INICIO, payload="quanto custa?"),
                          agora=AGORA, sb=sb) is False
    assert sb.ops == []


def test_gravar_perda_fail_soft():
    d = pp.decidir(pp.NO_INICIO, payload="Ainda quero comprar")
    assert g.gravar_perda(_aberta(), d, agora=AGORA, sb=FakeSB(falha=True)) is False


# ── NPS ─────────────────────────────────────────────────────────────────────
def _nps(**extra):
    return _aberta(**{"tipo": "nps", "no_atual": g.NO_NOTA, **extra})


def test_nota_alta_fecha():
    sb = FakeSB()
    assert g.gravar_nota(_nps(), 10, agora=AGORA, sb=sb)
    up = _update(sb)
    assert (up["nota"], up["faixa"], up["status"], up["no_atual"]) == (10, "promotor", "respondida", g.NO_FIM)


def test_nota_baixa_espera_comentario_e_marca_aviso():
    sb = FakeSB()
    g.gravar_nota(_nps(), 4, agora=AGORA, sb=sb)
    up = _update(sb)
    assert up["faixa"] == "detrator" and up["no_atual"] == g.NO_COMENTARIO and "status" not in up
    assert "[NPS] nota 4" in sb.de("lead_notes", "insert")[0][2]["content"]


def test_comentario_fecha_a_pesquisa():
    sb = FakeSB()
    assert g.gravar_comentario(_nps(no_atual=g.NO_COMENTARIO, nota=4), "  o frete demorou  ",
                               agora=AGORA, sb=sb)
    up = _update(sb)
    assert up["comentario"] == "o frete demorou" and up["status"] == "respondida"


def test_comentario_longo_e_cortado():
    sb = FakeSB()
    g.gravar_comentario(_nps(no_atual=g.NO_COMENTARIO, nota=4), "x" * 5000, agora=AGORA, sb=sb)
    assert len(_update(sb)["comentario"]) == g.MAX_COMENTARIO


def test_nota_fora_da_escala_nao_grava():
    sb = FakeSB()
    assert g.gravar_nota(_nps(), 11, agora=AGORA, sb=sb) is False and sb.ops == []


# ── Kit ─────────────────────────────────────────────────────────────────────
def test_kit_grava_linha_respondida():
    sb = FakeSB()
    assert g.gravar_kit("L1", "Não serviu", deal_id="D9", agora=AGORA, sb=sb)
    linha = sb.de("pesquisa_respostas", "insert")[0][2]
    assert linha["tipo"] == "nps_kit" and linha["faixa"] == "nao_serviu"
    assert linha["status"] == "respondida" and linha["template"] == "joao_kit_serviu"


def test_kit_rotulo_desconhecido_nao_grava():
    sb = FakeSB()
    assert g.gravar_kit("L1", "quero pedir", agora=AGORA, sb=sb) is False and sb.ops == []


# ── 7 dias sem resposta ─────────────────────────────────────────────────────
def test_fechar_vencidas():
    sb = FakeSB({"pesquisa_respostas": [
        {"id": "A", "lead_id": "L1", "deal_id": "D1", "tipo": "perda", "respondida_em": None},
        {"id": "B", "lead_id": "L2", "deal_id": "D2", "tipo": "perda", "respondida_em": "2026-12-01T13:00:00+00:00"},
        {"id": "C", "lead_id": "L3", "deal_id": None, "tipo": "nps", "respondida_em": None},
    ]})
    assert g.fechar_vencidas(agora=AGORA, sb=sb) == 3
    ups = {o[3][0][2]: o[2] for o in sb.de("pesquisa_respostas", "update")}
    assert ups["A"]["status"] == "sem_resposta" and ups["B"]["status"] == "respondida"
    assert ups["C"]["status"] == "sem_resposta"
    # só a perda sem resposta e com card ganha o motivo "sem resposta", e só se o card não tiver motivo
    (_, _, card, filtros), = sb.de("deals", "update")
    assert card == {"lost_reason_code": "sem_resposta"}
    assert ("eq", "id", "D1") in filtros and ("is_", "lost_reason_code", "null") in filtros


def test_fechar_vencidas_fail_soft():
    assert g.fechar_vencidas(agora=AGORA, sb=FakeSB(falha=True)) == 0
