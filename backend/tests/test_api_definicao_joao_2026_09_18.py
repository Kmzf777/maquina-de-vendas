# backend/tests/test_api_definicao_joao_2026_09_18.py
"""A API da definição das cadências — GET /api/cadence/definition e PUT /api/cadence/joao.

Adaptada em 2026-09-21 (spec `2026-09-21-followup-funil-por-funil-design.md`) para o
João virar funil-primeiro: o payload troca `cadencias: [...]` por `funis: [...]`, e o
PUT passa a exigir `funil` (não mais `linha?` opcional com fallback "aplica nas
duas"). Os casos originais não foram descartados — foram RENOMEADOS e reescopados
para (funil, cadência) no lugar de (cadência, linha).

O que esta suíte trava, em ordem de importância:

1. **A ValerIA não muda uma vírgula.** `followup-board.tsx` lê HOJE quatro chaves no
   TOPO do payload (`touches`, `outbound_nudge`, `min_gap_hours`, `business_window`) e
   renderiza a esteira a partir delas. O João entra como chave NOVA ao lado — se a
   definição dela virasse `{"valeria": {...}, "joao": {...}}`, a tela em produção
   passaria a mostrar "Definição da cadência indisponível" no mesmo deploy, sem erro
   nenhum no log. Os testes de regressão vêm primeiro no arquivo de propósito.

2. **O banco sobrepõe, e o código é a origem.** A migration
   `20260918_followup_joao_config.sql` NÃO está aplicada — logo o GET tem de
   sobreviver a `followup_joao_*` inexistente (PGRST205) caindo nos valores do
   código. Um GET que quebra aqui deixa a aba Follow-up inteira vazia.

3. **A forma da cadência não é editável.** `sequence` fora do que o código declara é
   RECUSADA — é a trava que impede a tela de virar builder de novo (spec §5), e é a
   mesma trava que o CHECK `followup_joao_toque_dentro_da_cadencia` tem do lado do
   banco. Sem ela, um toque 9 em "Em conversa" seria gravado, apareceria na tela e
   seria ignorado em silêncio pelo motor.

4. **Ligar exige template aprovado em TODO toque do par (funil, cadência).** É a
   guarda mais cara do projeto, e a razão: template que não envia não impede a
   MATRÍCULA, só o envio — a cadência inscreve o card, não manda nada e caminha até o
   fim, registrando "não teve resposta" para quem nunca foi contatado.

   Desde 23/09/2026 essa trava vale para QUATRO das cinco cadências, não mais só para
   "Em atenção": o dono do funil desconectou os 16 templates de Novo, Em conversa e
   Proposta Enviada (spec `2026-09-23-esteiras-joao-v2-design.md` §2) para que os
   textos passem a ser preenchidos pela tela, sem deploy. Enquanto ninguém preencher,
   ligar qualquer uma das três é RECUSADO — e isso é uma declaração do
   `cadence_joao.py`, não um bug a consertar reconectando os nomes antigos. Só
   `reposicao` ainda nasce com template no código, e é por isso que os casos de
   "tudo aprovado" desta suíte migraram para ela (ver `CADENCIA_COM_TEMPLATE`).

5. **Atacado e Private Label deixaram de estar acoplados** (spec §2, decisão 1):
   ligar/desligar/configurar um funil não pode vazar para o funil-irmão que
   compartilha o mesmo código de cadência.

6. **QUATRO campos SÓ-LEITURA no payload da cadência** (spec 2026-09-23 §5/§6 e
   2026-09-25 §4): `gatilho_silencio_dias` (o segundo relógio do gatilho),
   `etapa_final_rotulo` e `dias_ate_mover` (para onde o card vai no fim, e quando) —
   e, desde 25/09/2026, `adiamento_resposta_dias`: quantos dias os toques restantes
   deslizam quando o LEAD RESPONDE. Vêm do código, não têm coluna em tabela nenhuma,
   e o PUT os ignora EM SILÊNCIO — a tela ecoar no PUT o objeto que recebeu do GET
   não pode virar 400.

   O quarto é diferente dos três primeiros: não é campo da `Cadencia`, é a constante
   de módulo `cadence_joao.ADIAMENTO_RESPOSTA`, então viaja com o MESMO valor nas
   cadências dos cinco funis. Os testes abaixo exigem `ADIAMENTO_RESPOSTA.days` — não
   o literal `3` — porque o ponto do campo é justamente a tela não ter o número: um
   teste que escrevesse `== 3` recriaria aqui a duplicação de fonte que o campo existe
   para apagar, e o dia em que a constante virar 4 a suíte diria "verde" com o payload
   mentindo.

RÉGUA DE 05/12/2026 (decisões A3, A4, P4, R2, N43/K1 — `tests/test_s3b_*.py` são a
especificação). O que ela muda NESTA suíte, e revoga dos itens 4 e 6 acima:

- São SEIS funis (entrou "João - Degustação", com a cadência `kit`) e 11 cadências.
- Os toques da prospecção voltaram a NASCER com template (`joao_novo_atacado_1`…):
  "as três de prospecção não ligam" deixou de ser verdade. Novo = dias 0/2/4,
  Em conversa e Proposta = 0/3/7; o 3º toque (`joao_despedida`) só existe com o
  ajuste `terceiro_toque` ligado, e a trava de ativação olha SÓ os toques ligados.
- A trava ganhou duas recusas: `toque_sem_imagem` (template com foto no cabeçalho sem
  URL em `followup_joao_template_midia`) e `cadencia_bloqueada` (Reposição do Private
  Label e as duas "Em atenção": decisão A4, não há template que destrave).
- Reposição do Atacado: 3 toques (45/75/105 dias do último pedido), templates
  `joao_reposicao_45/_75/_105`.
- `toque_sem_template` só é alcançável com o banco editado à mão (`template_name = ''`):
  o PUT normaliza vazio para `null`, que devolve o toque ao template do código.

Sem banco na suíte: as duas tabelas de sobreposição e `message_templates` vêm do
`_Banco` deste arquivo, no mesmo estilo do `_BancoDeTemplates` de
`test_activate_guards_2026_09_16.py` (patch em `app.db.supabase.get_supabase`, porque
a API importa o cliente DENTRO da função).
"""
import contextlib
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.follow_up import cadence_joao as cj
from app.follow_up.api import build_cadence_definition
from app.follow_up.cadence import CADENCE, MIN_GAP, OUTBOUND_NUDGE
# Os defaults de CÓDIGO dos ajustes globais (spec 2026-09-26 §3.5). Importados, nunca
# escritos à mão: o contrato é "o que o motor diz", e um `100` literal nesta suíte
# seria a segunda fonte de verdade que o par `*_codigo` do payload existe para apagar.
from app.follow_up.service import AJUSTES_PADRAO
from app.main import app

client = TestClient(app)

GET_URL = "/api/cadence/definition"
PUT_URL = "/api/cadence/joao"

ATACADO = "atacado"
PRIVATE_LABEL = "private_label"
REPOSICAO_ATACADO = "reposicao_atacado"
REPOSICAO_PRIVATE_LABEL = "reposicao_private_label"
RECUPERACAO = "recuperacao"
DEGUSTACAO = "degustacao"

# As três de PROSPECÇÃO (spec 2026-09-23): moram em Atacado e Private Label. Desde a
# régua de 05/12/2026 (A3 + P4) os toques NASCEM com template; o 3º fica atrás da
# chave `terceiro_toque`.
PROSPECCAO = ("novo", "em_conversa", "proposta")

# A cadência dos casos de "tudo aprovado": a Reposição do Atacado, 3 toques
# (`joao_reposicao_45/_75/_105`, régua de 05/12/2026, A4), todos sempre ligados. O
# toque 2 tem foto no cabeçalho, então o cenário "tudo certo" precisa também da linha
# em `followup_joao_template_midia` (ver `_fotos_de`).
CADENCIA_COM_TEMPLATE = (REPOSICAO_ATACADO, "reposicao")
TABELA_MIDIA = "followup_joao_template_midia"

# Os dois metadados que o bloco `joao.ajustes` ganhou em 05/12/2026 (E15): tipo
# (booleano/inteiro) e limites de cada chave. Prefixo `_` = não é ajuste.
METADADOS_DOS_AJUSTES = {"_tipos", "_limites"}


# ═══════════════════════════════════════════════════════════════════════════════
# O banco de mentira
# ═══════════════════════════════════════════════════════════════════════════════
class _Consulta:
    """O suficiente de `sb.table(x).select(...).eq(...).in_(...).execute().data`."""

    def __init__(self, banco, tabela):
        self._banco = banco
        self._tabela = tabela
        self._eq: list[tuple[str, object]] = []
        self._in: list[tuple[str, list]] = []
        self._apagando = False

    def select(self, *_a, **_k):
        return self

    def eq(self, coluna, valor):
        self._eq.append((coluna, valor))
        return self

    def in_(self, coluna, valores):
        self._in.append((coluna, list(valores)))
        self._banco.nomes_consultados.append(sorted(valores))
        return self

    def limit(self, _n):
        return self

    def delete(self):
        """`sb.table(x).delete().eq(...)` — o `null` dos ajustes globais.

        Marca o modo e deixa o `.eq()` acumular como sempre; quem apaga de verdade é
        o `execute()`, para que o filtro valha igual ao de uma leitura."""
        self._apagando = True
        return self

    def upsert(self, linhas, on_conflict=None):
        linhas = linhas if isinstance(linhas, list) else [linhas]
        self._banco.escritas.append(
            {"tabela": self._tabela, "linhas": [dict(x) for x in linhas],
             "on_conflict": on_conflict}
        )
        for nova in linhas:
            chave = on_conflict.split(",") if on_conflict else []
            atual = self._banco.tabelas.setdefault(self._tabela, [])
            for i, antiga in enumerate(atual):
                if all(antiga.get(c) == nova.get(c) for c in chave):
                    atual[i] = dict(nova)
                    break
            else:
                atual.append(dict(nova))
        return self

    def execute(self):
        erro = self._banco.erros.get(self._tabela)
        if erro is not None:
            raise erro
        linhas = list(self._banco.tabelas.get(self._tabela, []))
        for coluna, valor in self._eq:
            linhas = [x for x in linhas if x.get(coluna) == valor]
        for coluna, valores in self._in:
            linhas = [x for x in linhas if x.get(coluna) in valores]
        if self._apagando:
            self._banco.apagadas.append({"tabela": self._tabela,
                                         "filtros": list(self._eq)})
            restantes = [x for x in self._banco.tabelas.get(self._tabela, [])
                         if x not in linhas]
            self._banco.tabelas[self._tabela] = restantes
        return SimpleNamespace(data=[dict(x) for x in linhas])


class _Banco:
    def __init__(self, tabelas=None, erros=None):
        self.tabelas: dict[str, list[dict]] = {k: [dict(r) for r in v]
                                               for k, v in (tabelas or {}).items()}
        self.erros: dict[str, Exception] = dict(erros or {})
        self.escritas: list[dict] = []
        self.apagadas: list[dict] = []
        self.tabelas_tocadas: list[str] = []
        self.nomes_consultados: list[list[str]] = []

    def table(self, nome):
        self.tabelas_tocadas.append(nome)
        return _Consulta(self, nome)

    # -- leitura conveniente para as asserções --------------------------------
    def escritas_em(self, tabela) -> list[dict]:
        return [linha for e in self.escritas if e["tabela"] == tabela
                for linha in e["linhas"]]


def _toque(funil, cadencia, toque, *, dias=None, template_name=None,
          atualizado_por=None):
    """Uma linha de `followup_joao_toque` como o PostgREST devolve (PK nova:
    funil, cadencia, toque)."""
    return {"funil": funil, "cadencia": cadencia, "toque": toque, "dias": dias,
            "template_name": template_name, "atualizado_por": atualizado_por,
            "updated_at": "2026-09-18T12:00:00+00:00"}


def _cad(funil, cadencia, *, gatilho_dias=None, ativa=None, atualizado_por=None):
    """Uma linha de `followup_joao_cadencia` (PK nova: funil, cadencia)."""
    return {"funil": funil, "cadencia": cadencia, "gatilho_dias": gatilho_dias,
            "ativa": ativa, "atualizado_por": atualizado_por,
            "updated_at": "2026-09-18T12:00:00+00:00"}


def _templates(*nomes, status="APPROVED"):
    return [{"name": n, "status": status} for n in nomes]


def _ajuste(chave, valor, *, atualizado_por=None):
    """Uma linha de `followup_joao_ajustes` (migration 20260926, PK `chave`)."""
    return {"chave": chave, "valor": valor, "atualizado_por": atualizado_por,
            "updated_at": "2026-09-26T12:00:00+00:00"}


@contextlib.contextmanager
def _banco(tabelas=None, erros=None):
    """O mesmo banco de mentira para os DOIS jeitos de pedir o cliente.

    A API importa `get_supabase` DENTRO da função (`_supabase()`), então o patch em
    `app.db.supabase` a alcança. `carregar_ajustes_joao` mora em `follow_up/service.py`,
    que importou o símbolo no topo — sem o segundo patch ela falaria com o Supabase de
    verdade, cairia no fail-closed e os testes de ajuste ficariam presos nos defaults,
    verdes por acidente.
    """
    b = _Banco(tabelas, erros)
    with patch("app.db.supabase.get_supabase", return_value=b), \
         patch("app.follow_up.service.get_supabase", return_value=b):
        yield b


def _todos_os_templates_de(funil_codigo, codigo) -> list[str]:
    cadencia = cj.cadencia_do_funil(funil_codigo, codigo)
    return [t.template_name for t in cadencia.touches if t.template_name]


def _templates_ligados_de(funil_codigo, codigo, ajustes=None) -> list[str]:
    """Os templates dos toques LIGADOS com os ajustes dados (padrão: os de código, com
    `terceiro_toque` desligado) — é só deles que a trava de ativação cobra aprovação."""
    cadencia = cj.cadencia_do_funil(funil_codigo, codigo)
    ligados = cj.toques_ligados(cadencia.touches, AJUSTES_PADRAO if ajustes is None else ajustes)
    return [t.template_name for t in ligados if t.template_name]


def _fotos_de(funil_codigo, codigo) -> list[dict]:
    """As linhas de `followup_joao_template_midia` dos templates COM FOTO da cadência
    (R2, 05/12/2026). Lidas do catálogo, não escritas à mão: um template que ganhe ou
    perca o cabeçalho de imagem muda o cenário sozinho."""
    from app.follow_up.templates_joao import CABECALHO_IMAGEM, CATALOGO
    return [
        {"template_name": nome, "header_url": f"https://exemplo.invalid/{nome}.jpg"}
        for nome in _todos_os_templates_de(funil_codigo, codigo)
        if nome in CATALOGO and CATALOGO[nome].cabecalho == CABECALHO_IMAGEM
    ]


def _joao(payload) -> dict:
    return payload["joao"]


def _funil(payload, codigo) -> dict:
    return next(f for f in _joao(payload)["funis"] if f["codigo"] == codigo)


def _cadencia(funil_payload, codigo) -> dict:
    return next(c for c in funil_payload["cadencias"] if c["codigo"] == codigo)


def _problemas(resposta) -> list[dict]:
    return resposta.json()["detail"]["problemas"]


def _texto(resposta) -> str:
    return " ".join(p["mensagem"] for p in _problemas(resposta))


# ═══════════════════════════════════════════════════════════════════════════════
# 1. REGRESSÃO: a definição da ValerIA não muda
# ═══════════════════════════════════════════════════════════════════════════════
class TestRegressaoValeria:
    """`followup-board.tsx` lê estas chaves NO TOPO. Mexer aqui apaga a esteira da
    tela sem erro nenhum — o pior modo de falha possível para um painel."""

    def test_as_quatro_chaves_do_consumidor_continuam_no_topo(self):
        payload = build_cadence_definition()
        assert set(payload) >= {"touches", "outbound_nudge", "min_gap_hours",
                                "business_window"}

    def test_os_toques_da_valeria_sao_os_de_cadence_py_na_ordem(self):
        touches = build_cadence_definition()["touches"]
        assert [t["sequence"] for t in touches] == [t.sequence for t in CADENCE]
        assert [t["objective"] for t in touches] == [t.objective for t in CADENCE]

    def test_o_toque_da_valeria_mantem_as_cinco_chaves(self):
        t1 = build_cadence_definition()["touches"][0]
        assert set(t1) == {"sequence", "offset_hours", "jitter_minutes", "objective",
                           "objective_prompt"}
        assert t1["offset_hours"] == 0.0
        assert t1["jitter_minutes"] == [90, 210]

    def test_nudge_gap_e_janela_intactos(self):
        payload = build_cadence_definition()
        assert payload["outbound_nudge"]["offset_hours"] == 18.0
        assert payload["outbound_nudge"]["objective"] == OUTBOUND_NUDGE.objective
        assert payload["min_gap_hours"] == MIN_GAP.total_seconds() / 3600
        assert payload["business_window"] == {
            "start": "09:00", "end": "16:00", "days": "seg-sex",
            "timezone": "America/Sao_Paulo",
        }

    def test_o_bloco_valeria_nomeado_e_identico_ao_topo(self):
        """A chave nova `valeria` existe para o seletor da tela (J5) — e tem de ser a
        MESMA definição, não uma segunda cópia que possa divergir."""
        payload = build_cadence_definition()
        assert payload["valeria"]["touches"] == payload["touches"]
        assert payload["valeria"]["business_window"] == payload["business_window"]

    def test_o_joao_nao_vaza_para_dentro_do_bloco_da_valeria(self):
        payload = build_cadence_definition()
        assert "joao" not in payload["valeria"]
        assert "funis" not in payload

    def test_http_devolve_o_mesmo_que_a_funcao_pura(self):
        with _banco():
            r = client.get(GET_URL)
        assert r.status_code == 200, r.text
        corpo = r.json()
        assert corpo["touches"] == build_cadence_definition()["touches"]
        assert corpo["business_window"] == build_cadence_definition()["business_window"]


# ═══════════════════════════════════════════════════════════════════════════════
# 2. GET: a definição do João — funil é o eixo
# ═══════════════════════════════════════════════════════════════════════════════
class TestGetJoao:

    def test_traz_os_seis_funis_na_ordem_do_codigo(self):
        """Eram cinco até 05/12/2026: entrou "João - Degustação" (K1), no fim."""
        with _banco():
            payload = client.get(GET_URL).json()
        assert [f["codigo"] for f in _joao(payload)["funis"]] == list(cj.FUNIL_CODIGOS)
        assert len(cj.FUNIL_CODIGOS) == 6
        assert cj.FUNIL_CODIGOS[-1] == DEGUSTACAO
        assert [c["codigo"] for c in _funil(payload, DEGUSTACAO)["cadencias"]] == ["kit"]

    def test_cada_funil_traz_rotulo_completo_e_pipeline_id(self):
        with _banco():
            payload = client.get(GET_URL).json()
        for f in _joao(payload)["funis"]:
            esperado = cj.funil(f["codigo"])
            assert f["rotulo"] == esperado.rotulo
            assert f["pipeline_id"] == esperado.pipeline_id
        # Nomes completos, não os rótulos genéricos "Atacado"/"Private Label" de antes.
        assert _funil(payload, ATACADO)["rotulo"] == "João - Atacado"
        assert _funil(payload, REPOSICAO_ATACADO)["rotulo"] == "João - Reposição Atacado"

    def test_recuperacao_aparece_como_funil_de_verdade_com_cadencias_vazias(self):
        with _banco():
            payload = client.get(GET_URL).json()
        recuperacao = _funil(payload, RECUPERACAO)
        assert recuperacao["rotulo"] == "João - Recuperação"
        assert recuperacao["pipeline_id"] == cj.PIPELINE_RECUPERACAO
        assert recuperacao["cadencias"] == []

    @pytest.mark.parametrize("funil_codigo,codigo", [
        (ATACADO, "novo"), (ATACADO, "em_conversa"), (ATACADO, "proposta"),
        (PRIVATE_LABEL, "novo"), (PRIVATE_LABEL, "em_conversa"),
        (PRIVATE_LABEL, "proposta"),
        (REPOSICAO_ATACADO, "reposicao"), (REPOSICAO_ATACADO, "em_atencao"),
        (REPOSICAO_PRIVATE_LABEL, "reposicao"), (REPOSICAO_PRIVATE_LABEL, "em_atencao"),
        (DEGUSTACAO, "kit"),
    ])
    def test_sem_override_os_dias_e_templates_sao_os_do_codigo(self, funil_codigo, codigo):
        with _banco():
            payload = client.get(GET_URL).json()
        c = _cadencia(_funil(payload, funil_codigo), codigo)
        cadencia = cj.cadencia_do_funil(funil_codigo, codigo)
        assert c["gatilho_dias"] == cadencia.gatilho_dias
        assert c["gatilho_stage_key"] == cadencia.gatilho_stage_key
        assert c["gatilho_stage_rotulo"] == cadencia.gatilho_stage_rotulo
        toques = c["toques"]
        assert [t["sequence"] for t in toques] == [t.sequence for t in cadencia.touches]
        assert [t["dias"] for t in toques] == [t.offset.days for t in cadencia.touches]
        assert [t["template_name"] for t in toques] == [
            t.template_name for t in cadencia.touches]

    def test_tudo_nasce_desligado(self):
        with _banco():
            payload = client.get(GET_URL).json()
        for f in _joao(payload)["funis"]:
            for c in f["cadencias"]:
                assert c["ativa"] is False

    def test_o_override_do_banco_vence_o_codigo_e_nao_vaza_pro_funil_irmao(self):
        tabelas = {
            "followup_joao_cadencia": [_cad(REPOSICAO_ATACADO, "reposicao",
                                            gatilho_dias=60, ativa=True)],
            "followup_joao_toque": [
                _toque(REPOSICAO_ATACADO, "reposicao", 2, dias=20,
                       template_name="joao_reposicao_atacado_t2_v2"),
            ],
        }
        with _banco(tabelas):
            payload = client.get(GET_URL).json()
        c = _cadencia(_funil(payload, REPOSICAO_ATACADO), "reposicao")
        assert c["gatilho_dias"] == 60
        assert c["ativa"] is True
        t2 = c["toques"][1]
        assert t2["dias"] == 20
        assert t2["template_name"] == "joao_reposicao_atacado_t2_v2"
        # O funil-irmão não foi tocado: a sobreposição é por (funil, cadência, toque).
        irmao = _cadencia(_funil(payload, REPOSICAO_PRIVATE_LABEL), "reposicao")
        assert irmao["gatilho_dias"] == 45
        assert irmao["ativa"] is False
        assert irmao["toques"][1]["dias"] == 15

    def test_override_parcial_nao_apaga_o_resto(self):
        """Gravar só os dias não pode apagar o template — é a regra que o
        `resolver_cadencia` implementa campo a campo, e que a API tem de preservar.

        O template do código é `joao_reposicao_45` desde a régua de 05/12/2026 (A4:
        45/75/105 dias do último pedido); era `joao_reposicao_atacado_t1`."""
        tabelas = {"followup_joao_toque": [
            _toque(REPOSICAO_ATACADO, "reposicao", 1, dias=4)]}
        with _banco(tabelas):
            payload = client.get(GET_URL).json()
        t1 = _cadencia(_funil(payload, REPOSICAO_ATACADO), "reposicao")["toques"][0]
        assert t1["dias"] == 4
        assert t1["template_name"] == "joao_reposicao_45"

    def test_o_payload_diz_o_que_o_codigo_manda_por_baixo_da_sobreposicao(self):
        """A tela precisa mostrar "padrão 45" ao lado do 60 gravado, senão ninguém
        descobre o que a configuração mudou nem como voltar."""
        tabelas = {
            "followup_joao_cadencia": [_cad(REPOSICAO_ATACADO, "reposicao",
                                            gatilho_dias=60)],
            "followup_joao_toque": [_toque(REPOSICAO_ATACADO, "reposicao", 1, dias=7)],
        }
        with _banco(tabelas):
            payload = client.get(GET_URL).json()
        c = _cadencia(_funil(payload, REPOSICAO_ATACADO), "reposicao")
        assert c["gatilho_dias_codigo"] == 45
        assert c["toques"][0]["dias_codigo"] == 0

    def test_diz_quais_toques_estao_sem_template(self):
        """Só o único toque de "Em atenção" (nos dois funis de Reposição). Desde a
        régua de 05/12/2026 (A3 + P4) os toques da prospecção NASCEM com template —
        a regra de 23/09 ("todos os 22 nascem vazios") foi revogada —, e a Reposição
        e o pós-kit também saem limpos."""
        with _banco():
            payload = client.get(GET_URL).json()
        em_atencao_atacado = _cadencia(_funil(payload, REPOSICAO_ATACADO), "em_atencao")
        assert em_atencao_atacado["toques_sem_template"] == [1]
        em_atencao_private = _cadencia(_funil(payload, REPOSICAO_PRIVATE_LABEL),
                                       "em_atencao")
        assert em_atencao_private["toques_sem_template"] == [1]
        assert _cadencia(_funil(payload, REPOSICAO_ATACADO),
                         "reposicao")["toques_sem_template"] == []
        assert _cadencia(_funil(payload, DEGUSTACAO), "kit")["toques_sem_template"] == []
        for funil_codigo in (ATACADO, PRIVATE_LABEL):
            f = _funil(payload, funil_codigo)
            for codigo in PROSPECCAO:
                assert _cadencia(f, codigo)["toques_sem_template"] == [], codigo

    def test_toque_esvaziado_a_mao_no_banco_aparece_como_sem_template(self):
        """O único caminho que sobrou para um toque sem template fora de "Em atenção":
        `template_name = ''` gravado por fora do CRM. A tela tem de mostrar o toque
        culpado, e `pode_ligar` cai junto."""
        tabelas = {"followup_joao_toque": [_toque(ATACADO, "novo", 2, template_name="")]}
        with _banco(tabelas):
            payload = client.get(GET_URL).json()
        novo = _cadencia(_funil(payload, ATACADO), "novo")
        assert novo["toques_sem_template"] == [2]
        assert novo["pode_ligar"] is False
        # Não vaza para o funil-irmão.
        assert _cadencia(_funil(payload, PRIVATE_LABEL), "novo")["toques_sem_template"] == []

    def test_pode_ligar_do_payload_depois_da_regua_de_05_12(self):
        """Substitui `test_so_reposicao_pode_ser_ligada_hoje` (premissa revogada em
        05/12/2026, A3 + P4): as três de prospecção voltaram a ter template em todo
        toque, então `pode_ligar` — que no payload diz "todo toque tem template", a
        metade da trava que não depende da Meta — passou a ser True nelas, na
        Reposição do Atacado e no pós-kit. "Em atenção" segue sem template e False."""
        with _banco():
            payload = client.get(GET_URL).json()
        for funil_codigo in (REPOSICAO_ATACADO, REPOSICAO_PRIVATE_LABEL):
            assert _cadencia(_funil(payload, funil_codigo),
                             "em_atencao")["pode_ligar"] is False
        assert _cadencia(_funil(payload, REPOSICAO_ATACADO),
                         "reposicao")["pode_ligar"] is True
        assert _cadencia(_funil(payload, DEGUSTACAO), "kit")["pode_ligar"] is True
        for funil_codigo in (ATACADO, PRIVATE_LABEL):
            f = _funil(payload, funil_codigo)
            for codigo in PROSPECCAO:
                assert _cadencia(f, codigo)["pode_ligar"] is True, codigo

    def test_repete_ultimo_viaja_no_payload(self):
        with _banco():
            payload = client.get(GET_URL).json()
        assert _cadencia(_funil(payload, REPOSICAO_ATACADO),
                         "em_atencao")["repete_ultimo"] is True
        assert _cadencia(_funil(payload, REPOSICAO_ATACADO),
                         "reposicao")["repete_ultimo"] is False

    def test_gatilho_stage_rotulo_de_em_atencao_e_cliente_ativo_nunca_em_atencao(self):
        """Armadilha da spec §2: as cadências "reposicao" e "em_atencao" vigiam a
        MESMA etapa ("Cliente Ativo", key `novo`) — usar o nome da cadência como
        rótulo da etapa reintroduziria a confusão que funil-primeiro corrige."""
        with _banco():
            payload = client.get(GET_URL).json()
        em_atencao = _cadencia(_funil(payload, REPOSICAO_ATACADO), "em_atencao")
        assert em_atencao["gatilho_stage_key"] == "novo"
        assert em_atencao["gatilho_stage_rotulo"] == "Cliente Ativo"
        reposicao = _cadencia(_funil(payload, REPOSICAO_ATACADO), "reposicao")
        assert reposicao["gatilho_stage_rotulo"] == "Cliente Ativo"

    def test_migration_nao_aplicada_nao_derruba_o_get(self):
        """A migration roda À MÃO: em produção o endpoint vai encontrar as tabelas
        INEXISTENTES (PGRST205) até alguém aplicá-la. Cair no código é o certo;
        devolver 500 deixaria a aba Follow-up inteira — inclusive a da ValerIA —
        vazia por causa de uma tabela que ainda não existe."""
        erro = Exception("PGRST205: Could not find the table 'followup_joao_toque'")
        with _banco(erros={"followup_joao_cadencia": erro, "followup_joao_toque": erro}):
            r = client.get(GET_URL)
        assert r.status_code == 200, r.text
        payload = r.json()
        c = _cadencia(_funil(payload, REPOSICAO_ATACADO), "reposicao")
        assert c["gatilho_dias"] == 45
        assert c["ativa"] is False
        assert payload["touches"] == build_cadence_definition()["touches"]


# ═══════════════════════════════════════════════════════════════════════════════
# 2b. GET: a TERCEIRA cadência e os três campos só-leitura (spec 2026-09-23)
# ═══════════════════════════════════════════════════════════════════════════════
class TestTerceiraCadenciaEOsCamposNovos:
    """"Proposta Enviada" não precisou de uma linha na API: o endpoint já itera
    `funil.cadencias` inteiro. Esta classe existe para PROVAR isso — se alguém
    voltar a achatar o payload por código de cadência, é aqui que quebra."""

    def test_atacado_e_private_label_devolvem_as_TRES_cadencias(self):
        with _banco():
            payload = client.get(GET_URL).json()
        for funil_codigo in (ATACADO, PRIVATE_LABEL):
            codigos = [c["codigo"] for c in _funil(payload, funil_codigo)["cadencias"]]
            assert codigos == list(PROSPECCAO), funil_codigo

    def test_os_funis_de_reposicao_continuam_com_DUAS(self):
        """O spec de 23/09 reformula só a prospecção (§7, "o que NÃO muda"). Uma
        terceira cadência aparecendo aqui seria vazamento da mudança."""
        with _banco():
            payload = client.get(GET_URL).json()
        for funil_codigo in (REPOSICAO_ATACADO, REPOSICAO_PRIVATE_LABEL):
            codigos = [c["codigo"] for c in _funil(payload, funil_codigo)["cadencias"]]
            assert codigos == ["reposicao", "em_atencao"], funil_codigo

    def test_recuperacao_continua_com_ZERO(self):
        with _banco():
            payload = client.get(GET_URL).json()
        assert _funil(payload, RECUPERACAO)["cadencias"] == []

    def test_proposta_traz_gatilho_etapa_e_toques_proprios(self):
        """A cadência nova por inteiro: vigia "Proposta Enviada" (a etapa em que o
        /orcamento já larga o card sozinho), dispara em 1 dia, 3 toques em 0/3/7
        (régua de 05/12/2026, A3 + P4; eram 4 em 0/1/4/8, sem template) — os dois
        primeiros de proposta e a despedida, que só sai com `terceiro_toque` ligado."""
        with _banco():
            payload = client.get(GET_URL).json()
        c = _cadencia(_funil(payload, ATACADO), "proposta")
        assert c["rotulo"] == "Proposta Enviada"
        assert c["job_type"] == "joao_proposta"
        assert c["gatilho_stage_key"] == "proposta_enviada"
        assert c["gatilho_stage_rotulo"] == "Proposta Enviada"
        assert c["gatilho_dias"] == 1
        assert [t["dias"] for t in c["toques"]] == [0, 3, 7]
        assert [t["template_name"] for t in c["toques"]] == [
            "joao_proposta_1", "joao_proposta_2", "joao_despedida"]

    @pytest.mark.parametrize("funil_codigo,codigo,silencio,destino,dias_ate_mover", [
        # As três de prospecção: silêncio 2 em Novo e Em conversa (o dono escreveu
        # "2 dias sem conversar"), 0 em Proposta ("24h depois" é tempo de ETAPA — a
        # proposta recém-enviada é justamente o momento em que houve conversa).
        (ATACADO, "novo", 2, "Em atenção", 1),
        (ATACADO, "em_conversa", 2, "Em atenção", 1),
        (ATACADO, "proposta", 0, "Em atenção", 1),
        (PRIVATE_LABEL, "novo", 2, "Em atenção", 1),
        (PRIVATE_LABEL, "em_conversa", 2, "Em atenção", 1),
        (PRIVATE_LABEL, "proposta", 0, "Em atenção", 1),
        # As de Reposição: o relógio delas é mesmo o da ETAPA (silêncio 0 nas duas).
        #
        # `reposicao` GANHOU destino em 26/09/2026 (spec §1): a jornada pedida pelo
        # dono termina com o card em "Em atenção" quando a esteira acaba sem o lead
        # ir para Proposta Enviada. Até 25/09 ela era o caso de "cadência que não
        # move card" — quem procurar esse caso agora tem de olhar `em_atencao`, que
        # segue com destino nulo e é quem protege a tela de escrever "move o card
        # para null" com o `dias_ate_mover: 1` que chega assim mesmo.
        (REPOSICAO_ATACADO, "reposicao", 0, "Em atenção", 1),
        (REPOSICAO_ATACADO, "em_atencao", 0, None, 1),
        (REPOSICAO_PRIVATE_LABEL, "reposicao", 0, "Em atenção", 1),
        (REPOSICAO_PRIVATE_LABEL, "em_atencao", 0, None, 1),
    ])
    def test_os_tres_campos_so_leitura_no_payload(self, funil_codigo, codigo, silencio,
                                                  destino, dias_ate_mover):
        with _banco():
            payload = client.get(GET_URL).json()
        c = _cadencia(_funil(payload, funil_codigo), codigo)
        assert c["gatilho_silencio_dias"] == silencio
        assert c["etapa_final_rotulo"] == destino
        assert c["dias_ate_mover"] == dias_ate_mover

    def test_os_tres_campos_vem_do_codigo_e_o_banco_NAO_os_sobrepoe(self):
        """Eles não têm coluna nas tabelas de sobreposição (spec §5: "o de silêncio
        fica só no código"). Uma linha gravada com esses nomes — de um PUT ingênuo, ou
        de alguém editando o banco à mão — não pode vazar para o payload."""
        tabelas = {"followup_joao_cadencia": [
            {**_cad(ATACADO, "novo", gatilho_dias=9),
             "gatilho_silencio_dias": 99, "etapa_final_rotulo": "Perdido",
             "dias_ate_mover": 77},
        ]}
        with _banco(tabelas):
            payload = client.get(GET_URL).json()
        c = _cadencia(_funil(payload, ATACADO), "novo")
        assert c["gatilho_dias"] == 9          # esse SIM é sobreposto
        assert c["gatilho_silencio_dias"] == 2
        assert c["etapa_final_rotulo"] == "Em atenção"
        assert c["dias_ate_mover"] == 1

    def test_o_rotulo_do_destino_e_hardcoded_nunca_o_codigo_da_etapa(self):
        """`etapa_final_rotulo` é texto para humano ("Em atenção"), não a key
        (`em_atencao`) — e `pipeline_stages.label` é editável por qualquer operador do
        CRM, então ele nunca pode vir do banco. Mesma regra de
        `gatilho_stage_rotulo` (spec 2026-09-21, decisão 2)."""
        with _banco():
            payload = client.get(GET_URL).json()
        c = _cadencia(_funil(payload, ATACADO), "novo")
        assert c["etapa_final_rotulo"] == "Em atenção"
        assert "etapa_final_key" not in c, (
            "a key da etapa é contrato do agendador/handler, não da tela")


# ═══════════════════════════════════════════════════════════════════════════════
# 2c. GET: `adiamento_resposta_dias` — o QUARTO só-leitura (spec 2026-09-25 §4)
# ═══════════════════════════════════════════════════════════════════════════════
class TestAdiamentoRespostaNoPayload:
    """O que a RESPOSTA do lead faz com os toques restantes, dito para a tela.

    Desde 25/09/2026 responder não mata mais a esteira: os toques que faltam deslizam
    `cadence_joao.ADIAMENTO_RESPOSTA` e continuam de onde pararam. Isso é invisível na
    tela sem este campo — e um toque chegando 3 dias depois de uma conversa, sem
    explicação no cabeçalho, é lido como atraso do motor.

    NENHUMA asserção desta classe escreve o número à mão. O contrato é
    "`ADIAMENTO_RESPOSTA.days`, seja ele qual for": é exatamente a propriedade que
    permite ao frontend não ter o número, e um `== 3` aqui reintroduziria a segunda
    fonte de verdade no lugar onde ela é mais difícil de ver.
    """

    def test_todas_as_cadencias_dos_seis_funis_trazem_o_campo(self):
        """Uma varredura, não uma parametrização: a garantia que a tela precisa é
        "não existe cadência sem este campo", e um `parametrize` só cobre a lista que
        alguém lembrou de atualizar. Uma cadência nova (como "Proposta Enviada" foi em
        23/09) entra neste teste sozinha.

        São 11 desde 05/12/2026: as 10 de antes e o `kit` do funil de Degustação (K1)."""
        with _banco():
            payload = client.get(GET_URL).json()
        vistas = [(f["codigo"], c["codigo"])
                  for f in _joao(payload)["funis"] for c in f["cadencias"]]
        # Trava contra o verde vazio: "Recuperação" tem zero cadências DE PROPÓSITO,
        # e um payload que viesse com todos os funis vazios passaria no laço abaixo
        # sem executar nenhuma asserção.
        assert len(vistas) == 11, vistas
        for f in _joao(payload)["funis"]:
            for c in f["cadencias"]:
                assert c["adiamento_resposta_dias"] == cj.ADIAMENTO_RESPOSTA.days, (
                    f'{f["codigo"]}/{c["codigo"]}')

    def test_e_o_mesmo_numero_em_todas_elas(self):
        """Hoje o adiamento é UMA constante do motor, não um campo por cadência. Se
        um dia virar por-cadência, a FORMA do payload não muda — mas até lá um valor
        diferente entre duas cadências só pode ser bug de montagem."""
        with _banco():
            payload = client.get(GET_URL).json()
        valores = {c["adiamento_resposta_dias"]
                   for f in _joao(payload)["funis"] for c in f["cadencias"]}
        assert valores == {cj.ADIAMENTO_RESPOSTA.days}

    def test_e_um_int_de_dias_nunca_o_timedelta(self):
        """`timedelta` não é serializável por JSON, e `.seconds`/`.total_seconds()`
        dariam 0 e 259200 — dois números que a tela escreveria como "dias"."""
        with _banco():
            payload = client.get(GET_URL).json()
        v = _cadencia(_funil(payload, ATACADO), "novo")["adiamento_resposta_dias"]
        assert isinstance(v, int) and not isinstance(v, bool)
        assert v > 0

    def test_as_duas_de_reposicao_tambem_adiam(self):
        """As de Reposição são as que mais mudaram nas últimas duas semanas, e por
        isso o lugar natural para alguém "otimizar" o campo para fora. Passaram a
        adiar em vez de morrer (spec 2026-09-25 §4), então a frase vale para elas."""
        with _banco():
            payload = client.get(GET_URL).json()
        for funil_codigo in (REPOSICAO_ATACADO, REPOSICAO_PRIVATE_LABEL):
            for codigo in ("reposicao", "em_atencao"):
                c = _cadencia(_funil(payload, funil_codigo), codigo)
                assert c["adiamento_resposta_dias"] == cj.ADIAMENTO_RESPOSTA.days

    def test_o_banco_NAO_sobrepoe_o_adiamento(self):
        """Ele não tem coluna de sobreposição — nem poderia, já que nem é campo da
        `Cadencia`. Uma linha gravada com esse nome (de um PUT ingênuo, ou de alguém
        editando o banco à mão) não pode vazar para o payload."""
        tabelas = {"followup_joao_cadencia": [
            {**_cad(ATACADO, "novo", gatilho_dias=9), "adiamento_resposta_dias": 99},
        ]}
        with _banco(tabelas):
            payload = client.get(GET_URL).json()
        c = _cadencia(_funil(payload, ATACADO), "novo")
        assert c["gatilho_dias"] == 9          # esse SIM é sobreposto
        assert c["adiamento_resposta_dias"] == cj.ADIAMENTO_RESPOSTA.days

    def test_o_adiamento_do_BOTAO_nao_entra_no_payload(self):
        """`ADIAMENTO_ESTOQUE` (60 dias, "ainda tenho estoque") continua só no motor.
        A tela mostra UMA frase, sobre a resposta comum; dois números de adiamento no
        mesmo cabeçalho é o tipo de detalhe que faz o operador ler o errado."""
        with _banco():
            payload = client.get(GET_URL).json()
        c = _cadencia(_funil(payload, ATACADO), "novo")
        assert "adiamento_estoque_dias" not in c
        assert c["adiamento_resposta_dias"] != cj.ADIAMENTO_ESTOQUE.days


# ═══════════════════════════════════════════════════════════════════════════════
# 3. PUT: grava a sobreposição de UM (funil, cadência) — merge, nunca replace
# ═══════════════════════════════════════════════════════════════════════════════
class TestPutGravacao:

    def test_grava_os_dias_de_um_toque_so_no_funil_pedido(self):
        with _banco() as b:
            r = client.put(PUT_URL, json={"funil": ATACADO, "cadencia": "em_conversa",
                                          "toques": {"2": {"dias": 3}}})
        assert r.status_code == 200, r.text
        linhas = b.escritas_em("followup_joao_toque")
        assert [(x["funil"], x["cadencia"], x["toque"], x["dias"]) for x in linhas] == [
            (ATACADO, "em_conversa", 2, 3)]

    def test_template_nao_exige_mais_campo_separado_de_linha(self):
        """O `funil` do corpo já identifica a linha de produto de forma única — não
        existe mais "informe `linha` porque o template é específico dela"."""
        with _banco() as b:
            r = client.put(PUT_URL, json={
                "funil": ATACADO, "cadencia": "em_conversa",
                "toques": {"2": {"template_name": "joao_conversa_atacado_t2"}},
            })
        assert r.status_code == 200, r.text
        linhas = b.escritas_em("followup_joao_toque")
        assert linhas[0]["template_name"] == "joao_conversa_atacado_t2"

    def test_grava_so_no_funil_pedido_nao_no_irmao(self):
        with _banco() as b:
            r = client.put(PUT_URL, json={
                "funil": ATACADO, "cadencia": "em_conversa",
                "toques": {"2": {"template_name": "outro_t2", "dias": 3}},
            })
        assert r.status_code == 200, r.text
        linhas = b.escritas_em("followup_joao_toque")
        assert [(x["funil"], x["toque"]) for x in linhas] == [(ATACADO, 2)]
        assert linhas[0]["template_name"] == "outro_t2"

    def test_merge_nao_apaga_o_que_ja_estava_gravado(self):
        """O corpo com só `dias` não pode derrubar o `template_name` já configurado —
        é a diferença entre merge e replace, e um upsert ingênuo faz replace."""
        tabelas = {"followup_joao_toque": [
            _toque(ATACADO, "novo", 1, dias=9, template_name="ja_configurado",
                   atualizado_por="joao"),
        ]}
        with _banco(tabelas) as b:
            r = client.put(PUT_URL, json={"funil": ATACADO, "cadencia": "novo",
                                          "toques": {"1": {"dias": 1}}})
        assert r.status_code == 200, r.text
        gravada = b.escritas_em("followup_joao_toque")[0]
        assert gravada["dias"] == 1
        assert gravada["template_name"] == "ja_configurado"
        assert gravada["atualizado_por"] == "joao"

    def test_null_explicito_devolve_o_campo_para_o_codigo(self):
        """Ausente e `null` não são a mesma coisa: ausente é "não mexe", `null` é
        "apaga a sobreposição e volta a valer o código" — é o botão de desfazer."""
        tabelas = {"followup_joao_toque": [
            _toque(ATACADO, "novo", 1, dias=9, template_name="ja_configurado")]}
        with _banco(tabelas) as b:
            r = client.put(PUT_URL, json={"funil": ATACADO, "cadencia": "novo",
                                          "toques": {"1": {"dias": None}}})
        assert r.status_code == 200, r.text
        gravada = b.escritas_em("followup_joao_toque")[0]
        assert gravada["dias"] is None
        assert gravada["template_name"] == "ja_configurado"
        t1 = r.json()["toques"][0]
        assert t1["dias"] == 0          # o valor do código voltou a valer

    def test_grava_o_prazo_do_gatilho(self):
        with _banco() as b:
            r = client.put(PUT_URL, json={"funil": REPOSICAO_ATACADO,
                                          "cadencia": "reposicao", "gatilho_dias": 60})
        assert r.status_code == 200, r.text
        assert b.escritas_em("followup_joao_cadencia") == [
            {"funil": REPOSICAO_ATACADO, "cadencia": "reposicao", "gatilho_dias": 60}]
        assert r.json()["gatilho_dias"] == 60

    def test_o_upsert_usa_a_chave_primaria_das_tabelas(self):
        """`on_conflict` errado transforma edição em linha duplicada — e a segunda
        linha nunca é lida, então a tela mostra o valor novo e o motor usa o velho."""
        with _banco() as b:
            client.put(PUT_URL, json={"funil": ATACADO, "cadencia": "novo",
                                      "gatilho_dias": 3, "toques": {"1": {"dias": 1}}})
        por_tabela = {e["tabela"]: e["on_conflict"] for e in b.escritas}
        assert por_tabela["followup_joao_cadencia"] == "funil,cadencia"
        assert por_tabela["followup_joao_toque"] == "funil,cadencia,toque"

    def test_corpo_sem_nada_a_gravar_nao_toca_o_banco(self):
        with _banco() as b:
            r = client.put(PUT_URL, json={"funil": ATACADO, "cadencia": "novo"})
        assert r.status_code == 200, r.text
        assert b.escritas == []

    def test_updated_at_nunca_e_reescrito_a_mao(self):
        """O `updated_at` é do trigger. Reenviar o valor lido faria a coluna congelar
        na data da primeira gravação."""
        tabelas = {"followup_joao_toque": [_toque(ATACADO, "novo", 1, dias=9)]}
        with _banco(tabelas) as b:
            client.put(PUT_URL, json={"funil": ATACADO, "cadencia": "novo",
                                      "toques": {"1": {"dias": 1}}})
        assert "updated_at" not in b.escritas_em("followup_joao_toque")[0]

    def test_a_resposta_e_a_cadencia_ja_resolvida(self):
        with _banco():
            r = client.put(PUT_URL, json={"funil": ATACADO, "cadencia": "em_conversa",
                                          "toques": {"3": {"dias": 6}}})
        corpo = r.json()
        assert corpo["codigo"] == "em_conversa"
        assert corpo["toques"][2]["dias"] == 6

    def test_grava_quem_editou_quando_o_corpo_diz(self):
        with _banco() as b:
            client.put(PUT_URL, json={"funil": ATACADO, "cadencia": "novo",
                                      "gatilho_dias": 3,
                                      "atualizado_por": "joao@canastra"})
        assert b.escritas_em("followup_joao_cadencia")[0]["atualizado_por"] == \
            "joao@canastra"


# ═══════════════════════════════════════════════════════════════════════════════
# 4. PUT: a forma da cadência NÃO é editável, e `funil` é obrigatório (spec §5)
# ═══════════════════════════════════════════════════════════════════════════════
class TestPutTravasDeForma:

    @pytest.mark.parametrize("funil_codigo,codigo,fora", [
        # Os limites da régua de 05/12/2026: as três de prospecção e a Reposição do
        # Atacado têm 3 toques (eram 3/4/4 e 4); a do Private Label segue declarada
        # com 4; o pós-kit tem 3. O primeiro toque FORA é sempre o seguinte ao último.
        (ATACADO, "novo", 4), (ATACADO, "em_conversa", 4), (ATACADO, "proposta", 4),
        (PRIVATE_LABEL, "proposta", 0),
        (REPOSICAO_ATACADO, "reposicao", 4), (REPOSICAO_PRIVATE_LABEL, "reposicao", 5),
        (REPOSICAO_ATACADO, "em_atencao", 2), (DEGUSTACAO, "kit", 4),
    ])
    def test_sequence_fora_do_intervalo_e_recusada(self, funil_codigo, codigo, fora):
        """A TRAVA. Sem ela a tela volta a ser um builder: o toque extra é gravado,
        aparece configurado e o motor o ignora em silêncio (`resolver_cadencia`
        descarta sequence que não existe). Mesma regra do CHECK
        `followup_joao_toque_dentro_da_cadencia`."""
        with _banco() as b:
            r = client.put(PUT_URL, json={"funil": funil_codigo, "cadencia": codigo,
                                          "toques": {str(fora): {"dias": 3}}})
        assert r.status_code == 400, r.text
        assert str(fora) in _texto(r)
        assert b.escritas == [], "gravou um toque que o código não declara"

    def test_a_recusa_diz_quais_toques_existem(self):
        """"Em conversa" tem 1 a 3 desde a régua de 05/12/2026 (eram 1 a 4 desde
        23/09). A recusa tem de citar o intervalo REAL — se citasse o antigo, mandaria
        a pessoa tentar de novo um toque que não existe mais."""
        with _banco():
            r = client.put(PUT_URL, json={"funil": ATACADO, "cadencia": "em_conversa",
                                          "toques": {"9": {"dias": 3}}})
        assert "os toques 1 a 3" in _texto(r)
        assert _problemas(r)[0]["codigo"] == "toque_inexistente"

    def test_sequence_zero_ou_negativa_e_recusada(self):
        with _banco() as b:
            r = client.put(PUT_URL, json={"funil": ATACADO, "cadencia": "novo",
                                          "toques": {"0": {"dias": 1}}})
        assert r.status_code == 400, r.text
        assert b.escritas == []

    def test_sequence_que_nao_e_numero_e_recusada(self):
        with _banco() as b:
            r = client.put(PUT_URL, json={"funil": ATACADO, "cadencia": "novo",
                                          "toques": {"t1": {"dias": 1}}})
        assert r.status_code == 400, r.text
        assert b.escritas == []

    def test_funil_ausente_e_404(self):
        """Não existe mais "aplica nas duas" — `funil` é obrigatório."""
        with _banco() as b:
            r = client.put(PUT_URL, json={"cadencia": "novo",
                                          "toques": {"1": {"dias": 1}}})
        assert r.status_code == 404, r.text
        assert b.escritas == []

    def test_funil_desconhecido_e_404(self):
        with _banco() as b:
            r = client.put(PUT_URL, json={"funil": "inventado", "cadencia": "novo",
                                          "toques": {"1": {"dias": 1}}})
        assert r.status_code == 404, r.text
        assert "inventado" in r.json()["detail"]
        assert b.escritas == []

    def test_cadencia_desconhecida_e_404(self):
        with _banco() as b:
            r = client.put(PUT_URL, json={"funil": ATACADO, "cadencia": "inventada",
                                          "toques": {"1": {"dias": 1}}})
        assert r.status_code == 404, r.text
        assert b.escritas == []

    def test_par_funil_cadencia_invalido_nomeia_as_cadencias_daquele_funil(self):
        """`funil=atacado, cadencia=reposicao` não é um par válido — a recusa nomeia
        as cadências de "João - Atacado" (novo, em_conversa), não a lista genérica
        dos 4 códigos, que confundiria mais do que ajudaria (spec §5)."""
        with _banco() as b:
            r = client.put(PUT_URL, json={"funil": ATACADO, "cadencia": "reposicao",
                                          "toques": {"1": {"dias": 1}}})
        assert r.status_code == 404, r.text
        detalhe = r.json()["detail"]
        assert "novo" in detalhe and "em_conversa" in detalhe
        assert "em_atencao" not in detalhe  # não é cadência de "João - Atacado"
        assert b.escritas == []

    def test_par_invalido_no_funil_recuperacao_diz_que_nao_tem_cadencia(self):
        with _banco() as b:
            r = client.put(PUT_URL, json={"funil": RECUPERACAO, "cadencia": "novo",
                                          "toques": {"1": {"dias": 1}}})
        assert r.status_code == 404, r.text
        assert "nenhuma cadência" in r.json()["detail"]
        assert b.escritas == []

    def test_dias_negativo_e_recusado(self):
        with _banco() as b:
            r = client.put(PUT_URL, json={"funil": ATACADO, "cadencia": "novo",
                                          "toques": {"1": {"dias": -1}}})
        assert r.status_code == 400, r.text
        assert b.escritas == []

    def test_ordem_invertida_entre_toques_e_recusada(self):
        """Toque 3 antes do toque 2 não quebra nada visível no banco — aparece lá na
        frente, como o lead recebendo a despedida antes da oferta."""
        with _banco() as b:
            r = client.put(PUT_URL, json={"funil": ATACADO, "cadencia": "em_conversa",
                                          "toques": {"3": {"dias": 1}}})
        assert r.status_code == 400, r.text
        assert b.escritas == []

    def test_gatilho_zero_e_recusado(self):
        """Espelha o CHECK `followup_joao_cadencia_gatilho_positivo`: zero dia pegaria
        o card no instante em que ele entra na etapa, e a cadência inteira perde o
        sentido de "parado há N dias"."""
        with _banco() as b:
            r = client.put(PUT_URL, json={"funil": REPOSICAO_ATACADO,
                                          "cadencia": "reposicao", "gatilho_dias": 0})
        assert r.status_code == 400, r.text
        assert b.escritas == []


# ═══════════════════════════════════════════════════════════════════════════════
# 5. PUT: a trava de ativação — agora escopada a UM (funil, cadência) por vez
# ═══════════════════════════════════════════════════════════════════════════════
class TestTravaDeAtivacao:

    @pytest.mark.parametrize("funil_codigo,codigo", [
        (REPOSICAO_ATACADO, "em_atencao"), (REPOSICAO_PRIVATE_LABEL, "em_atencao"),
        (REPOSICAO_PRIVATE_LABEL, "reposicao"),
    ])
    def test_ligar_cadencia_bloqueada_e_sempre_recusado(self, funil_codigo, codigo):
        """Era `test_ligar_em_atencao_e_sempre_recusado_hoje`, recusada por
        `toque_sem_template`. Desde a decisão A4 (04/12/2026) a recusa é DEFINITIVA e
        tem código próprio: "Em atenção" (uma mensagem a cada 3 dias) foi revogada, e
        private label / recorrentes só geram alerta de ciclo ao João. Um problema só,
        e ele não manda a pessoa atrás de um template que não destravaria nada."""
        with _banco() as b:
            r = client.put(PUT_URL, json={"funil": funil_codigo,
                                          "cadencia": codigo, "ativa": True})
        assert r.status_code == 400, r.text
        assert b.escritas == [], "ligou (ou gravou) uma cadência bloqueada"
        problemas = _problemas(r)
        assert [(p["codigo"], p["funil"], p["cadencia"], p["sequence"])
                for p in problemas] == [("cadencia_bloqueada", funil_codigo, codigo, None)]
        assert cj.cadencia_do_funil(funil_codigo, codigo).bloqueio in _texto(r)

    def test_nem_com_template_aprovado_a_bloqueada_liga(self):
        """O caminho que ligava "Em atenção" até 04/12 — configurar o template e
        ligar no mesmo PUT — não destrava mais: o bloqueio é decisão (A4), não
        pendência. E não chega nem a consultar a Meta."""
        nome = "joao_atencao_atacado_t1"
        with _banco({"message_templates": _templates(nome)}) as b:
            r = client.put(PUT_URL, json={
                "funil": REPOSICAO_ATACADO, "cadencia": "em_atencao", "ativa": True,
                "toques": {"1": {"template_name": nome}},
            })
        assert r.status_code == 400, r.text
        assert {p["codigo"] for p in _problemas(r)} == {"cadencia_bloqueada"}
        assert b.escritas == []
        assert "message_templates" not in b.tabelas_tocadas

    def test_a_recusa_nomeia_o_funil_e_a_sequencia_de_cada_toque_sem_template(self):
        """O cenário mudou em 05/12/2026: "Em atenção" (o toque sem template de antes)
        agora é barrada antes, por `cadencia_bloqueada`. Toque sem template numa
        cadência que PODE ligar só existe com o banco editado à mão
        (`template_name = ''`), e é para esse caso que a recusa por toque continua."""
        tabelas = {"followup_joao_toque": [
            _toque(REPOSICAO_ATACADO, "reposicao", 1, template_name=""),
            _toque(REPOSICAO_ATACADO, "reposicao", 3, template_name=""),
        ]}
        with _banco(tabelas) as b:
            r = client.put(PUT_URL, json={"funil": REPOSICAO_ATACADO,
                                          "cadencia": "reposicao", "ativa": True})
        assert r.status_code == 400, r.text
        assert b.escritas == []
        sem_template = [p for p in _problemas(r) if p["codigo"] == "toque_sem_template"]
        assert [(p["funil"], p["cadencia"], p["sequence"]) for p in sem_template] == [
            (REPOSICAO_ATACADO, "reposicao", 1), (REPOSICAO_ATACADO, "reposicao", 3)]
        assert "toque 1 não tem template configurado" in _texto(r)
        assert "toque 3 não tem template configurado" in _texto(r)

    def test_a_recusa_nao_vaza_para_o_funil_irmao(self):
        """Ativar "Novo" do Atacado não olha o Private Label — os dois funis deixaram
        de estar acoplados (spec §2, decisão 1). O cenário era "Em atenção" até a A4
        bloqueá-la; a propriedade é a mesma: os templates e a foto do funil-irmão
        (`joao_novo_pl_*`) NÃO existem aqui, e ligar o Atacado passa assim mesmo."""
        nomes = _templates_ligados_de(ATACADO, "novo")
        tabelas = {
            "message_templates": _templates(*nomes),
            TABELA_MIDIA: _fotos_de(ATACADO, "novo"),
        }
        do_irmao = set(_todos_os_templates_de(PRIVATE_LABEL, "novo")) - set(
            _todos_os_templates_de(ATACADO, "novo"))
        assert do_irmao, "o funil-irmão não tem template próprio — teste vazio passa"
        with _banco(tabelas) as b:
            r = client.put(PUT_URL, json={"funil": ATACADO,
                                          "cadencia": "novo", "ativa": True})
        assert r.status_code == 200, r.text
        assert b.escritas_em("followup_joao_cadencia") == [
            {"funil": ATACADO, "cadencia": "novo", "ativa": True}]
        assert not (do_irmao & {n for nomes_ in b.nomes_consultados for n in nomes_})

    def test_ligar_com_tudo_aprovado_passa(self):
        funil_codigo, codigo = CADENCIA_COM_TEMPLATE
        nomes = _todos_os_templates_de(funil_codigo, codigo)
        with _banco({"message_templates": _templates(*nomes),
                     TABELA_MIDIA: _fotos_de(funil_codigo, codigo)}) as b:
            r = client.put(PUT_URL, json={"funil": funil_codigo, "cadencia": codigo,
                                          "ativa": True})
        assert r.status_code == 200, r.text
        assert b.escritas_em("followup_joao_cadencia") == [
            {"funil": funil_codigo, "cadencia": codigo, "ativa": True}]
        assert r.json()["ativa"] is True

    def test_ligar_um_funil_nao_consulta_templates_do_irmao(self):
        """Ligar 'Reposição' do Reposição Atacado não pede os templates do Reposição
        Private Label — cada funil é uma linha própria de liga/desliga agora."""
        funil_codigo, codigo = CADENCIA_COM_TEMPLATE
        nomes = _todos_os_templates_de(funil_codigo, codigo)
        with _banco({"message_templates": _templates(*nomes)}) as b:
            client.put(PUT_URL, json={"funil": funil_codigo, "cadencia": codigo,
                                      "ativa": True})
        nomes_privados = _todos_os_templates_de(REPOSICAO_PRIVATE_LABEL, codigo)
        assert nomes_privados, "o funil-irmão perdeu os templates — teste vazio passa"
        assert not (set(nomes_privados) & set(b.nomes_consultados[0]))

    def test_template_pendente_bloqueia_e_a_recusa_diz_o_status(self):
        """PENDING existe e está certo — a ação é ESPERAR, e é isso que a mensagem tem
        de dizer. "Não está aprovado" devolve a pessoa para a Meta sem saber o que
        procurar."""
        funil_codigo, codigo = CADENCIA_COM_TEMPLATE
        nomes = _todos_os_templates_de(funil_codigo, codigo)
        linhas = _templates(*nomes[:-1]) + _templates(nomes[-1], status="PENDING")
        with _banco({"message_templates": linhas,
                     TABELA_MIDIA: _fotos_de(funil_codigo, codigo)}) as b:
            r = client.put(PUT_URL, json={"funil": funil_codigo, "cadencia": codigo,
                                          "ativa": True})
        assert r.status_code == 400, r.text
        assert b.escritas == []
        assert [p["codigo"] for p in _problemas(r)] == ["template_nao_aprovado"]
        texto = _texto(r)
        assert nomes[-1] in texto and "PENDING" in texto
        assert "aprovação" in texto.lower()

    def test_template_rejeitado_manda_corrigir_e_ressubmeter(self):
        funil_codigo, codigo = CADENCIA_COM_TEMPLATE
        nomes = _todos_os_templates_de(funil_codigo, codigo)
        linhas = _templates(*nomes[:-1]) + _templates(nomes[-1], status="REJECTED")
        with _banco({"message_templates": linhas,
                     TABELA_MIDIA: _fotos_de(funil_codigo, codigo)}):
            r = client.put(PUT_URL, json={"funil": funil_codigo, "cadencia": codigo,
                                          "ativa": True})
        assert r.status_code == 400, r.text
        assert "REJECTED" in _texto(r)
        assert "submeta" in _texto(r).lower()

    def test_template_ausente_da_meta_diz_que_ele_nao_existe(self):
        """Ausente pede CRIAR, não esperar: é o estado em que um nome digitado errado
        na tela cai, e dizer "não aprovado" mandaria a pessoa procurar o que não há."""
        funil_codigo, codigo = CADENCIA_COM_TEMPLATE
        nomes = _todos_os_templates_de(funil_codigo, codigo)
        with _banco({"message_templates": _templates(*nomes[:-1]),
                     TABELA_MIDIA: _fotos_de(funil_codigo, codigo)}):
            r = client.put(PUT_URL, json={"funil": funil_codigo, "cadencia": codigo,
                                          "ativa": True})
        assert r.status_code == 400, r.text
        assert nomes[-1] in _texto(r)
        assert "NÃO EXISTE" in _texto(r)

    def test_espelho_por_canal_com_um_aprovado_basta(self):
        """`message_templates` tem uma linha-espelho POR CANAL e o sync tem buracos —
        ficar com a última linha reprovaria template que a Meta aprovou. Mesmo critério
        de `campaigns/router.api_activate_campaign`."""
        funil_codigo, codigo = CADENCIA_COM_TEMPLATE
        nomes = _todos_os_templates_de(funil_codigo, codigo)
        linhas = (_templates(*nomes[:-1]) + _templates(nomes[-1])
                  + _templates(nomes[-1], status="PENDING"))
        with _banco({"message_templates": linhas,
                     TABELA_MIDIA: _fotos_de(funil_codigo, codigo)}):
            r = client.put(PUT_URL, json={"funil": funil_codigo, "cadencia": codigo,
                                          "ativa": True})
        assert r.status_code == 200, r.text

    def test_mapa_vazio_reprova(self):
        """`{}` é uma RESPOSTA ("a Meta não conhece nenhum desses nomes") e reprova —
        estado inicial de qualquer template que nunca foi submetido."""
        funil_codigo, codigo = CADENCIA_COM_TEMPLATE
        with _banco({"message_templates": [],
                     TABELA_MIDIA: _fotos_de(funil_codigo, codigo)}):
            r = client.put(PUT_URL, json={"funil": funil_codigo, "cadencia": codigo,
                                          "ativa": True})
        assert r.status_code == 400, r.text
        assert {p["codigo"] for p in _problemas(r)} == {"template_nao_aprovado"}
        assert "NÃO EXISTE" in _texto(r)

    def test_falha_na_consulta_faz_fail_open_so_na_regra_de_template(self):
        """`None` é "não deu para consultar" — travar a ativação por um timeout do
        Supabase é pior do que o risco que a guarda cobre (a tela já escolhe entre
        aprovados). O par com o teste acima é o que pega o atalho
        `if not templates: templates = None`."""
        funil_codigo, codigo = CADENCIA_COM_TEMPLATE
        erro = Exception("timeout")
        with _banco({"followup_joao_toque": [],
                     TABELA_MIDIA: _fotos_de(funil_codigo, codigo)},
                    erros={"message_templates": erro}) as b:
            r = client.put(PUT_URL, json={"funil": funil_codigo, "cadencia": codigo,
                                          "ativa": True})
        assert r.status_code == 200, r.text
        assert b.escritas_em("followup_joao_cadencia") == [
            {"funil": funil_codigo, "cadencia": codigo, "ativa": True}]

    def test_fail_open_nao_anistia_o_toque_sem_template(self):
        """Oscilação de banco não é anistia para a metade da regra que não depende da
        Meta: toque SEM NOME continua reprovando. (Cenário de 05/12/2026: o toque
        esvaziado à mão — "Em atenção", o de antes, hoje é barrada pelo bloqueio.)"""
        funil_codigo, codigo = CADENCIA_COM_TEMPLATE
        erro = Exception("timeout")
        tabelas = {"followup_joao_toque": [_toque(funil_codigo, codigo, 1, template_name="")],
                   TABELA_MIDIA: _fotos_de(funil_codigo, codigo)}
        with _banco(tabelas, erros={"message_templates": erro}) as b:
            r = client.put(PUT_URL, json={"funil": funil_codigo, "cadencia": codigo,
                                          "ativa": True})
        assert r.status_code == 400, r.text
        assert [(p["codigo"], p["sequence"]) for p in _problemas(r)] == [
            ("toque_sem_template", 1)]
        assert b.escritas == []

    def test_fail_open_nao_anistia_a_foto_que_falta(self):
        """A outra metade que não depende da Meta (R2, 05/12/2026): template com foto
        no cabeçalho sem URL configurada é recusado mesmo sem conseguir consultar o
        status — e a tabela de fotos ilegível vale como "sem foto" (falha fechada)."""
        funil_codigo, codigo = CADENCIA_COM_TEMPLATE
        erro = Exception("timeout")
        for erros in ({"message_templates": erro},
                      {"message_templates": erro, TABELA_MIDIA: erro}):
            with _banco(erros=erros) as b:
                r = client.put(PUT_URL, json={"funil": funil_codigo, "cadencia": codigo,
                                              "ativa": True})
            assert r.status_code == 400, r.text
            assert [(p["codigo"], p["sequence"]) for p in _problemas(r)] == [
                ("toque_sem_imagem", 2)]
            assert "joao_reposicao_75" in _texto(r)
            assert b.escritas == []

    def test_foto_que_nao_e_https_nao_vale(self):
        """A Meta só busca a mídia por HTTPS; `http://` gravado na tabela é foto que
        não chega (R2)."""
        funil_codigo, codigo = CADENCIA_COM_TEMPLATE
        nomes = _todos_os_templates_de(funil_codigo, codigo)
        fotos = [{**f, "header_url": f["header_url"].replace("https://", "http://")}
                 for f in _fotos_de(funil_codigo, codigo)]
        with _banco({"message_templates": _templates(*nomes), TABELA_MIDIA: fotos}) as b:
            r = client.put(PUT_URL, json={"funil": funil_codigo, "cadencia": codigo,
                                          "ativa": True})
        assert r.status_code == 400, r.text
        assert [p["codigo"] for p in _problemas(r)] == ["toque_sem_imagem"]
        assert b.escritas == []

    def test_desligar_nunca_exige_template(self):
        """Desligar tem de funcionar sempre — inclusive (e principalmente) numa
        cadência quebrada."""
        with _banco() as b:
            r = client.put(PUT_URL, json={"funil": REPOSICAO_ATACADO,
                                          "cadencia": "em_atencao", "ativa": False})
        assert r.status_code == 200, r.text
        assert b.escritas_em("followup_joao_cadencia") == [
            {"funil": REPOSICAO_ATACADO, "cadencia": "em_atencao", "ativa": False}]

    def test_gravar_dias_sem_ligar_nao_exige_template(self):
        with _banco() as b:
            r = client.put(PUT_URL, json={"funil": REPOSICAO_ATACADO,
                                          "cadencia": "em_atencao",
                                          "toques": {"1": {"dias": 5}}})
        assert r.status_code == 200, r.text
        assert len(b.escritas_em("followup_joao_toque")) == 1

    def test_o_template_do_proprio_corpo_conta_na_trava(self):
        """Configurar o template e ligar no MESMO PUT tem de funcionar: a trava olha a
        configuração RESULTANTE, não a que estava no banco antes.

        Cenário de 05/12/2026 (o de antes era "Em atenção", hoje bloqueada pela A4):
        o toque 1 de "Novo" troca de template no próprio PUT. Só o nome NOVO está
        aprovado — o do código (`joao_novo_atacado_1`) não existe na Meta daqui —,
        então o PUT só passa se a trava olhar o corpo."""
        nome = "joao_novo_atacado_1_v2"
        _, do_toque_2 = _templates_ligados_de(ATACADO, "novo")
        tabelas = {"message_templates": _templates(nome, do_toque_2),
                   TABELA_MIDIA: _fotos_de(ATACADO, "novo")}
        with _banco(tabelas) as b:
            r = client.put(PUT_URL, json={
                "funil": ATACADO, "cadencia": "novo", "ativa": True,
                "toques": {"1": {"template_name": nome}},
            })
        assert r.status_code == 200, r.text
        assert b.escritas_em("followup_joao_toque")[0]["template_name"] == nome
        assert r.json()["ativa"] is True
        assert b.nomes_consultados == [sorted([nome, do_toque_2])]

    def test_ativacao_recusada_nao_grava_NADA(self):
        """Nem o gatilho, nem os dias, nem o `ativa`. Uma recusa que grava metade
        deixa a configuração num estado que ninguém pediu — e a tela mostra erro em
        cima de dado já alterado."""
        with _banco() as b:
            r = client.put(PUT_URL, json={"funil": REPOSICAO_ATACADO,
                                          "cadencia": "em_atencao", "ativa": True,
                                          "gatilho_dias": 120,
                                          "toques": {"1": {"dias": 5}}})
        assert r.status_code == 400, r.text
        assert b.escritas == []

    def test_a_consulta_a_meta_leva_so_os_templates_da_cadencia(self):
        funil_codigo, codigo = CADENCIA_COM_TEMPLATE
        nomes = _todos_os_templates_de(funil_codigo, codigo)
        with _banco({"message_templates": _templates(*nomes),
                     TABELA_MIDIA: _fotos_de(funil_codigo, codigo)}) as b:
            client.put(PUT_URL, json={"funil": funil_codigo, "cadencia": codigo,
                                      "ativa": True})
        assert b.nomes_consultados == [sorted(nomes)]

    def test_nao_consulta_a_meta_quando_nao_esta_ligando(self):
        with _banco({"message_templates": []}) as b:
            client.put(PUT_URL, json={"funil": ATACADO, "cadencia": "novo",
                                      "gatilho_dias": 3})
        assert "message_templates" not in b.tabelas_tocadas


# ═══════════════════════════════════════════════════════════════════════════════
# 6. PUT depois de 05/12/2026: as três de prospecção LIGAM — com os toques ligados
#    aprovados na Meta e a foto do toque 2 configurada —, e os campos só-leitura não
#    quebram nada
# ═══════════════════════════════════════════════════════════════════════════════
class TestProspeccaoLigaSoComTemplateAprovadoEFoto:
    """Era `TestProspeccaoNaoLigaHoje` (23/09/2026: "os 22 toques nascem SEM template,
    nenhuma das três pode ser ligada"). A régua de 05/12/2026 (A3 + P4 + R2) REVOGOU
    essa premissa: os toques nascem com o nome do template, e o que a trava protege
    passou a ser o equivalente novo do mesmo estrago —

    ligar uma cadência cujo template não está APROVADO, ou cujo toque 2 não tem a
    FOTO que a Meta exige em cada envio, inscreveria o card, não mandaria mensagem
    nenhuma e caminharia até o fim — inclusive movendo o card para "Em atenção" —
    registrando "não teve resposta" para um lead que nunca foi contatado.

    A trava cobra só os toques LIGADOS: o 3º (`joao_despedida`) fica atrás da chave
    `terceiro_toque` e não pode travar a ativação dos dois primeiros."""

    @pytest.mark.parametrize("funil_codigo", [ATACADO, PRIVATE_LABEL])
    @pytest.mark.parametrize("codigo", PROSPECCAO)
    def test_ligar_sem_aprovacao_e_sem_foto_e_recusado(self, funil_codigo, codigo):
        """O estado de HOJE no banco: nenhum `joao_*` novo em `message_templates`,
        nenhuma foto configurada. Ligar qualquer uma das seis é recusado."""
        with _banco() as b:
            r = client.put(PUT_URL, json={"funil": funil_codigo, "cadencia": codigo,
                                          "ativa": True})
        assert r.status_code == 400, r.text
        assert b.escritas == [], "ligou uma cadência sem template aprovado e sem foto"
        assert {p["codigo"] for p in _problemas(r)} == {
            "toque_sem_imagem", "template_nao_aprovado"}

    @pytest.mark.parametrize("funil_codigo", [ATACADO, PRIVATE_LABEL])
    @pytest.mark.parametrize("codigo", PROSPECCAO)
    def test_com_os_dois_toques_aprovados_e_a_foto_liga_sem_a_despedida(
            self, funil_codigo, codigo):
        """O caminho de saída, e o ponto da P4: com `terceiro_toque` desligado (o
        padrão), a despedida NÃO precisa estar aprovada — ela nem existe na Meta
        daqui, e nem é consultada."""
        ligados = _templates_ligados_de(funil_codigo, codigo)
        assert len(ligados) == 2 and "joao_despedida" not in ligados
        tabelas = {"message_templates": _templates(*ligados),
                   TABELA_MIDIA: _fotos_de(funil_codigo, codigo)}
        with _banco(tabelas) as b:
            r = client.put(PUT_URL, json={"funil": funil_codigo, "cadencia": codigo,
                                          "ativa": True})
        assert r.status_code == 200, r.text
        assert r.json()["ativa"] is True
        assert b.escritas_em("followup_joao_cadencia") == [
            {"funil": funil_codigo, "cadencia": codigo, "ativa": True}]
        assert b.nomes_consultados == [sorted(ligados)]

    @pytest.mark.parametrize("codigo", PROSPECCAO)
    def test_com_o_terceiro_toque_ligado_a_despedida_passa_a_ser_cobrada(self, codigo):
        """A mesma configuração que liga acima é RECUSADA quando a chave está ligada:
        o 3º toque passou a existir, e o template dele não está aprovado."""
        ligados = _templates_ligados_de(ATACADO, codigo)
        tabelas = {"message_templates": _templates(*ligados),
                   TABELA_MIDIA: _fotos_de(ATACADO, codigo),
                   "followup_joao_ajustes": [_ajuste("terceiro_toque", 1)]}
        with _banco(tabelas) as b:
            r = client.put(PUT_URL, json={"funil": ATACADO, "cadencia": codigo,
                                          "ativa": True})
        assert r.status_code == 400, r.text
        assert [(p["codigo"], p["sequence"]) for p in _problemas(r)] == [
            ("template_nao_aprovado", 3)]
        assert "joao_despedida" in _texto(r)
        assert b.escritas_em("followup_joao_cadencia") == []

    @pytest.mark.parametrize("codigo", PROSPECCAO)
    def test_a_recusa_nomeia_TODOS_os_toques_culpados_um_a_um(self, codigo):
        """Um problema por toque, com a sequence dentro — a tela destaca o toque
        culpado, e uma recusa genérica ("faltam templates") obrigaria a pessoa a
        descobrir quais abrindo um por um. Desde 05/12/2026 os culpados são os toques
        LIGADOS (1 e 2; o 3º só com a chave) e a falta é de aprovação e de foto, não
        mais de nome."""
        with _banco():
            r = client.put(PUT_URL, json={"funil": ATACADO, "cadencia": codigo,
                                          "ativa": True})
        problemas = _problemas(r)
        assert all((p["funil"], p["cadencia"]) == (ATACADO, codigo) for p in problemas)
        assert sorted((p["codigo"], p["sequence"]) for p in problemas) == [
            ("template_nao_aprovado", 1), ("template_nao_aprovado", 2),
            ("toque_sem_imagem", 2)]
        texto = _texto(r)
        primeiro, segundo = _templates_ligados_de(ATACADO, codigo)
        assert f"O toque 1 usa o template `{primeiro}`, que NÃO EXISTE na Meta" in texto
        assert f"O toque 2 usa o template `{segundo}`, que NÃO EXISTE na Meta" in texto
        assert f"O toque 2 usa o template `{segundo}`, que tem foto no cabeçalho" in texto

        with _banco({"followup_joao_ajustes": [_ajuste("terceiro_toque", 1)]}):
            r = client.put(PUT_URL, json={"funil": ATACADO, "cadencia": codigo,
                                          "ativa": True})
        assert sorted((p["codigo"], p["sequence"]) for p in _problemas(r)) == [
            ("template_nao_aprovado", 1), ("template_nao_aprovado", 2),
            ("template_nao_aprovado", 3), ("toque_sem_imagem", 2)]

    def test_a_recusa_explica_a_CONSEQUENCIA_nao_so_a_falta(self):
        """O estrago não é "não enviou", é "registrou que não teve resposta"."""
        with _banco():
            r = client.put(PUT_URL, json={"funil": ATACADO, "cadencia": "novo",
                                          "ativa": True})
        assert "não teve resposta" in _texto(r)

    def test_nem_com_o_template_de_METADE_dos_toques(self):
        """Aprovar só uma parte não libera: a trava é por TODO toque ligado. É o caso
        mais provável na prática — a Meta aprova o primeiro texto antes do segundo e
        alguém tenta ligar. (Até 04/12 a "metade" era de toques PREENCHIDOS; com os
        toques nascendo com template, é de toques APROVADOS.)"""
        primeiro, _segundo = _templates_ligados_de(ATACADO, "novo")
        tabelas = {
            "message_templates": _templates(primeiro),
            TABELA_MIDIA: _fotos_de(ATACADO, "novo"),
        }
        with _banco(tabelas) as b:
            r = client.put(PUT_URL, json={"funil": ATACADO, "cadencia": "novo",
                                          "ativa": True})
        assert r.status_code == 400, r.text
        assert b.escritas == []
        assert [(p["codigo"], p["sequence"]) for p in _problemas(r)] == [
            ("template_nao_aprovado", 2)]

    def test_aprovado_sem_a_foto_do_toque_2_nao_liga(self):
        """A outra metade (R2): os dois aprovados e a foto por configurar."""
        ligados = _templates_ligados_de(ATACADO, "novo")
        with _banco({"message_templates": _templates(*ligados)}) as b:
            r = client.put(PUT_URL, json={"funil": ATACADO, "cadencia": "novo",
                                          "ativa": True})
        assert r.status_code == 400, r.text
        assert b.escritas == []
        assert [(p["codigo"], p["sequence"]) for p in _problemas(r)] == [
            ("toque_sem_imagem", 2)]

    def test_preencher_os_tres_pela_TELA_libera_o_liga(self):
        """A tela continua podendo trocar o template de cada toque e ligar no MESMO
        PUT, sem deploy. Template de fora do catálogo não tem cabeçalho de imagem
        conhecido, então não pede foto."""
        nomes = [f"joao_novo_atacado_t{n}" for n in (1, 2, 3)]
        with _banco({"message_templates": _templates(*nomes)}) as b:
            r = client.put(PUT_URL, json={
                "funil": ATACADO, "cadencia": "novo", "ativa": True,
                "toques": {str(i): {"template_name": n}
                           for i, n in enumerate(nomes, start=1)},
            })
        assert r.status_code == 200, r.text
        assert r.json()["ativa"] is True
        assert r.json()["pode_ligar"] is True
        assert b.escritas_em("followup_joao_cadencia") == [
            {"funil": ATACADO, "cadencia": "novo", "ativa": True}]

    def test_desligar_as_tres_continua_sempre_possivel(self):
        """Desligar nunca exige template — inclusive (e principalmente) numa cadência
        que não pode ser ligada."""
        for codigo in PROSPECCAO:
            with _banco() as b:
                r = client.put(PUT_URL, json={"funil": ATACADO, "cadencia": codigo,
                                              "ativa": False})
            assert r.status_code == 200, r.text
            assert b.escritas_em("followup_joao_cadencia") == [
                {"funil": ATACADO, "cadencia": codigo, "ativa": False}]


class TestPutIgnoraOsCamposSoLeitura:
    """A tela ecoa no PUT o objeto de cadência que recebeu do GET — é o caminho mais
    provável de integração, e um campo só-leitura que explode quando ecoado é uma
    armadilha, não uma guarda. Os QUATRO são IGNORADOS EM SILÊNCIO, nunca 400."""

    @pytest.mark.parametrize("campo,valor", [
        ("gatilho_silencio_dias", 9),
        ("etapa_final_rotulo", "Perdido"),
        ("dias_ate_mover", 30),
        # O de 25/09: 30 é escolhido de propósito longe de 3 e de 60 — perto de
        # `ADIAMENTO_ESTOQUE` o `!=` abaixo passaria por coincidência.
        ("adiamento_resposta_dias", 30),
    ])
    def test_um_campo_so_leitura_no_corpo_nao_recusa_nem_grava(self, campo, valor):
        with _banco() as b:
            r = client.put(PUT_URL, json={"funil": ATACADO, "cadencia": "proposta",
                                          campo: valor})
        assert r.status_code == 200, r.text
        assert b.escritas == [], f"gravou `{campo}`, que não é coluna de sobreposição"
        assert r.json()[campo] != valor

    def test_a_cadencia_do_GET_volta_inteira_no_PUT(self):
        """O caso real: a tela devolve a cadência como veio, com um `gatilho_dias`
        mexido. TODAS as chaves só-leitura viajam junto — os três novos, mas também
        `rotulo`, `job_type`, `pode_ligar`, `toques_sem_template`, os `*_codigo` — e
        nenhuma pode estragar a gravação.

        `toques` sai do corpo, e a razão é ANTERIOR a esta entrega: no GET ele é uma
        LISTA e no PUT é um MAPA {sequence: {...}}. Ecoar a lista dá 400
        `toques_invalidos` — recusa correta pela regra que já existe, e não é o que
        este teste mede. Quem consome tem de montar o mapa; está no docstring da rota
        (`toques?: {sequence: {dias?, template_name?}}`)."""
        with _banco():
            payload = client.get(GET_URL).json()
        corpo = dict(_cadencia(_funil(payload, ATACADO), "proposta"))
        corpo.pop("toques")
        assert "gatilho_silencio_dias" in corpo and "dias_ate_mover" in corpo
        assert "adiamento_resposta_dias" in corpo
        corpo.update({"funil": ATACADO, "cadencia": "proposta", "gatilho_dias": 3})
        with _banco() as b:
            r = client.put(PUT_URL, json=corpo)
        assert r.status_code == 200, r.text
        # `ativa` veio no eco e FOI gravado — e tem de ser assim: `ativa` é campo
        # EDITÁVEL, não só-leitura, e o valor ecoado (False) é o que o GET acabou de
        # dizer. O que este teste separa é editável de só-leitura, não "ignore tudo".
        assert b.escritas_em("followup_joao_cadencia") == [
            {"funil": ATACADO, "cadencia": "proposta", "gatilho_dias": 3,
             "ativa": False}]
        resolvida = r.json()
        assert resolvida["gatilho_dias"] == 3
        assert resolvida["gatilho_silencio_dias"] == 0
        assert resolvida["etapa_final_rotulo"] == "Em atenção"
        assert resolvida["dias_ate_mover"] == 1
        assert resolvida["adiamento_resposta_dias"] == cj.ADIAMENTO_RESPOSTA.days

    def test_a_resposta_do_PUT_traz_os_quatro_campos(self):
        """O GET e o PUT devolvem a MESMA forma de cadência — a tela consome os dois
        com um tipo só, e um campo faltando no PUT quebraria o cabeçalho depois de
        salvar. Foi o que quase aconteceu com os três de 23/09, e o quarto entra pela
        mesma porta: `_cadencia_payload` monta a resposta dos dois verbos."""
        with _banco():
            r = client.put(PUT_URL, json={"funil": ATACADO, "cadencia": "novo",
                                          "gatilho_dias": 4})
        corpo = r.json()
        assert corpo["gatilho_silencio_dias"] == 2
        assert corpo["etapa_final_rotulo"] == "Em atenção"
        assert corpo["dias_ate_mover"] == 1
        assert corpo["adiamento_resposta_dias"] == cj.ADIAMENTO_RESPOSTA.days

    def test_gravar_dias_e_template_de_proposta_funciona_normalmente(self):
        """A cadência nova não é um caso especial do PUT: o par (funil, cadência) é
        `(atacado, proposta)` e o resto da rota não mudou."""
        with _banco() as b:
            r = client.put(PUT_URL, json={
                "funil": ATACADO, "cadencia": "proposta",
                "toques": {"2": {"dias": 2, "template_name": "joao_proposta_t2"}},
            })
        assert r.status_code == 200, r.text
        gravada = b.escritas_em("followup_joao_toque")[0]
        assert (gravada["funil"], gravada["cadencia"], gravada["toque"]) == (
            ATACADO, "proposta", 2)
        assert gravada["dias"] == 2
        assert gravada["template_name"] == "joao_proposta_t2"
        t2 = r.json()["toques"][1]
        assert t2["dias"] == 2
        # O que o código manda por baixo — régua de 05/12/2026: dia 3 (era 1) e o
        # template já nasce declarado (era nulo).
        assert t2["dias_codigo"] == 3
        assert t2["template_name_codigo"] == "joao_proposta_2"

    def test_proposta_do_atacado_nao_vaza_para_o_private_label(self):
        with _banco() as b:
            client.put(PUT_URL, json={"funil": ATACADO, "cadencia": "proposta",
                                      "toques": {"1": {"template_name": "so_atacado"}}})
        assert [(x["funil"], x["cadencia"]) for x in
                b.escritas_em("followup_joao_toque")] == [(ATACADO, "proposta")]


# ═══════════════════════════════════════════════════════════════════════════════
# 2d. GET: a jornada da Reposição — etapas vivas e o toque que MOVE (spec 26/09)
#
# Os dois campos que entraram em 26/09/2026 existem para a tela contar a jornada
# inteira ("Entra em Cliente Ativo · o 1º toque move para Já chamado · no fim move
# para Em atenção") sem ter uma única key de etapa escrita no frontend. Toda asserção
# aqui é sobre RÓTULO: `chamado_reposicao`, `novo` ou `em_atencao` aparecendo no
# payload seria a regressão que a entrega de 21/09 apagou.
# ═══════════════════════════════════════════════════════════════════════════════
class TestEtapasVivasEToqueQueMove:

    # Keys de ETAPA que a tela nunca pode receber. `em_atencao` e `proposta_enviada`
    # entram na lista mesmo sendo também CÓDIGOS de cadência — e é por isso que a
    # varredura abaixo tira `codigo`/`job_type`/`gatilho_stage_key` antes de olhar:
    # ali a string é o nome da cadência (contrato de 18/09), não uma etapa vazada.
    KEYS_CRUAS = ("chamado_reposicao", "em_atencao", "proposta_enviada", "respondeu")

    # Quantos toques o código declara, somando as 11 cadências dos 6 funis (régua de
    # 05/12/2026): (3+3+3) em Atacado, os mesmos em Private Label, (3+1) na Reposição
    # do Atacado, (4+1) na do Private Label e 3 no pós-kit da Degustação. Eram 32.
    TOTAL_DE_TOQUES = 30

    @pytest.mark.parametrize("funil_codigo", [REPOSICAO_ATACADO,
                                              REPOSICAO_PRIVATE_LABEL])
    def test_reposicao_vive_em_DUAS_etapas_e_as_duas_vem_em_rotulo(self, funil_codigo):
        """A decisão 6 da spec §2.1 dita para a tela: a esteira entra em "Cliente
        Ativo" e CONTINUA VIVA depois do move para "Já chamado". Uma lista de um
        elemento aqui significaria que o toque 1 mata os toques 2, 3 e 4."""
        with _banco():
            payload = client.get(GET_URL).json()
        c = _cadencia(_funil(payload, funil_codigo), "reposicao")
        assert c["etapas_vivas_rotulos"] == ["Cliente Ativo", "Já chamado"]

    def test_as_outras_oito_cadencias_vivem_numa_etapa_so(self):
        """O default `etapas_vivas=()` é o que mantém as quatro de prospecção (e
        "Em atenção") com o comportamento de etapa única que sempre tiveram. Uma
        segunda etapa aparecendo aqui é vazamento da mudança de 26/09."""
        with _banco():
            payload = client.get(GET_URL).json()
        for f in _joao(payload)["funis"]:
            for c in f["cadencias"]:
                if c["codigo"] == "reposicao":
                    continue
                assert c["etapas_vivas_rotulos"] == [c["gatilho_stage_rotulo"]], (
                    f'{f["codigo"]}/{c["codigo"]}')

    def test_a_MESMA_key_vira_rotulos_DIFERENTES_em_funis_diferentes(self):
        """`novo` é "Novo" na prospecção e "Cliente Ativo" na Reposição. É por isso
        que a tradução é `cadencia.rotulo_da_etapa` (POR CADÊNCIA) e não um mapa
        global key→rótulo: o mapa global reintroduziria a ambiguidade que
        funil-primeiro corrigiu em 21/09."""
        with _banco():
            payload = client.get(GET_URL).json()
        novo = _cadencia(_funil(payload, ATACADO), "novo")
        reposicao = _cadencia(_funil(payload, REPOSICAO_ATACADO), "reposicao")
        assert novo["gatilho_stage_key"] == reposicao["gatilho_stage_key"] == "novo"
        assert novo["etapas_vivas_rotulos"] == ["Novo"]
        assert reposicao["etapas_vivas_rotulos"][0] == "Cliente Ativo"

    def test_nenhuma_key_crua_de_etapa_vaza_no_payload_inteiro(self):
        """A varredura, e ela vale mais que as asserções pontuais: o contrato é
        "a tela nunca recebe key", não "estes três campos estão certos"."""
        import json
        with _banco():
            payload = client.get(GET_URL).json()
        for f in _joao(payload)["funis"]:
            for c in f["cadencias"]:
                # As três exceções declaradas: `gatilho_stage_key` existe desde 18/09
                # e a tela não o exibe (ela usa `gatilho_stage_rotulo`); `codigo` e
                # `job_type` carregam o nome da CADÊNCIA, que por acaso coincide com
                # uma key de etapa em `em_atencao` e em `proposta`.
                sem_as_excecoes = {k: v for k, v in c.items()
                                   if k not in ("gatilho_stage_key", "codigo",
                                                "job_type")}
                texto = json.dumps(sem_as_excecoes, ensure_ascii=False)
                for key in self.KEYS_CRUAS:
                    assert key not in texto, f'{f["codigo"]}/{c["codigo"]}: {key}'

    @pytest.mark.parametrize("funil_codigo,quantos", [
        # 3 toques no Atacado desde 05/12/2026 (A4: 45/75/105); o Private Label
        # segue declarado com 4.
        (REPOSICAO_ATACADO, 3), (REPOSICAO_PRIVATE_LABEL, 4)])
    def test_so_o_toque_1_da_reposicao_move(self, funil_codigo, quantos):
        with _banco():
            payload = client.get(GET_URL).json()
        toques = _cadencia(_funil(payload, funil_codigo), "reposicao")["toques"]
        assert [t["move_para_rotulo"] for t in toques] == (
            ["Já chamado"] + [None] * (quantos - 1))

    def test_todos_os_outros_toques_nao_movem_nada(self):
        """Só DOIS dos 30 toques movem card (o toque 1 de cada Reposição). Um
        `move_para_rotulo` não-nulo numa cadência de prospecção seria um card saindo
        da etapa vigiada no meio da esteira — e, sem `etapas_vivas`, a esteira
        morrendo ali."""
        with _banco():
            payload = client.get(GET_URL).json()
        movem = [(f["codigo"], c["codigo"], t["sequence"])
                 for f in _joao(payload)["funis"] for c in f["cadencias"]
                 for t in c["toques"] if t["move_para_rotulo"] is not None]
        assert movem == [(REPOSICAO_ATACADO, "reposicao", 1),
                         (REPOSICAO_PRIVATE_LABEL, "reposicao", 1)]

    def test_o_campo_existe_em_TODO_toque_mesmo_nulo(self):
        """Chave ausente e chave nula não são a mesma coisa para a tela: ausente vira
        `undefined` no TypeScript e escapa do `!== null` de quem escreveu a frase."""
        with _banco():
            payload = client.get(GET_URL).json()
        vistos = 0
        for f in _joao(payload)["funis"]:
            for c in f["cadencias"]:
                for t in c["toques"]:
                    assert "move_para_rotulo" in t
                    vistos += 1
        assert vistos == self.TOTAL_DE_TOQUES, vistos

    def test_sobrepor_os_dias_do_toque_1_nao_apaga_o_move(self):
        """`move_para` é topologia do funil, não prazo: o banco sobrepõe dias e
        template, e `resolver_cadencia` tem de carregar o resto do toque intacto.
        Apagar aqui deixaria o card parado em "Cliente Ativo" para sempre, com a
        esteira rodando por cima dele."""
        tabelas = {"followup_joao_toque": [
            _toque(REPOSICAO_ATACADO, "reposicao", 1, dias=2,
                   template_name="joao_reposicao_atacado_t1")]}
        with _banco(tabelas):
            payload = client.get(GET_URL).json()
        t1 = _cadencia(_funil(payload, REPOSICAO_ATACADO), "reposicao")["toques"][0]
        assert t1["dias"] == 2
        assert t1["move_para_rotulo"] == "Já chamado"

    def test_o_PUT_devolve_a_cadencia_com_os_dois_campos_novos(self):
        """GET e PUT devolvem a MESMA forma — a tela consome os dois com um tipo só,
        e um campo faltando no PUT apagaria a jornada do cabeçalho depois de salvar."""
        with _banco():
            r = client.put(PUT_URL, json={"funil": REPOSICAO_ATACADO,
                                          "cadencia": "reposicao",
                                          "gatilho_dias": 50})
        assert r.status_code == 200, r.text
        corpo = r.json()
        assert corpo["etapas_vivas_rotulos"] == ["Cliente Ativo", "Já chamado"]
        assert corpo["toques"][0]["move_para_rotulo"] == "Já chamado"


# ═══════════════════════════════════════════════════════════════════════════════
# 2e. GET: `joao.ajustes` — os dois números do MOTOR (spec 2026-09-26 §3.5)
#
# Eles não são por cadência: valem para as cinco esteiras somadas. Por isso viajam
# UMA vez, fora dos funis, e com o par `*_codigo` no mesmo padrão de
# `gatilho_dias_codigo` — sem ele a tela mostra 250 e ninguém descobre que o padrão
# era 100 nem como voltar.
#
# NENHUMA asserção escreve 100 ou 30 à mão: o contrato é `service.AJUSTES_PADRAO`,
# seja ele qual for. Um literal aqui recriaria, no lugar mais difícil de ver, a
# segunda fonte de verdade que o par `*_codigo` existe para apagar.
# ═══════════════════════════════════════════════════════════════════════════════
class TestAjustesGlobaisNoGet:

    def test_o_bloco_existe_com_os_dois_valores_e_os_dois_defaults(self):
        with _banco():
            ajustes = _joao(client.get(GET_URL).json())["ajustes"]
        for chave, padrao in AJUSTES_PADRAO.items():
            assert ajustes[chave] == padrao
            assert ajustes[f"{chave}_codigo"] == padrao

    def test_as_chaves_do_payload_sao_EXATAMENTE_as_do_motor(self):
        """Uma chave que exista só de um lado é configuração que a tela grava e o
        motor nunca lê — o pior modo de falha de uma tela de configuração, e o que o
        CHECK `followup_joao_ajustes_chave_valida` barra do lado do banco."""
        with _banco():
            ajustes = _joao(client.get(GET_URL).json())["ajustes"]
        esperado = set(AJUSTES_PADRAO) | {f"{k}_codigo" for k in AJUSTES_PADRAO}
        # 05/12/2026 (E15): dois METADADOS viajam junto, com prefixo `_` — a tela
        # desenha interruptor ou número a partir deles. Não são ajustes, e as chaves
        # DENTRO deles também têm de ser exatamente as do motor.
        assert set(ajustes) == esperado | METADADOS_DOS_AJUSTES
        for metadado in METADADOS_DOS_AJUSTES:
            assert set(ajustes[metadado]) == set(AJUSTES_PADRAO), metadado

    def test_a_linha_do_banco_vence_o_codigo_e_o_codigo_continua_visivel(self):
        tabelas = {"followup_joao_ajustes": [_ajuste("teto_diario_disparos", 250)]}
        with _banco(tabelas):
            ajustes = _joao(client.get(GET_URL).json())["ajustes"]
        assert ajustes["teto_diario_disparos"] == 250
        assert ajustes["teto_diario_disparos_codigo"] == \
            AJUSTES_PADRAO["teto_diario_disparos"]
        # A outra chave não foi tocada: a tabela é chave/valor, não um objeto único.
        assert ajustes["adiamento_estoque_dias"] == \
            AJUSTES_PADRAO["adiamento_estoque_dias"]

    def test_tabela_inexistente_cai_nos_defaults_sem_derrubar_o_GET(self):
        """A migration 20260926 é aplicada À MÃO: até lá o PostgREST responde
        PGRST205. Fail-CLOSED para os defaults é o certo — tratar "não li" como "sem
        teto" seria o incidente de 16/09 (888 templates em 6 minutos) por uma tabela
        que ninguém criou."""
        erro = Exception("PGRST205: Could not find the table 'followup_joao_ajustes'")
        with _banco(erros={"followup_joao_ajustes": erro}):
            r = client.get(GET_URL)
        assert r.status_code == 200, r.text
        ajustes = _joao(r.json())["ajustes"]
        # Fora os dois metadados de 05/12/2026 (`_tipos`, `_limites`), que não vêm da
        # tabela: os VALORES são todos os de código.
        assert METADADOS_DOS_AJUSTES <= set(ajustes)
        assert {k: v for k, v in ajustes.items() if k not in METADADOS_DOS_AJUSTES} == {
            **AJUSTES_PADRAO,
            **{f"{k}_codigo": v for k, v in AJUSTES_PADRAO.items()},
        }

    def test_os_ajustes_NAO_entram_no_payload_de_cadencia_nenhuma(self):
        """Repetir um número global dentro de cinco cadências criaria cinco cópias e
        a pergunta "qual delas vale?" — a classe de ambiguidade que o ramo do João já
        pagou caro uma vez."""
        with _banco():
            payload = client.get(GET_URL).json()
        for f in _joao(payload)["funis"]:
            for c in f["cadencias"]:
                for chave in AJUSTES_PADRAO:
                    assert chave not in c, f'{f["codigo"]}/{c["codigo"]}: {chave}'

    def test_a_valeria_nao_ganha_bloco_de_ajustes(self):
        """O teto diário é dos JOB_TYPES do João (spec §4). O caminho `standard` da
        ValerIA é o único follow-up que roda em produção e não entra nesta regra —
        nem no payload dela."""
        with _banco():
            payload = client.get(GET_URL).json()
        assert "ajustes" not in payload
        assert "ajustes" not in payload["valeria"]


# ═══════════════════════════════════════════════════════════════════════════════
# 2f. PUT: gravar os ajustes globais — MESMA rota, corpo com `ajustes`
#
# Mesma rota porque o CRM proxia o FastAPI rota por rota: cada rota nova custa um
# arquivo de proxy no Next, e um proxy esquecido é um 404 que só aparece quando
# alguém clica em Salvar em produção.
# ═══════════════════════════════════════════════════════════════════════════════
class TestPutAjustesGlobais:

    def test_grava_os_dois_de_uma_vez_na_tabela_chave_valor(self):
        with _banco() as b:
            r = client.put(PUT_URL, json={"ajustes": {"teto_diario_disparos": 250,
                                                      "adiamento_estoque_dias": 7}})
        assert r.status_code == 200, r.text
        assert b.escritas_em("followup_joao_ajustes") == [
            {"chave": "adiamento_estoque_dias", "valor": 7},
            {"chave": "teto_diario_disparos", "valor": 250},
        ]
        assert r.json()["teto_diario_disparos"] == 250
        assert r.json()["adiamento_estoque_dias"] == 7

    def test_o_upsert_usa_a_chave_primaria_da_tabela(self):
        """`on_conflict` errado transforma edição em linha duplicada — e a segunda
        nunca é lida, então a tela mostra o valor novo e o motor usa o velho."""
        with _banco() as b:
            client.put(PUT_URL, json={"ajustes": {"teto_diario_disparos": 250}})
        assert [e["on_conflict"] for e in b.escritas] == ["chave"]

    def test_grava_so_o_que_veio_no_corpo(self):
        """Ausente é "não mexe": mandar o teto não pode carimbar o adiamento com o
        default de código, que é como uma tela que ecoa o objeto inteiro congela um
        número que ninguém escolheu."""
        with _banco() as b:
            client.put(PUT_URL, json={"ajustes": {"teto_diario_disparos": 250}})
        assert [x["chave"] for x in b.escritas_em("followup_joao_ajustes")] == [
            "teto_diario_disparos"]

    def test_grava_quem_editou_quando_o_corpo_diz(self):
        with _banco() as b:
            client.put(PUT_URL, json={"ajustes": {"teto_diario_disparos": 250},
                                      "atualizado_por": "joao@canastra"})
        assert b.escritas_em("followup_joao_ajustes")[0]["atualizado_por"] == \
            "joao@canastra"

    def test_a_resposta_e_o_bloco_de_ajustes_ja_resolvido(self):
        """A tela substitui o bloco pelo que o PUT devolveu, igual faz com a cadência:
        forma diferente entre GET e PUT quebraria os campos depois de salvar."""
        with _banco() as b:
            r = client.put(PUT_URL, json={"ajustes": {"teto_diario_disparos": 250}})
        corpo = r.json()
        assert set(corpo) == set(AJUSTES_PADRAO) | {
            f"{k}_codigo" for k in AJUSTES_PADRAO} | METADADOS_DOS_AJUSTES
        # E o valor que voltou é o que ACABOU de ser gravado, lido de volta da tabela.
        assert corpo["teto_diario_disparos"] == 250
        assert b.tabelas["followup_joao_ajustes"] == [
            {"chave": "teto_diario_disparos", "valor": 250}]

    @pytest.mark.parametrize("chave", ["teto_diario_disparos",
                                       "adiamento_estoque_dias"])
    @pytest.mark.parametrize("valor", [0, -1, -100])
    def test_valor_menor_que_1_e_recusado_nomeando_o_campo(self, chave, valor):
        """Espelha o CHECK `followup_joao_ajustes_valor_positivo`. Zero tem
        significado perigoso e DIFERENTE em cada chave: teto 0 para o motor em
        silêncio; adiamento 0 faz o toque seguinte sair por cima de quem acabou de
        dizer que não precisa."""
        with _banco() as b:
            r = client.put(PUT_URL, json={"ajustes": {chave: valor}})
        assert r.status_code == 400, r.text
        assert _problemas(r)[0]["codigo"] == "ajuste_invalido"
        assert chave in _texto(r)
        assert b.escritas == [], "recusou e gravou assim mesmo"

    @pytest.mark.parametrize("valor", ["250", 2.5, True, [250], {"v": 250}])
    def test_valor_que_nao_e_inteiro_e_recusado(self, valor):
        """`True` está na lista de propósito: em Python `isinstance(True, int)` é
        verdadeiro, e um teto de "True" viraria 1 no banco — um disparo por dia, em
        silêncio."""
        with _banco() as b:
            r = client.put(PUT_URL, json={"ajustes": {"teto_diario_disparos": valor}})
        assert r.status_code == 400, r.text
        assert _problemas(r)[0]["codigo"] == "ajuste_invalido"
        assert b.escritas == []

    def test_chave_desconhecida_e_recusada_nomeando_as_validas(self):
        """O erro de digitação da tela ("teto_diario" em vez de
        "teto_diario_disparos") gravaria uma linha que o código nunca lê: a tela
        mostraria o valor novo e o motor seguiria com o antigo."""
        with _banco() as b:
            r = client.put(PUT_URL, json={"ajustes": {"teto_diario": 250}})
        assert r.status_code == 400, r.text
        assert _problemas(r)[0]["codigo"] == "ajuste_desconhecido"
        assert "teto_diario_disparos" in _texto(r)
        assert b.escritas == []

    def test_uma_chave_invalida_nao_grava_a_valida_que_veio_junto(self):
        """Recusa não grava NADA — gravar metade deixaria a configuração num estado
        que ninguém pediu, com a tela mostrando erro em cima de dado já alterado.
        Mesma disciplina do PUT por cadência."""
        with _banco() as b:
            r = client.put(PUT_URL, json={"ajustes": {"teto_diario_disparos": 250,
                                                      "adiamento_estoque_dias": 0}})
        assert r.status_code == 400, r.text
        assert b.escritas == []

    def test_ajustes_que_nao_e_objeto_e_recusado(self):
        with _banco() as b:
            r = client.put(PUT_URL, json={"ajustes": 250})
        assert r.status_code == 400, r.text
        assert _problemas(r)[0]["codigo"] == "ajustes_invalidos"
        assert b.escritas == []

    def test_null_apaga_a_sobreposicao_e_o_codigo_volta_a_valer(self):
        """Ausente e `null` não são a mesma coisa — é o mesmo botão de desfazer dos
        toques. Aqui ele tem de APAGAR a linha: a ausência dela é a única forma de
        "vale o default de código" numa tabela chave/valor."""
        tabelas = {"followup_joao_ajustes": [_ajuste("teto_diario_disparos", 250)]}
        with _banco(tabelas) as b:
            r = client.put(PUT_URL, json={"ajustes": {"teto_diario_disparos": None}})
        assert r.status_code == 200, r.text
        assert b.apagadas == [{"tabela": "followup_joao_ajustes",
                               "filtros": [("chave", "teto_diario_disparos")]}]
        assert b.tabelas["followup_joao_ajustes"] == []
        assert r.json()["teto_diario_disparos"] == \
            AJUSTES_PADRAO["teto_diario_disparos"]

    def test_corpo_sem_ajuste_nenhum_nao_toca_o_banco(self):
        with _banco() as b:
            r = client.put(PUT_URL, json={"ajustes": {}})
        assert r.status_code == 200, r.text
        assert b.escritas == [] and b.apagadas == []

    def test_o_caminho_dos_ajustes_nao_pede_funil_nem_cadencia(self):
        """Eles valem para as CINCO esteiras: exigir um funil obrigaria a tela a
        escolher um arbitrário para hospedar um número global."""
        with _banco():
            r = client.put(PUT_URL, json={"ajustes": {"teto_diario_disparos": 250}})
        assert r.status_code == 200, r.text

    def test_o_PUT_por_cadencia_continua_intacto_ao_lado(self):
        """Os dois corpos não se cruzam: o payload de cadência não tem a chave
        `ajustes`, e o dos ajustes não tem `funil`. Um PUT de cadência que caísse no
        ramo novo devolveria o bloco de ajustes no lugar da cadência."""
        with _banco() as b:
            r = client.put(PUT_URL, json={"funil": ATACADO, "cadencia": "novo",
                                          "gatilho_dias": 3})
        assert r.status_code == 200, r.text
        assert r.json()["codigo"] == "novo"
        assert [e["tabela"] for e in b.escritas] == ["followup_joao_cadencia"]

    def test_a_chave_ajustes_e_quem_DECIDE_a_rota(self):
        """Ela não é um campo só-leitura que a tela possa ecoar por acidente: o
        payload de cadência do GET não a contém. Um corpo que trouxesse as duas
        coisas é tratado como ajuste, e o funil/cadência é ignorado — melhor que
        gravar os dois e deixar metade sem resposta."""
        with _banco() as b:
            r = client.put(PUT_URL, json={"funil": ATACADO, "cadencia": "novo",
                                          "gatilho_dias": 3,
                                          "ajustes": {"teto_diario_disparos": 250}})
        assert r.status_code == 200, r.text
        assert "codigo" not in r.json()
        assert [e["tabela"] for e in b.escritas] == ["followup_joao_ajustes"]
