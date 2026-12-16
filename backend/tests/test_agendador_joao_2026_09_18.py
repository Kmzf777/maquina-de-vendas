"""Agendador das cadências do João — quem CRIA os jobs (Task J3, 2026-09-18).

A Task J1 declarou as cadências (`follow_up/cadence_joao.py`), a J2 escreveu o handler
que consome os jobs (`scheduler._process_joao_touch`). Entre as duas faltava quem varre
o funil e cria o job — é isto, e é o único ponto do motor do João que decide QUEM
recebe.

──────────────────────────────────────────────────────────────────────────────
O ACHADO QUE ESTA TASK RESOLVE: `reposicao` e `em_atencao` VIGIAM A MESMA ETAPA
──────────────────────────────────────────────────────────────────────────────

As duas olham `stage_key='novo'` do funil de Reposição — aos 45 e aos 90 dias. O desenho
antigo (esteira-campanha, apagado na J0) não colidia porque a esteira MOVIA o card ao
terminar; este handler não move card nenhum. Sem uma regra explícita, no dia em que
alguém preencher o template de "Em atenção" pela tela (Task J5) o mesmo card passaria a
casar os DOIS gatilhos, e receberia duas cadências ao mesmo tempo.

A REGRA ESCOLHIDA (ver `follow_up/service.py::motivo_para_pular_joao`) é uma PARTIÇÃO
sobre um único booleano — "a Reposição já se esgotou neste card?":

    reposicao   só pega card com reposicao_concluida == False
    em_atencao  só pega card com reposicao_concluida == True

Por ser partição, e não uma diferença de prazo, ela é airtight: não existe estado do
card em que as duas sejam elegíveis — nem no dia 90, nem em nenhum outro. É o que o
teste `test_os_dois_gatilhos_nunca_disparam_para_o_mesmo_card` prova por enumeração.

O ALTERNATIVO REJEITADO: "em_atencao pega 90+ dias E que não está elegível para
reposicao". Depende do RELÓGIO (cooldown, prazos editáveis pela tela) — e os prazos são
justamente o que a ata manda deixar o João editar (33:28). Bastaria ele subir o gatilho
de Reposição para 120 dias para as duas voltarem a colidir, em silêncio.
"""
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from app.follow_up import service as S
from app.follow_up import cadence_joao as C


# Segunda-feira, 10:00 em São Paulo — dentro da janela comercial, para que os offsets
# de dia inteiro caiam em horários previsíveis sem o clamp mexer neles.
NOW = datetime(2026, 9, 14, 13, 0, tzinfo=timezone.utc)

JOAO_CHANNEL = {
    "id": "ch-joao",
    "provider": "meta_cloud",
    "provider_config": {"phone_number_id": S.JOAO_PHONE_NUMBER_ID},
}


# ═══════════════════════════════════════════════════════════════════════════════
# Dublê do Supabase — roteia por TABELA, em vez de encadear MagicMock
# ═══════════════════════════════════════════════════════════════════════════════
class _FakeTable:
    def __init__(self, nome: str, fake: "_FakeSupabase"):
        self.nome = nome
        self.fake = fake
        self.op = "select"
        self.payload = None
        self.filtros: list = []

    # encadeamento — nenhum destes filtra de verdade; o teste controla `rows`
    def select(self, *a, **k):
        self.op = "select"
        return self

    def eq(self, col, val):
        self.filtros.append(("eq", col, val))
        return self

    def in_(self, col, val):
        self.filtros.append(("in", col, list(val)))
        return self

    # gte/lte/lt REGISTRAM desde 26/09: o teto diário conta por dia de
    # America/Sao_Paulo, e o único lugar onde esse recorte aparece é nos limites que a
    # consulta manda. O dublê não filtra (o teste controla `rows`), então sem gravar
    # os limites a virada de dia seria intestavél.
    def gte(self, col, val=None):
        self.filtros.append(("gte", col, val))
        return self

    def lte(self, col, val=None):
        self.filtros.append(("lte", col, val))
        return self

    def lt(self, col, val=None):
        self.filtros.append(("lt", col, val))
        return self

    def order(self, *a, **k):
        return self

    def limit(self, *a):
        return self

    # `range` desde 05/10/2026: a leitura da trava de matrícula pagina (o PostgREST
    # corta em 1.000 linhas). O dublê devolve tudo de uma vez, e uma página incompleta
    # encerra a paginação — o comportamento dos testes antigos não muda.
    def range(self, *a):
        return self

    def single(self):
        return self

    @property
    def not_(self):
        return self

    def insert(self, rows):
        self.op = "insert"
        self.payload = rows
        self.fake.inserts.append((self.nome, rows))
        return self

    def update(self, payload):
        self.op = "update"
        self.payload = payload
        return self

    def execute(self):
        if self.op == "update":
            self.fake.updates.append((self.nome, self.payload, self.filtros))
            return SimpleNamespace(data=[])
        if self.op == "insert":
            return SimpleNamespace(data=self.payload)
        self.fake.selects.append((self.nome, self.filtros))
        return SimpleNamespace(data=self.fake.rows.get(self.nome, []))


class _FakeSupabase:
    def __init__(self, rows=None, rpc_rows=None, tabelas_quebradas=()):
        self.rows = rows or {}
        self.rpc_rows = rpc_rows if rpc_rows is not None else []
        self.tabelas_quebradas = set(tabelas_quebradas)
        self.inserts: list = []
        self.updates: list = []
        self.selects: list = []
        self.rpcs: list = []

    def table(self, nome):
        if nome in self.tabelas_quebradas:
            raise RuntimeError(f"relation '{nome}' does not exist (PGRST205)")
        return _FakeTable(nome, self)

    def rpc(self, nome, args):
        self.rpcs.append((nome, args))
        linhas = self.rpc_rows
        if callable(linhas):
            linhas = linhas(nome, args)
        return SimpleNamespace(execute=lambda: SimpleNamespace(data=linhas))


def _linha_rpc(n=1, deal=None, lead=None):
    return {
        "lead_id": lead or f"lead-{n}",
        "deal_id": deal or f"deal-{n}",
        "stage_id": "stage-novo",
        "last_speaker": "nos",
        # RECENTE desde 05/12/2026: a prospecção ganhou a trava de base fria
        # (`service.motivo_base_fria`, 14 dias). Era 01/08 (44 dias antes do NOW), e
        # nenhum card de Novo/Em conversa/Proposta entraria. 3 dias respeita o silêncio
        # de 2 dias do gatilho e fica dentro do limite.
        "last_message_at": "2026-09-11T13:00:00+00:00",
    }


def _overrides(**por_codigo):
    """`{"reposicao": {"ativa": True}}` → liga a cadência deste CÓDIGO em TODOS os
    funis-irmãos que a possuem — o equivalente, no eixo funil-primeiro, ao "liga nas
    duas linhas" de antes (ex. `novo` liga em `atacado` E `private_label`; `reposicao`
    liga em `reposicao_atacado` E `reposicao_private_label`). Devolve a forma nova que
    `carregar_overrides_joao` produz: `{funil: {codigo: {...}}}`.

    Para ligar um funil só (provar que eles não vazam um para o outro), monte o dict
    `{funil: {codigo: {...}}}` na mão — ver
    `test_cadencia_ativa_so_num_funil_nao_vaza_para_o_outro`.
    """
    resultado: dict[str, dict] = {}
    for codigo, valores in por_codigo.items():
        for f in C.FUNIS:
            if any(c.codigo == codigo for c in f.cadencias):
                resultado.setdefault(f.codigo, {})[codigo] = valores
    return resultado


def _toques_com_template(codigo: str) -> dict[int, dict]:
    """Sobreposição que preenche um template em CADA toque da cadência `codigo`.

    De 23/09 a 04/12/2026 as três cadências de prospecção nasciam sem template e todo
    teste do agendamento precisava disto. A régua de 05/12/2026 (A3 + P4) revogou a
    regra: os toques nascem com o nome do template. O helper segue servindo a "Em
    atenção" (a única ainda sem template no código) e ao teste da trava de ativação.
    """
    quantos = max(
        (len(c.touches) for f in C.FUNIS for c in f.cadencias if c.codigo == codigo),
        default=0,
    )
    return {i: {"template_name": f"joao_{codigo}_t{i}"} for i in range(1, quantos + 1)}


def _ligada(codigo: str, **extras) -> dict:
    """`_overrides` com a cadência LIGADA de verdade.

    RÉGUA DE 05/12/2026 (A3 + P4): os toques da prospecção voltaram a NASCER com o nome
    do template (`joao_novo_atacado_1`, …), então ligar não exige mais preencher nada —
    até 04/12 este helper inventava `joao_<codigo>_t<n>` em cada toque, porque a regra
    era "todos nascem sem template". Usar os templates REAIS é o que faz a varredura
    passar pelas travas novas (foto do toque 2, número do orçamento na Proposta), que o
    `_rodar` alimenta.

    A exceção é "Em atenção", que segue sem template no código (e hoje é BLOQUEADA pela
    A4): para ela a sobreposição ainda preenche, como antes.
    """
    valores = {"ativa": True, **extras}
    if codigo == "em_atencao":
        toques = _toques_com_template(codigo)
        for sequence, do_teste in (valores.pop("toques", None) or {}).items():
            toques[sequence] = {**toques.get(sequence, {}), **do_teste}
        valores["toques"] = toques
    return _overrides(**{codigo: valores})


def _midias_dos_templates_com_foto() -> dict[str, str]:
    """`{template: url https}` de todo template do catálogo com cabeçalho de imagem —
    o que `carregar_midias_joao` devolve com a tabela `followup_joao_template_midia`
    preenchida (R2, 05/12/2026). Sem a URL o toque com foto não nasce."""
    from app.follow_up.templates_joao import CABECALHO_IMAGEM, CATALOGO
    return {nome: f"https://exemplo.invalid/{nome}.jpg"
            for nome, t in CATALOGO.items() if t.cabecalho == CABECALHO_IMAGEM}


def _com_terceiro_toque(fake):
    """Liga a chave `terceiro_toque` na tabela de ajustes do dublê (P4, 05/12/2026)."""
    fake.rows.setdefault("followup_joao_ajustes", []).append(
        {"chave": "terceiro_toque", "valor": 1})
    return fake


def _so_toques(jobs: list[dict]) -> list[dict]:
    """Os jobs de TOQUE — sem o job de mover, que fecha a matrícula e não é toque."""
    return [j for j in jobs if j["metadata"].get("acao") != "mover_etapa"]


def _so_moves(jobs: list[dict]) -> list[dict]:
    return [j for j in jobs if j["metadata"].get("acao") == "mover_etapa"]


def _do_funil(fake, funil: str) -> list[dict]:
    return [j for j in _jobs_criados(fake) if j["metadata"]["funil"] == funil]


def _rodar(fake, overrides, *, teto=None, now=NOW, canal=JOAO_CHANNEL,
           blacklisted=False, dias_do_pedido=50, midias=None):
    """Executa uma passagem do agendador com todo o I/O dublado.

    O que a varredura passou a ler em 05/12/2026, e que o dublê de tabela (que não
    filtra) não sabe responder por lead:

      · as FOTOS dos templates com cabeçalho de imagem (`carregar_midias_joao`);
      · o ORÇAMENTO de cada lead da Proposta (`_orcamentos_dos_leads`): todo lead tem
        um, criado ANTES da última mensagem (senão "que eu te enviei" seria falso);
      · as VENDAS: a Reposição do Atacado entra pela regra de venda (A4) — todo lead
        tem UM pedido, sem kit, há `dias_do_pedido` dias. A prospecção lê as vendas
        sem kit e ninguém comprou (`com_kit=False` -> `{}`).
      · o GRUPO DO ALERTA da Reposição (`_grupo_do_alerta`, régua de 08/12/2026, H56/H64):
        ninguém é private label nem tem card no funil de Reposição Private Label (`{}`).

    As duas rotinas penduradas no fim da passagem (`_tick_em_atencao`, `_tick_cobrancas`)
    têm suíte própria (`test_s3b_teto_e_perdido`, `test_s3b_medicao`) e ficam de fora:
    elas leem o banco por conta própria e sujariam a contagem de consultas daqui.
    """
    def _vendas(_sb, lead_ids, *, com_kit):
        if not com_kit:
            return {}
        return {lead: [{"id": f"venda-{lead}", "lead_id": lead, "status": None,
                        "kit": False,
                        "sold_at": (now - timedelta(days=dias_do_pedido)).isoformat()}]
                for lead in lead_ids}

    def _orcamentos(_sb, lead_ids):
        return {lead: {"numero": "4321",
                       "criado_em": (now - timedelta(days=10)).isoformat()}
                for lead in lead_ids}

    with (
        patch("app.follow_up.service.carregar_midias_joao",
              return_value=(_midias_dos_templates_com_foto()
                            if midias is None else midias)),
        patch("app.follow_up.service._orcamentos_dos_leads", side_effect=_orcamentos),
        patch("app.follow_up.service._vendas_dos_leads", side_effect=_vendas),
        patch("app.follow_up.service._grupo_do_alerta", return_value={}),
        patch("app.follow_up.service._tick_em_atencao"),
        patch("app.follow_up.service._tick_cobrancas"),
        patch("app.follow_up.service.get_supabase", return_value=fake),
        patch("app.follow_up.service.carregar_overrides_joao", return_value=overrides),
        patch("app.follow_up.service.get_channel_by_provider_config", return_value=canal),
        patch("app.follow_up.service.get_or_create_conversation",
              side_effect=lambda lead_id, ch: {"id": f"conv-{lead_id}"}),
        patch("app.leads.service.is_lead_blacklisted", return_value=blacklisted),
        patch("app.follow_up.service.emit_event"),
    ):
        return S.agendar_cadencias_joao(now=now, teto=teto)


def _jobs_criados(fake):
    criados = []
    for tabela, rows in fake.inserts:
        assert tabela == "follow_up_jobs"
        criados.extend(rows if isinstance(rows, list) else [rows])
    return criados


# ═══════════════════════════════════════════════════════════════════════════════
# 1. Cadência desligada
# ═══════════════════════════════════════════════════════════════════════════════
def test_cadencia_desligada_nao_cria_job_nenhum():
    """`ativa=False` é o default das QUATRO cadências no código (spec §7).

    E "não cria job" aqui é mais forte do que "não insere": a varredura nem chega a
    perguntar ao banco. Medido em 16/09: 888 cards ficam elegíveis no instante em que
    uma cadência liga — uma varredura que roda e depois descarta seria 888 linhas lidas
    a cada 30 segundos, para nada.
    """
    fake = _FakeSupabase(rpc_rows=[_linha_rpc()])
    assert _rodar(fake, {}) == 0
    assert fake.rpcs == []
    assert fake.inserts == []


def test_todas_as_cadencias_nascem_desligadas_no_codigo():
    """A trava a montante: sem override no banco, `resolver(...).ativa` é False em toda
    cadência de todo funil — inclusive `recuperacao`, que não tem cadência nenhuma
    (`cadencias == ()`, o laço abaixo não roda para ele)."""
    for f in C.FUNIS:
        for cadencia in f.cadencias:
            assert C.resolver(f.codigo, cadencia.codigo).ativa is False


# ═══════════════════════════════════════════════════════════════════════════════
# 1b. Funil é o eixo — isolamento entre funis-irmãos, e Recuperação vazia
# ═══════════════════════════════════════════════════════════════════════════════
def test_cadencia_ativa_so_num_funil_nao_vaza_para_o_outro():
    """Atacado e Private Label deixaram de estar acoplados (spec 2026-09-21 §2,
    decisão 1): ligar o `novo` só no funil Atacado não liga o irmão Private Label —
    cada `(funil, cadência)` tem seu próprio liga/desliga."""
    fake = _FakeSupabase(rpc_rows=[_linha_rpc()])
    so_atacado = {"atacado": _ligada("novo")["atacado"]}  # só um dos dois funis
    _rodar(fake, so_atacado)

    pipelines = {a["p_pipeline_id"] for _, a in fake.rpcs}
    assert pipelines == {C.PIPELINE_ATACADO}  # NUNCA C.PIPELINE_PRIVATE_LABEL


def test_recuperacao_nunca_gera_job_mesmo_que_o_banco_tente_ligar():
    """`João - Recuperação` não tem cadência (spec 2026-09-21 §1, `Funil.cadencias ==
    ()`). Provado pelo COMPORTAMENTO, não por um `if` especial no agendador: mesmo que
    a tabela de overrides traga uma linha teimosa para `funil="recuperacao"` com
    códigos de cadência que nem existem nela, o laço `for cadencia in funil.cadencias`
    do agendador não roda nenhuma vez para este funil — zero RPC, zero job.
    """
    fake = _FakeSupabase(rpc_rows=[_linha_rpc()])
    overrides = {"recuperacao": {
        "novo": {"ativa": True}, "reposicao": {"ativa": True},
        "em_conversa": {"ativa": True}, "em_atencao": {"ativa": True},
    }}
    assert _rodar(fake, overrides) == 0
    assert fake.rpcs == []
    assert fake.inserts == []


def test_teto_e_por_par_funil_cadencia_nao_um_teto_global():
    """O teto é aplicado a CADA passagem de `(funil, cadência)`, não a uma varredura
    global: duas cadências "novo" (uma por funil-irmão) com POOLS DIFERENTES de cards
    cada uma respeita o SEU teto — uma não rouba cota da outra."""
    def rpc_rows(_nome, args):
        prefixo = "atacado" if args["p_pipeline_id"] == C.PIPELINE_ATACADO else "pl"
        return [_linha_rpc(i, lead=f"{prefixo}-lead-{i}") for i in range(1, 6)]

    fake = _FakeSupabase(rpc_rows=rpc_rows)
    _rodar(fake, _ligada("novo"), teto=2)

    leads = {j["lead_id"] for j in _jobs_criados(fake)}
    # 2 do funil Atacado + 2 do funil Private Label — cada passagem respeitou o SEU teto
    assert leads == {"atacado-lead-1", "atacado-lead-2", "pl-lead-1", "pl-lead-2"}


# ═══════════════════════════════════════════════════════════════════════════════
# 2. A varredura reusa a RPC que já tem as guardas
# ═══════════════════════════════════════════════════════════════════════════════
def test_varredura_usa_a_rpc_get_deals_stage_stagnant():
    """Nenhuma consulta nova: a RPC já traz blacklist, número errado e conversa
    finalizada no próprio WHERE (20260904_esteiras_vendedor.sql)."""
    fake = _FakeSupabase(rpc_rows=[])
    _rodar(fake, _ligada("novo"))

    assert fake.rpcs, "a cadência ligada tem de varrer"
    nomes = {nome for nome, _ in fake.rpcs}
    assert nomes == {"get_deals_stage_stagnant"}


def test_parametros_da_rpc_saem_da_cadencia_resolvida():
    fake = _FakeSupabase(rpc_rows=[])
    _rodar(fake, _ligada("novo"), teto=7)

    args_por_pipeline = {a["p_pipeline_id"]: a for _, a in fake.rpcs}
    assert set(args_por_pipeline) == {C.PIPELINE_ATACADO, C.PIPELINE_PRIVATE_LABEL}
    args = args_por_pipeline[C.PIPELINE_ATACADO]
    assert args["p_stage_key"] == "novo"
    assert args["p_stage_id"] is None
    assert args["p_stage_days"] == 2          # gatilho da ata (01:07:10)
    assert args["p_silence_days"] == 2        # o SEGUNDO relógio (spec 2026-09-23 §5)
    assert args["p_last_speaker"] == "qualquer"
    # NAO o teto (`teto=7`): o teto corta em Python, depois da RPC. Mandar o teto
    # aqui era a avaria de 29/09 — a RPC ordena por silencio mais antigo e devolvia
    # sempre os mesmos 7 ja matriculados. Ver `JOAO_JANELA_CANDIDATOS`.
    assert args["p_limit"] == S.JOAO_JANELA_CANDIDATOS
    assert args["p_channel_id"] == JOAO_CHANNEL["id"]
    assert args["p_audience"] == S.JOAO_CADENCIA_AUDIENCIA


# ── O SEGUNDO relógio do gatilho: `p_silence_days` (spec 2026-09-23 §5) ───────
@pytest.mark.parametrize("codigo,silencio", [
    ("novo", 2),          # "2 dias sem conversar" — o dono, 23/09
    ("em_conversa", 2),   # idem
    ("proposta", 0),      # "24h DEPOIS da proposta": o relógio é o da ETAPA
    ("reposicao", 0),     # relógio da VENDA desde 05/12/2026 (A4); silêncio segue 0
    # ("em_atencao", 0) saiu: a cadência é BLOQUEADA pela A4 (04/12/2026) e não varre
    # mais — ver `test_em_atencao_ligada_no_banco_nao_varre_mais`, logo abaixo.
])
def test_p_silence_days_vem_da_cadencia_e_nao_e_mais_fixo_em_zero(codigo, silencio):
    """Era `"p_silence_days": 0` hardcoded, com a justificativa de que "o relógio da
    ata é o da ETAPA". Vale para quatro das cinco cadências — e não vale para as duas
    que o dono descreveu em 23/09 como "2 dias SEM CONVERSAR".

    Os dois parâmetros combinam por AND dentro da RPC, e 0 desliga o respectivo filtro.
    Trocar um pelo outro em `novo` não quebraria nada visível: a esteira só pegaria
    menos (ou mais) gente, em silêncio. Por isso o número é conferido aqui, na fronteira
    com o banco, e não só na declaração.
    """
    fake = _FakeSupabase(rpc_rows=[])
    _rodar(fake, _ligada(codigo))

    assert fake.rpcs, "a cadência ligada tem de varrer"
    assert {a["p_silence_days"] for _, a in fake.rpcs} == {silencio}
    # Nunca muda: um lead calado há 2 dias merece follow-up tanto se a última palavra
    # foi dele quanto se foi nossa.
    assert {a["p_last_speaker"] for _, a in fake.rpcs} == {"qualquer"}


def test_em_atencao_ligada_no_banco_nao_varre_mais():
    """Decisão A4 (04/12/2026): "uma mensagem a cada 3 dias até ele dizer que não" foi
    revogada. As duas "Em atenção" têm `bloqueio`, e o agendador as ignora mesmo com
    `ativa = true` e template gravados no banco — nem pergunta à RPC. (Substitui o
    parâmetro `em_atencao` do teste acima; a mesma regra, para a Reposição do Private
    Label, está em `test_s3b_reposicao_2026_12_05.py`.)"""
    fake = _FakeSupabase(
        rpc_rows=[_linha_rpc()],
        rows={"follow_up_jobs": list(_REPOSICAO_CONCLUIDA_ONTEM)},
    )
    assert _rodar(fake, _ligada("em_atencao")) == 0
    assert fake.rpcs == []
    assert fake.inserts == []


def test_gatilho_dias_do_banco_sobrepoe_o_do_codigo():
    """Ata 33:28 — "45 dias, mas opção do João editar o número de dias".

    A sobreposição é provada na PROSPECÇÃO (`novo`), onde o número editado vai direto
    para o `p_stage_days`: sem sobreposição vale o 2 do código, com ela o 5 do banco.

    Régua de 08/12/2026 (H56/H64): na Reposição do ATACADO o `gatilho_dias` do banco
    deixou de valer — o dia do 1º toque é o ciclo de CADA cliente + 10 (1 pedido: ciclo
    42 do atacado, dia 52). A RPC segue sem prazo de etapa (`p_stage_days = 0`) e o
    número gravado é ignorado nos dois sentidos: 60 no banco não segura o pedido de 55
    dias, e 30 no banco não adianta o de 51.
    """
    de_codigo = _FakeSupabase(rpc_rows=[])
    _rodar(de_codigo, _overrides(novo={"ativa": True}))
    assert {a["p_stage_days"] for _, a in de_codigo.rpcs} == {2}

    fake = _FakeSupabase(rpc_rows=[])
    _rodar(fake, _overrides(novo={"ativa": True, "gatilho_dias": 5}))
    assert {a["p_stage_days"] for _, a in fake.rpcs} == {5}

    # Reposição do Atacado: o banco diz 60, o ciclo diz 52 — o pedido de 55 dias ENTRA.
    mais_tarde = _overrides(reposicao={"ativa": True, "gatilho_dias": 60})
    entra = _FakeSupabase(rpc_rows=[_linha_rpc()])
    assert _rodar(entra, mais_tarde, dias_do_pedido=55) > 0
    assert {a["p_stage_days"] for _, a in entra.rpcs} == {0}

    # O banco diz 30, o ciclo diz 52 — o pedido de 51 dias NÃO entra.
    mais_cedo = _overrides(reposicao={"ativa": True, "gatilho_dias": 30})
    nao_entra = _FakeSupabase(rpc_rows=[_linha_rpc()])
    assert _rodar(nao_entra, mais_cedo, dias_do_pedido=51) == 0
    assert {a["p_stage_days"] for _, a in nao_entra.rpcs} == {0}
    assert nao_entra.inserts == []


def test_sem_canal_do_joao_nao_cria_job():
    """O toque TEM de sair do número do vendedor. Sem canal, nada é criado —
    em vez de criar job com o canal da ValerIA e assinar "João" no número errado."""
    fake = _FakeSupabase(rpc_rows=[_linha_rpc()])
    assert _rodar(fake, _overrides(novo={"ativa": True}), canal=None) == 0
    assert fake.inserts == []


# ═══════════════════════════════════════════════════════════════════════════════
# 3. Os jobs criados — a forma que a Task J2 espera
# ═══════════════════════════════════════════════════════════════════════════════
def test_cria_um_job_por_toque_de_uma_vez():
    """Decisão documentada: a cadência inteira é agendada na matrícula.

    O alternativo (criar só o próximo toque, e o seguinte quando este sair) exigiria
    que o handler reagendasse — acoplando o caminho de ENVIO ao de AGENDAMENTO, que é
    exatamente o que separa este motor do builder que foi abandonado.
    """
    fake = _FakeSupabase(rpc_rows=[_linha_rpc()])
    _rodar(fake, _ligada("em_conversa"))

    # Régua de 05/12/2026 (A3 + P4): 2 toques LIGADOS (eram 4 até 04/12, 7 até 22/09).
    # O 3º, a despedida, só existe com a chave `terceiro_toque` ligada.
    toques = _so_toques(_do_funil(fake, "atacado"))
    assert len(toques) == 2
    assert [j["metadata"]["toque"] for j in toques] == [1, 2]

    com_chave = _com_terceiro_toque(_FakeSupabase(rpc_rows=[_linha_rpc()]))
    _rodar(com_chave, _ligada("em_conversa"))
    toques = _so_toques(_do_funil(com_chave, "atacado"))
    assert [j["metadata"]["toque"] for j in toques] == [1, 2, 3]


def test_metadata_do_job_cumpre_o_contrato_do_handler():
    """A forma documentada no topo de `scheduler._process_joao_touch`."""
    # Régua de 08/12/2026 (H56/H64): 1 pedido = 1º toque no dia 52 (ciclo 42 + 10).
    fake = _FakeSupabase(rpc_rows=[_linha_rpc()])
    _rodar(fake, _overrides(reposicao={"ativa": True}), dias_do_pedido=52)

    job = _jobs_criados(fake)[0]
    md = job["metadata"]
    assert job["job_type"] == "joao_reposicao"
    assert job["status"] == "pending"
    assert job["conversation_id"] == "conv-lead-1"
    assert job["channel_id"] == JOAO_CHANNEL["id"]
    assert job["lead_id"] == "lead-1"
    assert job["sequence"] == md["toque"] == 1
    assert md["cadencia"] == "reposicao"
    # "reposicao_atacado" é o primeiro funil-irmão em `cj.FUNIS` a ter a cadência
    # "reposicao" — é dele que sai o job[0] desta passagem.
    assert md["funil"] == "reposicao_atacado"
    # O 1º toque usa o template `joao_reposicao_45` (nome aprovado na Meta, de 05/12/2026);
    # o DIA dele é o do ciclo do cliente desde 08/12/2026 (H56/H64).
    assert md["template_name"] == "joao_reposicao_45"
    # A marca da régua nova e os parâmetros do template já vão prontos no job.
    assert md["regua"] == C.VERSAO_REGUA == 2
    assert md["template_variables"]["1"] == "{{primeiro_nome}}"
    assert md["deal_id"] == "deal-1"
    assert md["phone_number_id"] == S.JOAO_PHONE_NUMBER_ID
    assert md["matricula_id"] and md["matricula_em"]


def test_ultimo_toque_e_marcado_e_so_ele():
    """`ultimo_toque` é o que prova, mais tarde, que a cadência se ESGOTOU no card —
    e é sobre isso que a exclusão mútua decide. Contar toques enviados não serve: a
    tela pode mudar os dias, e o código pode mudar a forma da cadência.

    A marca é dos TOQUES. Desde 26/09 a matrícula de Reposição termina num job de
    `mover_etapa`, que também é marcado `sent` quando roda — e ele NÃO carrega
    `ultimo_toque`, o que este teste passou a fixar. É a diferença entre "a régua de
    mensagens se esgotou" e "o card foi arrumado no funil": `_reposicao_concluida`
    decide a partição `reposicao` x `em_atencao` sobre a primeira, e um move marcado
    como último toque a anteciparia em um dia.
    """
    # Régua de 08/12/2026 (H56/H64): 1 pedido há 60 dias (ciclo 42) — os 3 toques, nos
    # dias 60, 90 e 120, cabem antes do corte de 3 ciclos (126).
    fake = _FakeSupabase(rpc_rows=[_linha_rpc()])
    _rodar(fake, _overrides(reposicao={"ativa": True}), dias_do_pedido=60)

    do_funil = _do_funil(fake, "reposicao_atacado")
    toques = _so_toques(do_funil)
    # 3 toques desde 05/12/2026 (A4); eram 4. Dias pelo ciclo do cliente desde 08/12.
    assert [j["metadata"]["ultimo_toque"] for j in toques] == [False, False, True]

    moves = _so_moves(do_funil)
    assert len(moves) == 1
    assert "ultimo_toque" not in moves[0]["metadata"]


def test_fire_at_sai_dos_offsets_e_respeita_a_janela_comercial():
    fake = _FakeSupabase(rpc_rows=[_linha_rpc()])
    _rodar(fake, _ligada("em_conversa"))

    toques = _so_toques(_do_funil(fake, "atacado"))
    fire = [datetime.fromisoformat(j["fire_at"]) for j in toques]
    offsets = C._EM_CONVERSA_OFFSETS

    # Régua de 05/12/2026: dias 0 e 3 (eram 0, 2, 4 e 9); o do dia 7 fica atrás da chave.
    assert len(fire) == 2
    assert fire[0] == NOW                       # offset 0, já dentro da janela
    assert fire[1] == NOW + timedelta(days=3)   # quinta-feira, 10h BRT
    for alvo, dias in zip(fire, offsets):
        assert alvo >= NOW + timedelta(days=dias)   # o clamp só empurra p/ frente
        assert S.is_within_business_window(alvo)


def test_dias_do_banco_sobrepoem_os_offsets_do_codigo():
    """A sobreposição dos dias de um toque é provada na PROSPECÇÃO (`em_conversa`): o
    toque 2 é no dia 3 no código; o banco o põe no dia 7 (segunda-feira, o clamp da
    janela não mexe no alvo).

    Régua de 08/12/2026 (H56/H64): na Reposição do ATACADO os `dias` do banco deixaram de
    valer — os toques são os do ciclo do cliente (+30 e +60 depois do 1º). Com 35 gravado
    no toque 2, ele sai no dia 30 depois do 1º, não no 35.
    """
    fake = _FakeSupabase(rpc_rows=[_linha_rpc()])
    _rodar(fake, _ligada("em_conversa", toques={2: {"dias": 7}}))

    toques = _so_toques(_do_funil(fake, "atacado"))
    assert C._EM_CONVERSA_OFFSETS[1] == 3      # o código diz 3; quem pôs 7 foi o banco
    assert datetime.fromisoformat(toques[1]["fire_at"]) == NOW + timedelta(days=7)

    # Reposição do Atacado: 1 pedido há 52 dias (1º toque hoje); o 35 do banco é ignorado.
    reposicao = _FakeSupabase(rpc_rows=[_linha_rpc()])
    _rodar(reposicao, _overrides(reposicao={
        "ativa": True, "toques": {2: {"dias": 35}},
    }), dias_do_pedido=52)

    do_funil = _so_toques(_do_funil(reposicao, "reposicao_atacado"))
    assert datetime.fromisoformat(do_funil[0]["fire_at"]) == NOW
    assert datetime.fromisoformat(do_funil[1]["fire_at"]) == NOW + timedelta(days=30)


# ═══════════════════════════════════════════════════════════════════════════════
# 3b. O JOB DE MOVER — a matrícula termina empurrando o card para "Em atenção"
# ═══════════════════════════════════════════════════════════════════════════════
#
# Spec 2026-09-23 §3, e é a ÚNICA exceção ao "o motor nunca move card" do spec de 18/09.
# O contrato com o handler (`scheduler._process_joao_touch`) é uma marca só:
#
#     metadata["acao"] == "mover_etapa"
#
# Nada de inferir pelo template nulo — job de TOQUE sem template também pode existir
# (cadência editada à mão no banco).
_TRES_DE_PROSPECCAO = [
    ("novo", C._NOVO_OFFSETS),
    ("em_conversa", C._EM_CONVERSA_OFFSETS),
    ("proposta", C._PROPOSTA_OFFSETS),
]


@pytest.mark.parametrize("terceiro_toque", [False, True])
@pytest.mark.parametrize("codigo,offsets", _TRES_DE_PROSPECCAO)
def test_o_job_de_mover_fecha_a_matricula_das_tres_cadencias(codigo, offsets,
                                                             terceiro_toque):
    """Um job a mais, no fim, com a marca — nos dois funis e nas três cadências.

    Régua de 05/12/2026 (P4): o último toque declarado só existe com a chave
    `terceiro_toque` ligada. O move fecha a matrícula dos toques LIGADOS — 2 por
    padrão, 3 com a chave —, e a `sequence` dele acompanha.
    """
    fake = _FakeSupabase(rpc_rows=[_linha_rpc()])
    if terceiro_toque:
        _com_terceiro_toque(fake)
    _rodar(fake, _ligada(codigo))
    ligados = len(offsets) if terceiro_toque else len(offsets) - 1
    assert ligados == (3 if terceiro_toque else 2)

    for funil, pipeline in (("atacado", C.PIPELINE_ATACADO),
                            ("private_label", C.PIPELINE_PRIVATE_LABEL)):
        do_funil = _do_funil(fake, funil)
        toques, moves = _so_toques(do_funil), _so_moves(do_funil)
        assert len(toques) == ligados
        assert len(moves) == 1, "um move por matrícula, nem zero nem dois"

        mover, ultimo = moves[0], toques[-1]
        md = mover["metadata"]
        assert mover["job_type"] == f"joao_{codigo}" == ultimo["job_type"]
        assert mover["status"] == "pending"
        # `sequence` é NOT NULL na tabela, e reusar a do último toque daria dois jobs
        # com a mesma sequence dentro da mesma matrícula.
        assert mover["sequence"] == ultimo["sequence"] + 1 == ligados + 1
        assert md["acao"] == "mover_etapa"
        assert md["etapa_final_key"] == "em_atencao"
        assert md["template_name"] is None
        assert md["cadencia"] == codigo and md["funil"] == funil
        assert md["pipeline_id"] == pipeline
        assert md["deal_id"] == "deal-1"
        # MESMO `matricula_id` dos toques: é por ele que a resposta do lead cancela (e
        # o adiamento de 60 dias desliza) o bloco INTEIRO, o move incluído.
        assert md["matricula_id"] == ultimo["metadata"]["matricula_id"]


@pytest.mark.parametrize("terceiro_toque", [False, True])
@pytest.mark.parametrize("codigo,offsets", _TRES_DE_PROSPECCAO)
def test_o_move_e_agendado_um_dia_depois_do_ultimo_toque(codigo, offsets, terceiro_toque):
    """`dias_ate_mover=1` — 24h depois do último toque LIGADO, e dentro da janela comercial.

    O clamp é o MESMO dos toques (spec §3): um move empurrado das 2h para as 8h é
    invisível para o lead, e a alternativa seria um ramo a mais no laço. Em `novo` com o
    3º toque ligado o alvo cai num SÁBADO (dia 5 a partir de uma segunda) — é justamente
    o caso que prova que o move não escapa da janela. Com a chave desligada (o padrão de
    05/12/2026, P4) o último toque é o 2º, e o move conta a partir DELE.
    """
    fake = _FakeSupabase(rpc_rows=[_linha_rpc()])
    if terceiro_toque:
        _com_terceiro_toque(fake)
    _rodar(fake, _ligada(codigo))

    do_funil = _do_funil(fake, "atacado")
    toques = _so_toques(do_funil)
    assert len(toques) == (len(offsets) if terceiro_toque else len(offsets) - 1)
    ultimo = datetime.fromisoformat(toques[-1]["fire_at"])
    quando = datetime.fromisoformat(_so_moves(do_funil)[0]["fire_at"])

    assert quando >= ultimo + timedelta(days=1)   # o clamp só empurra para a frente
    assert quando > ultimo                        # nunca antes do último toque
    assert S.is_within_business_window(quando)


def test_o_move_da_proposta_cai_no_dia_4_e_no_dia_8_com_o_terceiro_toque():
    """O número da régua de 05/12/2026, sem o clamp no meio: toques em 0/3, move no dia
    4. Com a chave `terceiro_toque` ligada, 0/3/7 e move no dia 8. (Até 04/12 eram
    0/1/4/8 e move no dia 9, e o teste se chamava `..._cai_no_dia_9_da_matricula`.)"""
    fake = _FakeSupabase(rpc_rows=[_linha_rpc()])
    _rodar(fake, _ligada("proposta"))

    mover = _so_moves(_do_funil(fake, "atacado"))[0]
    assert datetime.fromisoformat(mover["fire_at"]) == NOW + timedelta(days=4)

    com_chave = _com_terceiro_toque(_FakeSupabase(rpc_rows=[_linha_rpc()]))
    _rodar(com_chave, _ligada("proposta"))
    mover = _so_moves(_do_funil(com_chave, "atacado"))[0]
    assert datetime.fromisoformat(mover["fire_at"]) == NOW + timedelta(days=8)


def _em_atencao_com_template():
    """"Em atenção" resolvida com o template preenchido — o que a tela gravaria.

    Desde a A4 (04/12/2026) a cadência é BLOQUEADA e o agendador não a varre, então os
    dois testes da cadência que se repete passaram a montar a matrícula direto: a regra
    que eles protegem mora em `_montar_jobs_da_matricula`, e continua lá.
    """
    return S.resolver_para_agendar("reposicao_atacado", "em_atencao", {
        "ativa": True, "toques": {1: {"template_name": "joao_em_atencao_atacado_t1"}},
    })


def test_a_cadencia_que_se_repete_nunca_ganha_job_de_mover():
    """"Em atenção" é `repete_ultimo`: "uma mensagem a cada três dias ATÉ ele falar que
    não quer" (ata 38:08) — uma cadência SEM FIM declarado, logo sem job de mover."""
    jobs = S._montar_jobs_da_matricula(
        _em_atencao_com_template(), _linha_rpc(), canal=JOAO_CHANNEL,
        conversation_id="conv-1", now=NOW, jobs_do_card=list(_REPOSICAO_CONCLUIDA_ONTEM))

    assert jobs, "a matrícula da cadência que se repete tem de nascer"
    assert _so_moves(jobs) == []


def test_repete_ultimo_barra_o_move_mesmo_com_etapa_final_declarada():
    """A guarda `repete_ultimo` é a SEGUNDA, e hoje nenhuma cadência real a exercita:
    "Em atenção" já é barrada pela primeira (`etapa_final_key is None`). Ela existe
    para o dia em que alguém declarar um destino numa cadência que se repete — a
    tentação é grande, porque "Em atenção" é ao mesmo tempo o código de uma CADÊNCIA e
    a key de uma ETAPA.

    Sem ela, o move nasceria a CADA passagem (a cadência que se repete cria um job por
    vez, para sempre): o card seria empurrado para a etapa final no primeiro
    vencimento, e a esteira continuaria criando moves de um card que já saiu.

    Montada à mão de propósito — um cenário que o código não produz hoje é exatamente
    o que uma guarda defensiva protege, e testá-lo pelo agendador seria impossível.
    """
    ate = S.resolver_para_agendar("reposicao_atacado", "em_atencao", {"ativa": True})
    assert ate.repete_ultimo and ate.etapa_final_key is None
    hibrida = replace(ate, etapa_final_key="em_atencao", etapa_final_rotulo="Em atenção")

    rows = S._montar_jobs_da_matricula(
        hibrida, _linha_rpc(), canal=JOAO_CHANNEL, conversation_id="conv-1",
        now=NOW, jobs_do_card=[])

    assert len(rows) == 1, "a cadência que se repete cria UM job por passagem"
    assert _so_moves(rows) == []


def test_a_reposicao_passou_a_fechar_a_matricula_movendo_o_card():
    """Este teste AFIRMAVA o contrário, e estava certo para o desenho de então.

    Até 25/09 ele se chamava `test_as_cadencias_de_reposicao_continuam_sem_mover_card`
    e fixava `etapa_final_key is None` nas duas: "o card de Reposição não tem para onde
    ir — o funil dele é de cliente ativo" (spec 2026-09-23 §7). O spec de 26/09 deu um
    destino a ele: passados os toques sem o lead responder, o card vai para "Em
    atenção" (§1).

    A contagem mudou de novo em 05/12/2026 (decisão A4): a régua do Atacado tem 3
    toques e a do Private Label é BLOQUEADA — não manda mensagem automática. Eram
    (4 toques + 1 move) × 2 funis = 10 jobs; são 3 toques + 1 move, só no Atacado.
    Régua de 08/12/2026 (H56/H64): os dias são os do ciclo do cliente; com 1 pedido há
    60 dias (ciclo 42) os 3 toques (60, 90, 120) cabem antes do corte de 3 ciclos (126).

    O que o teste protegia continua protegido, e é o "e nada além": a contagem segue
    EXATA, e o move segue sendo UM por matrícula, apontando para a etapa declarada na
    cadência. Um segundo move por passagem seria o defeito que `repete_ultimo` barra em
    "Em atenção".
    """
    fake = _FakeSupabase(rpc_rows=[_linha_rpc()])
    _rodar(fake, _overrides(reposicao={"ativa": True}), dias_do_pedido=60)

    jobs = _jobs_criados(fake)
    assert len(jobs) == 4         # 3 toques + 1 move, só no Atacado, e nada além
    assert len(_so_toques(jobs)) == 3
    moves = _so_moves(jobs)
    assert len(moves) == 1
    # O Private Label está ligado no banco deste teste e mesmo assim não cria nada.
    assert {j["metadata"]["funil"] for j in jobs} == {"reposicao_atacado"}
    assert {a["p_pipeline_id"] for _, a in fake.rpcs} == {C.PIPELINE_REPOSICAO_ATACADO}
    for move in moves:
        assert move["metadata"]["etapa_final_key"] == C.ETAPA_FINAL_KEY
        assert move["metadata"]["template_name"] is None


def test_o_move_nao_conta_para_a_trava_de_ativacao():
    """`toques_sem_template` olha `touches`, e o move não é um `Touch` — é uma
    propriedade da cadência. Se contasse, nenhuma das três poderia ser ligada nem com
    todos os textos preenchidos (spec 2026-09-23 §3)."""
    for funil in ("atacado", "private_label"):
        for codigo in ("novo", "em_conversa", "proposta"):
            cadencia = C.cadencia_do_funil(funil, codigo)
            assert cadencia.etapa_final_key == "em_atencao"
            ov = {"toques": _toques_com_template(codigo)}
            assert C.toques_sem_template(funil, codigo, ov) == ()


# ═══════════════════════════════════════════════════════════════════════════════
# 4. Idempotência e reentrada
# ═══════════════════════════════════════════════════════════════════════════════
def _job_existente(cadencia, toque, status, *, deal="deal-1", lead="lead-1",
                   ultimo=False, sent_at=None, created_at=None, matricula="m-1",
                   cancel_reason=None):
    return {
        "id": f"job-{cadencia}-{toque}-{status}",
        "lead_id": lead,
        "job_type": f"joao_{cadencia}",
        "status": status,
        "sequence": toque,
        "sent_at": sent_at,
        "cancel_reason": cancel_reason,
        "fire_at": (created_at or NOW).isoformat(),
        "created_at": (created_at or NOW).isoformat(),
        "metadata": {
            "cadencia": cadencia, "toque": toque, "deal_id": deal,
            "ultimo_toque": ultimo, "matricula_id": matricula,
            "matricula_em": (created_at or NOW).isoformat(),
        },
    }


def test_idempotente_card_com_job_aberto_nao_ganha_outro():
    fake = _FakeSupabase(
        rpc_rows=[_linha_rpc()],
        rows={"follow_up_jobs": [_job_existente("reposicao", 2, "pending")]},
    )
    # 60 dias (régua de 08/12/2026, H56/H64): aos 50 o `pedido_recente` já barraria, e o
    # teste passaria sem provar a idempotência.
    assert _rodar(fake, _overrides(reposicao={"ativa": True}), dias_do_pedido=60) == 0
    assert fake.inserts == []


def test_job_aberto_de_OUTRA_cadencia_tambem_barra():
    """Um card, uma cadência por vez. Duas cadências abertas no mesmo card mandariam
    dois templates diferentes, do mesmo vendedor, no mesmo dia."""
    fake = _FakeSupabase(
        rpc_rows=[_linha_rpc()],
        rows={"follow_up_jobs": [_job_existente("em_conversa", 3, "pending")]},
    )
    assert _rodar(fake, _overrides(novo={"ativa": True})) == 0


def test_job_cancelado_nao_barra_a_reentrada():
    """`cancelled` não é cadência em andamento — é cadência que MORREU."""
    antigo = _job_existente(
        "novo", 1, "cancelled", created_at=NOW - timedelta(days=200))
    fake = _FakeSupabase(rpc_rows=[_linha_rpc()], rows={"follow_up_jobs": [antigo]})
    assert _rodar(fake, _ligada("novo")) > 0


def test_cooldown_impede_a_cadencia_de_recomecar_sozinha():
    """O defeito que a RPC documenta em 20260904: o card não sai da etapa quando a
    cadência acaba, então na varredura seguinte ele é elegível de novo — um template a
    cada poucos dias, para sempre."""
    concluido = _job_existente(
        "novo", 1, "sent", ultimo=True,
        sent_at=(NOW - timedelta(days=3)).isoformat(),
        created_at=NOW - timedelta(days=3))
    fake = _FakeSupabase(rpc_rows=[_linha_rpc()], rows={"follow_up_jobs": [concluido]})
    assert _rodar(fake, _ligada("novo")) == 0


def test_passado_o_cooldown_o_card_pode_reentrar():
    """Card que sai da etapa e volta meses depois é oportunidade legítima — mesma
    doutrina do `p_cooldown_days` da RPC (exclusão temporária, não permanente)."""
    antigo = _job_existente(
        "novo", 1, "sent", ultimo=True,
        sent_at=(NOW - timedelta(days=200)).isoformat(),
        created_at=NOW - timedelta(days=200))
    fake = _FakeSupabase(rpc_rows=[_linha_rpc()], rows={"follow_up_jobs": [antigo]})
    assert _rodar(fake, _ligada("novo")) > 0


# ── O trinco de 90 dias conta MATRÍCULA, não job (spec 2026-09-23 §4) ─────────
#
# A regra antiga já ignorava job `cancelled` — a intenção sempre foi "cadência que
# morreu não segura reentrada". Mas ela olhava UM JOB POR VEZ, e quando o lead responde
# no meio só os PENDENTES são cancelados (`cancel_followups_by_phone`, motivo
# `client_replied`): os toques que JÁ SAÍRAM ficam `sent`, e eram ELES que disparavam o
# cooldown. Resultado em produção: o lead que responde no T2 e volta a sumir fica 90
# dias sem esteira nenhuma — o oposto exato de "se responder, reinicia".
def _matricula_interrompida(dias_atras=3, matricula="m-respondeu"):
    """O lead respondeu no T2: dois toques SAÍRAM, os dois restantes foram cancelados.

    É o estado mais comum da esteira em produção, e o que a regra antiga lia como
    "cadência completa".
    """
    nasceu = NOW - timedelta(days=dias_atras)
    return [
        _job_existente("novo", 1, "sent", sent_at=nasceu.isoformat(),
                       created_at=nasceu, matricula=matricula),
        _job_existente("novo", 2, "sent",
                       sent_at=(nasceu + timedelta(days=2)).isoformat(),
                       created_at=nasceu, matricula=matricula),
        _job_existente("novo", 3, "cancelled", created_at=nasceu, matricula=matricula),
        _job_existente("novo", 4, "cancelled", created_at=nasceu, ultimo=True,
                       matricula=matricula),
    ]


def _matricula_completa(dias_atras=3, matricula="m-completa"):
    """A esteira terminou o trabalho dela: todos os toques saíram, nada foi cancelado."""
    nasceu = NOW - timedelta(days=dias_atras)
    return [
        _job_existente("novo", n, "sent",
                       sent_at=(nasceu + timedelta(days=n)).isoformat(),
                       created_at=nasceu, ultimo=(n == 3), matricula=matricula)
        for n in (1, 2, 3)
    ]


def _cadencia_novo():
    return S.resolver_para_agendar("atacado", "novo", {"ativa": True})


def test_lead_que_respondeu_no_meio_reentra_na_esteira():
    """O TESTE DESTE LOTE. Matrícula INTERROMPIDA (tem job `cancelled`) não segura
    reentrada, por mais recente que seja — "se responder, reinicia"."""
    assert S.motivo_para_pular_joao(
        _cadencia_novo(), _matricula_interrompida(), NOW) is None


def test_matricula_completa_segura_a_reentrada_por_90_dias():
    """O contrapeso, e é o defeito original que o cooldown existe para tampar (a RPC o
    documenta em 20260904): o card NÃO sai da etapa quando a cadência acaba, então na
    varredura seguinte ele é elegível de novo — um template a cada poucos dias, para
    sempre."""
    assert S.motivo_para_pular_joao(
        _cadencia_novo(), _matricula_completa(), NOW) == "cooldown"


def test_uma_matricula_interrompida_nao_apaga_outra_que_rodou_inteira():
    """As duas coisas ao mesmo tempo: o card já teve uma esteira COMPLETA há 3 dias e
    outra interrompida. A completa continua segurando — a interrupção de uma matrícula
    não é um perdão geral."""
    jobs = _matricula_completa() + _matricula_interrompida()
    assert S.motivo_para_pular_joao(_cadencia_novo(), jobs, NOW) == "cooldown"


def test_matricula_completa_ha_mais_de_90_dias_libera():
    """`JOAO_COOLDOWN_DIAS` continua 90: muda O QUE conta, não por quanto tempo."""
    assert S.JOAO_COOLDOWN_DIAS == 90
    assert S.motivo_para_pular_joao(
        _cadencia_novo(), _matricula_completa(dias_atras=91), NOW) is None


def test_job_sem_matricula_id_conta_como_matricula_propria():
    """Nenhum job criado por este agendador é assim — mas um criado à mão seria, e o
    campo é lido de `metadata`. O lado conservador é ele contar SOZINHO, em vez de ser
    absorvido por um bloco cancelado que não é dele."""
    orfao = _job_existente("novo", 1, "sent", created_at=NOW - timedelta(days=3))
    del orfao["metadata"]["matricula_id"]
    de_outra = _job_existente("novo", 1, "cancelled", created_at=NOW - timedelta(days=3),
                              matricula="m-outra")

    assert S.motivo_para_pular_joao(
        _cadencia_novo(), [orfao, de_outra], NOW) == "cooldown"


def test_cooldown_de_outra_cadencia_nao_conta():
    """O cooldown é por `job_type`: uma matrícula completa de "Em conversa" não segura
    a entrada em "Novo" (o que segura entre cadências diferentes é a regra 1, "um card,
    uma cadência por vez", e ela só olha `pending`)."""
    de_em_conversa = [
        _job_existente("em_conversa", n, "sent", created_at=NOW - timedelta(days=3),
                       sent_at=(NOW - timedelta(days=3)).isoformat(),
                       matricula="m-conversa")
        for n in (1, 2, 3, 4)
    ]
    assert S.motivo_para_pular_joao(_cadencia_novo(), de_em_conversa, NOW) is None


def test_reentrada_depois_da_resposta_cria_jobs_de_verdade():
    """O mesmo cenário, agora ponta a ponta pelo agendador: o card volta a ser
    matriculado, com a cadência inteira e o job de mover."""
    fake = _FakeSupabase(rpc_rows=[_linha_rpc()],
                         rows={"follow_up_jobs": _matricula_interrompida()})
    assert _rodar(fake, _ligada("novo")) > 0

    do_atacado = _do_funil(fake, "atacado")
    # 2 toques ligados + o move (régua de 05/12/2026, P4; eram 3 toques).
    assert len(_so_toques(do_atacado)) == 2
    assert len(_so_moves(do_atacado)) == 1


def test_matricula_completa_recente_nao_reentra_pelo_agendador():
    fake = _FakeSupabase(rpc_rows=[_linha_rpc()],
                         rows={"follow_up_jobs": _matricula_completa()})
    assert _rodar(fake, _ligada("novo")) == 0
    assert fake.inserts == []


def test_jobs_de_outro_card_do_mesmo_lead_nao_barram():
    """Na régua por ETAPA a cadência é do CARD, não do lead: o mesmo lead tem card em
    Atacado e card em Private Label, e eles caminham em paralelo.

    Era escrito com a Reposição até 06/12/2026. Ela passou a ser régua por VENDA, que é
    uma por PESSOA (há gente com dois e três cards no funil de Reposição): ali o job de
    outro card BARRA — ver o teste logo abaixo e `test_s3b_reposicao_2026_12_05.py`."""
    de_outro_card = _job_existente("novo", 1, "pending", deal="deal-OUTRO")
    fake = _FakeSupabase(
        rpc_rows=[_linha_rpc()], rows={"follow_up_jobs": [de_outro_card]})
    assert _rodar(fake, _ligada("novo")) > 0


def test_na_reposicao_o_job_de_outro_card_da_mesma_pessoa_barra():
    """Régua por venda = uma por pessoa (06/12/2026)."""
    de_outro_card = _job_existente("reposicao", 1, "pending", deal="deal-OUTRO")
    fake = _FakeSupabase(
        rpc_rows=[_linha_rpc()], rows={"follow_up_jobs": [de_outro_card]})
    # 60 dias (régua de 08/12/2026, H56/H64): aos 50 o `pedido_recente` já barraria.
    assert _rodar(fake, _overrides(reposicao={"ativa": True}), dias_do_pedido=60) == 0


# ═══════════════════════════════════════════════════════════════════════════════
# 5. Teto por passagem
# ═══════════════════════════════════════════════════════════════════════════════
def test_teto_por_passagem_limita_os_cards():
    """Medido em 16/09: 888 cards ficam elegíveis no instante em que uma cadência liga.

    O `p_limit` vai para a RPC, mas o corte também é feito AQUI: o dublê (como um banco
    que ignorasse o LIMIT, ou uma RPC substituída) devolve cinco linhas, e ainda assim
    só duas viram matrícula.
    """
    fake = _FakeSupabase(rpc_rows=[_linha_rpc(n) for n in range(1, 6)])
    _rodar(fake, _ligada("novo"), teto=2)

    leads = {j["lead_id"] for j in _jobs_criados(fake)}
    assert len(leads) == 2


def test_teto_tem_default_seguro():
    assert S.JOAO_TETO_PADRAO == 20


def test_cadencia_ligada_sem_template_nao_cria_job():
    """Defesa em profundidade da trava da Task J4 ("ligar exige template aprovado em
    todo toque"). "Em atenção" nasce sem template — os 24 aprovados na Meta cobrem só
    Novo, Em conversa e Reposição. Um job sem template chega ao handler e morre em
    `missing_template_name`: cadência que matricula, não envia, e caminha até o fim."""
    fake = _FakeSupabase(
        rpc_rows=[_linha_rpc()],
        rows={"follow_up_jobs": list(_REPOSICAO_CONCLUIDA_ONTEM)},
    )
    assert _rodar(fake, _overrides(em_atencao={"ativa": True})) == 0
    assert fake.inserts == []


# ═══════════════════════════════════════════════════════════════════════════════
# 6. A EXCLUSÃO MÚTUA — o achado desta task
# ═══════════════════════════════════════════════════════════════════════════════
#
# `reposicao` (45 dias) e `em_atencao` (90 dias) vigiam `stage_key='novo'` do MESMO funil
# de Reposição. A regra é uma partição sobre "a Reposição já se esgotou neste card?".
def _estado(nome, jobs):
    return pytest.param(jobs, id=nome)


_NUNCA_RODOU: list = []
_REPOSICAO_EM_ANDAMENTO = [
    _job_existente("reposicao", 1, "sent", sent_at=(NOW - timedelta(days=15)).isoformat(),
                   created_at=NOW - timedelta(days=15)),
    _job_existente("reposicao", 2, "pending", created_at=NOW - timedelta(days=15)),
]
_REPOSICAO_CONCLUIDA_ONTEM = [
    _job_existente("reposicao", 4, "sent", ultimo=True,
                   sent_at=(NOW - timedelta(days=1)).isoformat(),
                   created_at=NOW - timedelta(days=46)),
]
# O estado que desmonta a regra baseada em PRAZO: a Reposição acabou há tanto tempo que
# nenhum cooldown a segura mais. Só a partição explícita impede as duas de coexistirem.
_REPOSICAO_CONCLUIDA_HA_MUITO = [
    _job_existente("reposicao", 4, "sent", ultimo=True,
                   sent_at=(NOW - timedelta(days=200)).isoformat(),
                   created_at=NOW - timedelta(days=245)),
]


@pytest.mark.parametrize("jobs", [
    _estado("nunca_rodou", _NUNCA_RODOU),
    _estado("reposicao_em_andamento", _REPOSICAO_EM_ANDAMENTO),
    _estado("reposicao_concluida_ontem", _REPOSICAO_CONCLUIDA_ONTEM),
    _estado("reposicao_concluida_ha_200_dias", _REPOSICAO_CONCLUIDA_HA_MUITO),
])
def test_os_dois_gatilhos_nunca_disparam_para_o_mesmo_card(jobs):
    """A PROVA. Em nenhum estado do card as duas cadências são elegíveis juntas.

    Mutação obrigatória desta task: troque a regra de exclusão por "nenhuma" (apague a
    partição de `motivo_para_pular_joao`) e o estado `reposicao_concluida_ha_200_dias`
    fica vermelho — é o estado em que o cooldown já expirou e SÓ a partição separa as
    duas.
    """
    rep = S.resolver_para_agendar("reposicao_atacado", "reposicao",
                                  {"ativa": True})
    ate = S.resolver_para_agendar("reposicao_atacado", "em_atencao",
                                  {"ativa": True})
    motivo_rep = S.motivo_para_pular_joao(rep, jobs, NOW)
    motivo_ate = S.motivo_para_pular_joao(ate, jobs, NOW)

    assert not (motivo_rep is None and motivo_ate is None), (
        f"os dois gatilhos elegíveis no mesmo card: rep={motivo_rep} ate={motivo_ate}"
    )


def test_em_atencao_ignora_card_que_nunca_passou_pela_reposicao():
    """"90 dias parado" isolado NÃO é "Em atenção": a ata (38:08) descreve o estado
    de quem já esgotou a régua de Reposição, não de quem nunca entrou nela."""
    ate = S.resolver_para_agendar("reposicao_atacado", "em_atencao", {"ativa": True})
    assert S.motivo_para_pular_joao(ate, [], NOW) == "reposicao_nao_concluida"


def test_em_atencao_pega_o_card_que_esgotou_a_reposicao():
    ate = S.resolver_para_agendar("reposicao_atacado", "em_atencao", {"ativa": True})
    assert S.motivo_para_pular_joao(ate, _REPOSICAO_CONCLUIDA_ONTEM, NOW) is None


def test_reposicao_nao_volta_ao_card_que_ja_a_esgotou():
    """A regra "reposição concluída não volta" mudou de dono em 05/12/2026 (A4).

    Na régua pelo relógio da ETAPA (a do Private Label, hoje bloqueada) ela continua
    sendo a partição: card que esgotou a Reposição nunca mais entra nela.

    Na régua pelo relógio da VENDA (Atacado) quem decide é o último PEDIDO: o mesmo
    pedido não repete a régua (o cooldown por matrícula segura), mas quem esgotou a
    régua há muito tempo e voltou a comprar recomeça o ciclo. E sem ler as vendas
    ninguém entra — fail-closed.

    Régua de 08/12/2026 (H56/H64): o pedido do cenário passou de 50 para 60 dias. Com 1
    pedido o 1º toque é no dia 52 (ciclo 42 + 10); aos 50 a regra de venda já barraria
    por `pedido_recente`, antes de o cooldown e a partição serem conferidos.
    """
    por_etapa = S.resolver_para_agendar(
        "reposicao_private_label", "reposicao", {"ativa": True})
    assert por_etapa.gatilho_por_venda is False
    assert (S.motivo_para_pular_joao(por_etapa, _REPOSICAO_CONCLUIDA_HA_MUITO, NOW)
            == "reposicao_ja_concluida")

    rep = S.resolver_para_agendar("reposicao_atacado", "reposicao", {"ativa": True})
    assert rep.gatilho_por_venda is True
    pedido = [{"id": "s1", "status": None, "kit": False,
               "sold_at": (NOW - timedelta(days=60)).isoformat()}]
    # régua concluída ontem: o cooldown segura — a régua não se repete para o mesmo pedido
    assert S.motivo_para_pular_joao(
        rep, _REPOSICAO_CONCLUIDA_ONTEM, NOW, vendas=pedido) == "cooldown"
    # régua concluída há 200 dias + pedido novo há 60: ciclo novo
    assert S.motivo_para_pular_joao(
        rep, _REPOSICAO_CONCLUIDA_HA_MUITO, NOW, vendas=pedido) is None
    # sem ler as vendas, ninguém entra
    assert (S.motivo_para_pular_joao(rep, _REPOSICAO_CONCLUIDA_HA_MUITO, NOW)
            == "vendas_desconhecidas")


def test_em_atencao_repete_respeitando_o_intervalo():
    """Ata 38:08: "uma mensagem a cada três dias até ele falar que não quer"."""
    base = list(_REPOSICAO_CONCLUIDA_ONTEM)
    ate = S.resolver_para_agendar("reposicao_atacado", "em_atencao", {"ativa": True})

    recente = base + [_job_existente(
        "em_atencao", 1, "sent", sent_at=(NOW - timedelta(days=1)).isoformat(),
        created_at=NOW - timedelta(days=1), matricula="m-at-1")]
    assert S.motivo_para_pular_joao(ate, recente, NOW) == "intervalo_da_repeticao"

    vencido = base + [_job_existente(
        "em_atencao", 1, "sent", sent_at=(NOW - timedelta(days=4)).isoformat(),
        created_at=NOW - timedelta(days=4), matricula="m-at-1")]
    assert S.motivo_para_pular_joao(ate, vencido, NOW) is None


def test_em_atencao_cria_um_job_por_vez():
    """A cadência que se repete não tem fim declarado — "todos os toques de uma vez"
    é literalmente impossível nela.

    Montada direto desde a A4 (04/12/2026): a cadência é bloqueada e o agendador não a
    varre mais (`test_em_atencao_ligada_no_banco_nao_varre_mais`); a regra do "um job
    por vez" segue em `_montar_jobs_da_matricula`.
    """
    jobs = S._montar_jobs_da_matricula(
        _em_atencao_com_template(), _linha_rpc(), canal=JOAO_CHANNEL,
        conversation_id="conv-1", now=NOW, jobs_do_card=list(_REPOSICAO_CONCLUIDA_ONTEM))

    assert len(jobs) == 1
    assert jobs[0]["metadata"]["funil"] == "reposicao_atacado"
    assert jobs[0]["metadata"]["template_name"] == "joao_em_atencao_atacado_t1"
    assert jobs[0]["metadata"]["ultimo_toque"] is False  # nunca termina


# ═══════════════════════════════════════════════════════════════════════════════
# 7. A resposta do lead (ata 41:40)
# ═══════════════════════════════════════════════════════════════════════════════
def _pendentes_e_enviados():
    return [
        _job_existente("reposicao", 1, "sent",
                       sent_at=(NOW - timedelta(days=15)).isoformat(),
                       created_at=NOW - timedelta(days=15)),
        _job_existente("reposicao", 2, "pending", created_at=NOW - timedelta(days=15)),
        _job_existente("reposicao", 3, "pending", created_at=NOW - timedelta(days=15)),
    ]


def _responder(texto, jobs, *, optout=None, ajustes=None):
    # `optout=None` e não `optout=MagicMock(...)` no default: default mutável é
    # avaliado UMA vez, na definição da função — o mesmo mock era compartilhado por
    # todos os testes que não passam o seu, e `assert_not_called` de um passava a
    # depender da ORDEM em que os outros rodaram.
    optout = optout if optout is not None else MagicMock(return_value=True)
    linhas = {"follow_up_jobs": jobs}
    if ajustes is not None:
        # A tela grava em `followup_joao_ajustes`; passar o dict aqui é o equivalente
        # de o dono ter editado o número (spec 2026-09-26 §3.5). `None` = tabela vazia,
        # que é o estado de produção enquanto a migration não for aplicada.
        linhas["followup_joao_ajustes"] = [
            {"chave": chave, "valor": valor} for chave, valor in ajustes.items()]
    fake = _FakeSupabase(rows=linhas)
    with (
        patch("app.follow_up.service.get_supabase", return_value=fake),
        patch("app.campaigns.worker.handle_optout_reply", optout),
        patch("app.leads.service.get_lead", return_value={"id": "lead-1", "phone": "55…"}),
        patch("app.follow_up.service.emit_event"),
    ):
        resultado = S.processar_resposta_joao(
            "lead-1", texto, conversation_id="conv-1", now=NOW)
    return resultado, fake, optout


def test_ainda_tenho_estoque_adia_60_dias_sem_recomecar():
    """Ata 41:40 — adia 60 dias, e NÃO recomeça a contagem.

    Recomeçar devolveria a cadência ao toque 1, e o lead que disse "ainda tenho
    estoque" releria o texto que já leu.
    """
    jobs = _pendentes_e_enviados()
    # os dois pendentes estão espaçados em 15 dias na matrícula
    jobs[1]["fire_at"] = (NOW + timedelta(days=1)).isoformat()
    jobs[2]["fire_at"] = (NOW + timedelta(days=16)).isoformat()

    antigos = {j["id"]: datetime.fromisoformat(j["fire_at"]) for j in jobs}

    resultado, fake, _ = _responder("Ainda tenho estoque", jobs)

    assert resultado == C.RESPOSTA_ADIAR
    atualizados = {filtros[0][2]: payload for _, payload, filtros in fake.updates}
    assert set(atualizados) == {"job-reposicao-2-pending", "job-reposicao-3-pending"}, \
        "só os toques que AINDA NÃO saíram são adiados — o toque 1 já foi lido"
    for job_id, payload in atualizados.items():
        novo = datetime.fromisoformat(payload["fire_at"])
        assert novo >= antigos[job_id] + C.ADIAMENTO_ESTOQUE
        assert S.is_within_business_window(novo)
    # o bloco inteiro DESLIZA — a ordem (e portanto a contagem) não recomeça
    assert (datetime.fromisoformat(atualizados["job-reposicao-3-pending"]["fire_at"])
            > datetime.fromisoformat(atualizados["job-reposicao-2-pending"]["fire_at"]))
    assert not fake.inserts, "adiar nunca cria toque novo"


def _job_de_mover_existente(cadencia, sequence, status, **kw):
    """Um job de MOVER já gravado, na forma que o agendador cria."""
    job = _job_existente(cadencia, sequence, status, **kw)
    job["id"] = f"job-{cadencia}-mover-{status}"
    del job["metadata"]["toque"]          # o move não é toque
    job["metadata"].update({
        "acao": "mover_etapa", "etapa_final_key": "em_atencao", "template_name": None,
    })
    return job


def test_o_job_de_mover_desliza_junto_com_a_matricula_adiada():
    """"Ainda tenho estoque" adia os toques — e o move TEM de ir junto.

    Se ficasse parado, o card seria empurrado para "Em atenção" no meio de uma cadência
    adiada em 60 dias: a esteira voltaria a falar com um lead que o CRM já tinha
    marcado como abandonado. Não custa regra nenhuma porque o move carrega o mesmo
    `matricula_id` e uma `sequence` maior que a do último toque — `adiar_toques` o trata
    como mais um item do bloco que desliza.
    """
    nasceu = NOW
    jobs = [
        _job_existente("novo", 1, "sent", sent_at=nasceu.isoformat(), created_at=nasceu),
        _job_existente("novo", 2, "pending", created_at=nasceu),
        _job_existente("novo", 3, "pending", created_at=nasceu),
        _job_de_mover_existente("novo", 4, "pending", created_at=nasceu),
    ]
    jobs[1]["fire_at"] = (NOW + timedelta(days=2)).isoformat()
    jobs[2]["fire_at"] = (NOW + timedelta(days=4)).isoformat()
    jobs[3]["fire_at"] = (NOW + timedelta(days=5)).isoformat()

    resultado, fake, _ = _responder("Ainda tenho estoque", jobs)

    assert resultado == C.RESPOSTA_ADIAR
    atualizados = {filtros[0][2]: payload for _, payload, filtros in fake.updates}
    assert "job-novo-mover-pending" in atualizados, "o move ficou para trás"
    movido = datetime.fromisoformat(atualizados["job-novo-mover-pending"]["fire_at"])
    assert movido >= NOW + timedelta(days=5) + C.ADIAMENTO_ESTOQUE
    # e continua DEPOIS do último toque, que é o que o "mover no fim" significa
    assert movido > datetime.fromisoformat(atualizados["job-novo-3-pending"]["fire_at"])


def test_o_job_de_mover_e_cancelado_com_o_resto_no_optout():
    """Quem pediu para sair não recebe mais nada E não tem o card mexido.

    É o motivo de o move ser um JOB e não uma varredura à parte (spec 2026-09-23 §3):
    todo caminho que já cancela os `pending` da matrícula — o opt-out daqui e o
    `client_replied` do `webhook/meta_router.py` — cancela o move de graça.
    """
    mover = _job_de_mover_existente("novo", 4, "pending")
    jobs = [_job_existente("novo", 1, "sent", sent_at=NOW.isoformat()), mover]

    resultado, fake, _ = _responder("Parar mensagens", jobs)

    assert resultado == C.RESPOSTA_OPTOUT
    cancelados = [
        valor
        for _, payload, filtros in fake.updates if payload.get("status") == "cancelled"
        for _op, coluna, valor in filtros if coluna == "id"
    ]
    assert cancelados and mover["id"] in cancelados[0]


def test_botao_de_saida_reusa_handle_optout_reply():
    """Opt-out REAL — blacklist, não só "para de tocar". A autoridade é uma só."""
    optout = MagicMock(return_value=True)
    resultado, fake, _ = _responder("Parar mensagens", _pendentes_e_enviados(),
                                    optout=optout)

    assert resultado == C.RESPOSTA_OPTOUT
    optout.assert_called_once()
    cancelados = [p for _, p, _ in fake.updates if p.get("status") == "cancelled"]
    assert cancelados and cancelados[0]["cancel_reason"] == C.RESPOSTA_OPTOUT


def test_texto_comum_encerra_a_matricula_em_vez_de_adiar():
    """O TERCEIRO ramo — e é a TERCEIRA vez que este teste muda de lado.

    Até 24/09 (`test_texto_comum_nao_mexe_em_nada`) exigia `resultado is None`. De 25/09
    a 04/12 (`test_texto_comum_adia_3_dias_em_vez_de_60`) exigia o adiamento de 3 dias.
    A régua de 05/12/2026 (A3/D5) decidiu: resposta comum do lead ENCERRA a matrícula
    (`RESPOSTA_ENCERRAR`, `cancel_reason="lead_respondeu"`) — o vendedor assume a
    conversa, e a esteira não volta por cima dela.

    A IGUALDADE normalizada que as versões anteriores protegiam continua valendo:
    "ainda tenho estoque mas me manda a tabela" NÃO é o botão "Ainda tenho estoque". Se
    a comparação virasse substring um dia, este lead quente seria adiado 30 dias em vez
    de encerrado — e a asserção de que nenhum `fire_at` foi empurrado fica vermelha.
    """
    jobs = _pendentes_e_enviados()
    jobs[1]["fire_at"] = (NOW + timedelta(days=1)).isoformat()
    jobs[2]["fire_at"] = (NOW + timedelta(days=16)).isoformat()

    resultado, fake, optout = _responder(
        "ainda tenho estoque mas me manda a tabela", jobs)

    assert resultado == S.RESPOSTA_ENCERRAR
    assert S.MOTIVO_LEAD_RESPONDEU == "lead_respondeu"
    optout.assert_not_called()  # texto comum NUNCA vira blacklist
    assert not fake.inserts, "encerrar nunca cria toque novo"

    por_motivo = _cancelados(fake)
    assert set(por_motivo) == {S.MOTIVO_LEAD_RESPONDEU}
    assert set(por_motivo[S.MOTIVO_LEAD_RESPONDEU]) == {
        "job-reposicao-2-pending", "job-reposicao-3-pending"}, \
        "só os toques que AINDA NÃO saíram são encerrados — o toque 1 já foi lido"
    assert all("fire_at" not in payload for _t, payload, _f in fake.updates), \
        "resposta comum não adia mais — nem os 3 dias antigos, nem os 30 do botão"


def test_lead_sem_matricula_aberta_e_noop():
    """O escopo é a cadência do João. O público da ValerIA continua arbitrado pelo LLM
    (escada Anchor-Disrupt-Ask) e pelo caminho determinístico já existente no
    `buffer/processor.py` — este gancho não pode blacklistar por cima deles."""
    optout = MagicMock(return_value=True)
    resultado, fake, _ = _responder("Parar mensagens", [], optout=optout)
    assert resultado is None
    optout.assert_not_called()
    assert fake.updates == []


# ═══════════════════════════════════════════════════════════════════════════════
# 7.1 O RECORTE DO `client_replied` — e o fim da corrida (spec 2026-09-25 §3.2)
# ═══════════════════════════════════════════════════════════════════════════════
#
# A seção 7 pergunta "o que `processar_resposta_joao` faz". Esta pergunta outra coisa:
# **ele chega a ser chamado com alguma coisa na mão?**
#
# Até 24/09 a resposta era não, e esse era o defeito C. Dois caminhos reagiam à mesma
# resposta do lead, e um corria contra o outro:
#
#   `cancel_followups_by_phone(reason="client_replied")` — background task registrada
#       na INGESTÃO do webhook (`meta_router.py`), milissegundos após a resposta HTTP;
#   `processar_resposta_joao` — alcançado por `fire_trigger("message_received")`
#       (`buffer/processor.py`), DEPOIS do debounce do buffer e como `create_task`
#       não aguardado.
#
# O primeiro sempre chegava antes. Quando o segundo rodava, todos os jobs já estavam
# `cancelled`, ele saía no `if not pendentes: return None` e não fazia nada — e foi por
# isso que o botão "ainda tenho estoque" NUNCA adiou 60 dias em produção. Botão vivo na
# tela, morto no efeito, a mesma classe de defeito do rótulo que não casa.
#
# O recorte não faz o segundo ganhar a corrida. Ele tira o primeiro da pista.


class _TabelaDeVerdade:
    """Uma tabela que APLICA os filtros, em vez de só registrá-los.

    O `_FakeTable` do topo deste arquivo devolve `rows` fixas e guarda o que foi pedido
    — perfeito para afirmar "o código pediu X", inútil para a pergunta desta seção, que
    é **o que SOBRA na tabela depois**. Aqui o `not_.in_("job_type", ...)` tem de
    EXECUTAR: ele é o recorte inteiro, e um dublê que o ignorasse aprovaria alegremente
    a mutação que preserva em todos os motivos.
    """

    def __init__(self, banco, nome):
        self.banco = banco
        self.nome = nome
        self.op = "select"
        self.payload = None
        self.dentro: list = []   # o que `eq`/`in_` exigem
        self.fora: list = []     # o que o `not_.in_` exclui
        self._negando = False

    def select(self, *a, **k):
        self.op = "select"
        return self

    def eq(self, col, val):
        self.dentro.append((col, [val]))
        self._negando = False
        return self

    def in_(self, col, vals):
        (self.fora if self._negando else self.dentro).append((col, list(vals)))
        self._negando = False
        return self

    @property
    def not_(self):
        self._negando = True
        return self

    def order(self, *a, **k):
        return self

    def limit(self, *a, **k):
        return self

    def range(self, *a):
        return self

    def gte(self, *a):
        return self

    def lte(self, *a):
        return self

    def lt(self, *a):
        return self

    def single(self):
        return self

    def insert(self, rows):
        self.op = "insert"
        self.payload = rows
        self.banco.inserts.append((self.nome, rows))
        return self

    def update(self, payload):
        self.op = "update"
        self.payload = payload
        return self

    def _casa(self, linha):
        for col, vals in self.dentro:
            if linha.get(col) not in vals:
                return False
        for col, vals in self.fora:
            if linha.get(col) in vals:
                return False
        return True

    def execute(self):
        if self.op == "insert":
            return SimpleNamespace(data=self.payload)
        linhas = self.banco.tabelas.get(self.nome, [])
        casam = [linha for linha in linhas if self._casa(linha)]
        if self.op == "update":
            for linha in casam:
                linha.update(self.payload)
        return SimpleNamespace(data=[dict(linha) for linha in casam])


class _Banco:
    """`follow_up_jobs` + `leads` + `conversations` em memória, com estado de verdade."""

    LEAD = "lead-1"
    PHONE = "5534988861441"
    CONVERSA = "conv-1"

    def __init__(self, jobs):
        self.tabelas = {
            "leads": [{"id": self.LEAD, "phone": self.PHONE, "bsuid": None}],
            "conversations": [{"id": self.CONVERSA, "lead_id": self.LEAD}],
            "follow_up_jobs": [dict(j) for j in jobs],
        }
        self.inserts: list = []

    def table(self, nome):
        return _TabelaDeVerdade(self, nome)

    def rpc(self, nome, args):  # pragma: no cover - esta seção não varre funil
        raise AssertionError(f"esta seção não deveria chamar a RPC {nome}")

    # ── leitura, para as asserções ──────────────────────────────────────
    def jobs(self):
        return self.tabelas["follow_up_jobs"]

    def por_id(self, job_id):
        return next(j for j in self.jobs() if j["id"] == job_id)

    def pendentes(self):
        return [j for j in self.jobs() if j["status"] == "pending"]

    def pendentes_do_joao(self):
        return [j for j in self.pendentes() if j["job_type"] in C.JOB_TYPES]


def _job_na_conversa(*args, **kwargs):
    """`_job_existente` + a `conversation_id` — que é por onde o cancelamento por
    TELEFONE encontra o job (ele vai de leads → conversations → follow_up_jobs)."""
    job = _job_existente(*args, **kwargs)
    job["conversation_id"] = _Banco.CONVERSA
    job["cancel_reason"] = None
    return job


def _job_da_valeria(job_id="job-standard"):
    """Um toque do caminho `standard` da ValerIA. Não é decoração: metade do recorte é
    o que ele CONTINUA sofrendo — lá responder cancela mesmo, porque aquela cadência
    existe justamente porque o lead sumiu."""
    return {
        "id": job_id, "lead_id": _Banco.LEAD, "conversation_id": _Banco.CONVERSA,
        "job_type": "standard", "status": "pending", "sequence": 1,
        "sent_at": None, "fire_at": (NOW + timedelta(hours=2)).isoformat(),
        "created_at": NOW.isoformat(), "metadata": {}, "cancel_reason": None,
    }


def _cancelar_por_telefone(banco, reason, *, preserve_scheduled_return=True):
    with patch("app.follow_up.service.get_supabase", return_value=banco):
        S.cancel_followups_by_phone(
            _Banco.PHONE, reason=reason,
            preserve_scheduled_return=preserve_scheduled_return)


def _processar_resposta(banco, texto, *, optout=None):
    optout = optout if optout is not None else MagicMock(return_value=True)
    with (
        patch("app.follow_up.service.get_supabase", return_value=banco),
        patch("app.campaigns.worker.handle_optout_reply", optout),
        patch("app.leads.service.get_lead",
              return_value={"id": _Banco.LEAD, "phone": _Banco.PHONE}),
        patch("app.follow_up.service.emit_event"),
    ):
        return S.processar_resposta_joao(
            _Banco.LEAD, texto, conversation_id=_Banco.CONVERSA, now=NOW)


# ── O teste da corrida ──────────────────────────────────────────────────
def test_depois_do_client_replied_ainda_HA_pendentes_do_joao():
    """O defeito C, em uma linha: ontem isto seria ZERO.

    Nenhum mock de ordem, nenhum `assert_called_with` — a pergunta é factual e o banco
    responde: depois do cancelamento que o webhook registra na ingestão, ainda existe
    trabalho `pending` para `processar_resposta_joao` encontrar?
    """
    banco = _Banco([
        _job_na_conversa("novo", 1, "sent", sent_at=NOW.isoformat()),
        _job_na_conversa("novo", 2, "pending"),
        _job_na_conversa("novo", 3, "pending"),
    ])

    _cancelar_por_telefone(banco, "client_replied")

    assert len(banco.pendentes_do_joao()) == 2, (
        "o cancelamento da ingestão esvaziou a esteira do João de novo — "
        "`processar_resposta_joao` vai chegar e não achar nada para adiar, "
        "que é exatamente o defeito C")


def test_o_botao_ainda_tenho_estoque_volta_a_existir_de_ponta_a_ponta():
    """Os DOIS caminhos, na ORDEM REAL em que a produção os executa, no mesmo banco.

    É a demonstração de que o botão deixou de ser morto: o cancelamento da ingestão roda
    primeiro (como sempre rodou) e o handler ainda assim consegue aplicar os 60 dias.
    Antes do recorte, este teste falharia já no `resultado`, que seria `None`.
    """
    fire_2 = NOW + timedelta(days=2)
    fire_3 = NOW + timedelta(days=4)
    jobs = [
        _job_na_conversa("novo", 1, "sent", sent_at=NOW.isoformat()),
        _job_na_conversa("novo", 2, "pending"),
        _job_na_conversa("novo", 3, "pending"),
    ]
    jobs[1]["fire_at"] = fire_2.isoformat()
    jobs[2]["fire_at"] = fire_3.isoformat()
    banco = _Banco(jobs)

    # 1) o que o webhook faz na ingestão, milissegundos depois da resposta HTTP
    _cancelar_por_telefone(banco, "client_replied")
    # 2) o que o buffer faz depois do debounce
    resultado = _processar_resposta(banco, "Ainda tenho estoque")

    assert resultado == C.RESPOSTA_ADIAR
    assert banco.por_id("job-novo-2-pending")["status"] == "pending"
    for job_id, antes in (("job-novo-2-pending", fire_2),
                          ("job-novo-3-pending", fire_3)):
        novo = datetime.fromisoformat(banco.por_id(job_id)["fire_at"])
        assert novo >= antes + C.ADIAMENTO_ESTOQUE, (
            f"{job_id} não foi adiado em 60 dias — o botão continua morto")


# ── O teste do recorte ─────────────────────────────────────────────────
def test_client_replied_preserva_o_joao_e_cancela_o_standard_da_valeria():
    """As duas metades do recorte na MESMA chamada — porque é junto que elas se provam.

    Um teste que olhasse só o João passaria com um `return` no início da função; um que
    olhasse só o `standard` passaria sem recorte nenhum.
    """
    banco = _Banco([
        _job_na_conversa("em_conversa", 2, "pending"),
        _job_da_valeria(),
    ])

    _cancelar_por_telefone(banco, "client_replied")

    joao = banco.por_id("job-em_conversa-2-pending")
    valeria = banco.por_id("job-standard")
    assert joao["status"] == "pending", (
        "responder deixou de MATAR a esteira do João — quem decide o que uma resposta "
        "faz com ela é `processar_resposta_joao`, e ele ADIA")
    assert valeria["status"] == "cancelled", (
        "o caminho `standard` da ValerIA não muda em linha nenhuma: lá responder "
        "continua cancelando, porque aquela cadência existe porque o lead sumiu")
    assert valeria["cancel_reason"] == "client_replied"


@pytest.mark.parametrize("reason,preserve", [
    ("handoff", False),                    # agent/tools.py::encaminhar_humano
    ("sem_interesse_atual", False),        # agent/tools.py
    ("cliente_ativo_sem_demanda", False),  # agent/tools.py
    ("lead_already_served", True),         # agent/tools.py
    ("optout", False),                     # leads/service.py::apply_optout_side_effects
    ("optout_botao", False),               # idem, pelo botão do template
    ("block_manual", False),               # idem, pelo botão "Bloquear" do CRM
])
def test_motivo_terminal_continua_cancelando_o_joao(reason, preserve):
    """O recorte é do `client_replied`, e de mais NENHUM motivo.

    Este é o backstop de 15/07: o cliente pediu ao HUMANO para a IA parar, e os toques
    seguiram saindo. Transformar o recorte em "preserva sempre" reabriria aquele
    incidente pela porta dos fundos — e o custo não é um toque a mais, é mensagem de
    marketing para quem já pediu para sair, com o botão "Bloquear" e a reputação do
    número na Meta do outro lado.
    """
    banco = _Banco([
        _job_na_conversa("em_conversa", 2, "pending"),
        _job_na_conversa("em_conversa", 3, "pending"),
    ])

    _cancelar_por_telefone(banco, reason, preserve_scheduled_return=preserve)

    assert banco.pendentes_do_joao() == [], (
        f"motivo {reason!r} é uma parada TERMINAL e deixou toque do João vivo")
    assert all(j["cancel_reason"] == reason for j in banco.jobs())


def test_o_handoff_rescue_continua_preservado_no_client_replied():
    """O recorte ACRESCENTA ao que já era preservado, nunca substitui.

    `handoff_rescue` (aviso ao vendedor) e `ai_scheduled_return` (retorno que a própria
    IA prometeu) sobreviviam ao `client_replied` desde 30/06. Uma implementação que
    trocasse a lista em vez de estendê-la passaria em todos os testes acima e quebraria
    aqueles dois em silêncio.
    """
    banco = _Banco([
        _job_da_valeria("job-rescue"), _job_da_valeria("job-retorno"),
        _job_na_conversa("novo", 2, "pending"),
    ])
    banco.por_id("job-rescue")["job_type"] = "handoff_rescue"
    banco.por_id("job-retorno")["job_type"] = "ai_scheduled_return"

    _cancelar_por_telefone(banco, "client_replied")

    assert banco.por_id("job-rescue")["status"] == "pending"
    assert banco.por_id("job-retorno")["status"] == "pending"
    assert banco.por_id("job-novo-2-pending")["status"] == "pending"


def test_o_recorte_cobre_TODAS_as_cadencias_do_joao():
    """A lista de preservados sai de `cadence_joao.JOB_TYPES`, que é DERIVADA de `FUNIS`.

    Uma lista escrita à mão envelheceria calada: `joao_proposta` nasceu em 23/09 e uma
    cópia de 18/09 o teria deixado de fora — a esteira de Proposta Enviada seria a única
    a continuar morrendo quando o lead responde, e ninguém notaria.
    """
    preservados = set(S._preserved_job_types(True, "client_replied"))
    assert C.JOB_TYPES <= preservados, C.JOB_TYPES - preservados
    assert "standard" not in preservados


def test_sem_motivo_declarado_o_joao_NAO_e_preservado():
    """`reason` ganhou default — e o default cai no lado seguro.

    O único chamador de produção sempre passa o motivo; o default existe para quem
    chama a função direto (a suíte do backstop de 15/07 é quem faz isso). Se ele
    preservasse, a mutação proibida — "preserva sempre" — estaria escrita na
    ASSINATURA, onde nenhum dos testes de motivo terminal acima a pegaria.
    """
    assert S._preserved_job_types(True) == ["handoff_rescue", "ai_scheduled_return"]
    assert not (C.JOB_TYPES & set(S._preserved_job_types(False)))


# ── Resposta no meio: a esteira SAI DA FRENTE (régua de 05/12/2026) ───────────
def test_resposta_a_um_disparo_em_massa_tambem_encerra_a_matricula_do_joao():
    """H117 (16/12/2026): a trava de 48 h só ADIA o toque depois de um disparo; a RESPOSTA
    do lead ao disparo continua encerrando a matrícula aberta do João (`lead_respondeu`),
    porque a resposta é lida pelo lead, não pela origem da mensagem que ele respondeu."""
    banco = _Banco([
        _job_na_conversa("novo", 1, "sent", sent_at=(NOW - timedelta(days=3)).isoformat()),
        _job_na_conversa("novo", 2, "pending"),
        _job_na_conversa("novo", 3, "pending", ultimo=True),
    ])
    resultado = _processar_resposta(banco, "vi a promoção do disparo, quero saber o preço")
    assert resultado == S.RESPOSTA_ENCERRAR
    assert banco.pendentes_do_joao() == []
    for job_id in ("job-novo-2-pending", "job-novo-3-pending"):
        assert banco.por_id(job_id)["cancel_reason"] == S.MOTIVO_LEAD_RESPONDEU


def test_lead_que_responde_no_toque_2_encerra_o_resto_da_MESMA_matricula():
    """Substitui `test_lead_que_responde_no_toque_2_mantem_os_toques_3_e_4_da_MESMA_
    matricula`, cuja premissa foi revogada em 05/12/2026 (A3/D5).

    De 25/09 a 04/12 a resposta comum ADIAVA 3 dias e a matrícula continuava de onde
    parou. A decisão nova é que a resposta ENCERRA: os toques que ainda não saíram e o
    job de mover são cancelados com `lead_respondeu` (quem respondeu não vai a "Em
    atenção"), e o vendedor assume.

    O que o teste antigo protegia e continua valendo: os DOIS caminhos rodam na ordem
    real da produção (o `client_replied` da ingestão primeiro, sem esvaziar a esteira),
    nenhuma matrícula NOVA nasce da resposta, e os toques já enviados não são
    reescritos.
    """
    nasceu = NOW - timedelta(days=30)
    mover = _job_de_mover_existente("reposicao", 4, "pending", matricula="m-unica",
                                    created_at=nasceu)
    mover["conversation_id"] = _Banco.CONVERSA
    jobs = [
        _job_na_conversa("reposicao", 1, "sent", matricula="m-unica", created_at=nasceu,
                         sent_at=(NOW - timedelta(days=30)).isoformat()),
        _job_na_conversa("reposicao", 2, "sent", matricula="m-unica", created_at=nasceu,
                         sent_at=NOW.isoformat()),
        _job_na_conversa("reposicao", 3, "pending", matricula="m-unica",
                         created_at=nasceu, ultimo=True),
        mover,
    ]
    jobs[2]["fire_at"] = (NOW + timedelta(days=30)).isoformat()
    jobs[3]["fire_at"] = (NOW + timedelta(days=31)).isoformat()
    banco = _Banco(jobs)

    _cancelar_por_telefone(banco, "client_replied")
    assert len(banco.pendentes_do_joao()) == 2, "a ingestão não decide pelo João"
    resultado = _processar_resposta(banco, "opa, me manda a tabela de preços")

    assert resultado == S.RESPOSTA_ENCERRAR
    assert not banco.inserts, "responder não cria matrícula nova"
    assert banco.pendentes_do_joao() == []

    for job_id in ("job-reposicao-3-pending", "job-reposicao-mover-pending"):
        encerrado = banco.por_id(job_id)
        assert encerrado["status"] == "cancelled"
        assert encerrado["cancel_reason"] == S.MOTIVO_LEAD_RESPONDEU
        assert encerrado["metadata"]["matricula_id"] == "m-unica"

    # e os dois que já saíram não são tocados: cancelar um `sent` reescreveria a história
    assert banco.por_id("job-reposicao-1-sent")["status"] == "sent"
    assert banco.por_id("job-reposicao-2-sent")["status"] == "sent"


# ═══════════════════════════════════════════════════════════════════════════════
# 8. Onde isto se liga ao que já roda
# ═══════════════════════════════════════════════════════════════════════════════
@pytest.mark.asyncio
async def test_o_tick_de_automacao_chama_o_agendador():
    from app.automation import triggers as T

    with (
        patch("app.automation.triggers.get_supabase", return_value=MagicMock()),
        patch("app.automation.triggers.get_campaigns_with_trigger_type", return_value=[]),
        patch("app.automation.triggers.agendar_cadencias_joao") as mock_agendar,
    ):
        await T.check_polling_triggers(NOW)
    mock_agendar.assert_called_once()


@pytest.mark.asyncio
async def test_falha_do_agendador_nao_derruba_o_tick():
    from app.automation import triggers as T

    with (
        patch("app.automation.triggers.get_supabase", return_value=MagicMock()),
        patch("app.automation.triggers.get_campaigns_with_trigger_type", return_value=[]),
        patch("app.automation.triggers.agendar_cadencias_joao",
              side_effect=RuntimeError("boom")),
    ):
        await T.check_polling_triggers(NOW)  # não levanta


@pytest.mark.asyncio
async def test_inbound_do_lead_chega_na_cadencia_do_joao():
    """O gancho REUSADO: `fire_trigger('message_received')` já recebe o texto do lead
    (`buffer/processor.py` o dispara em todo inbound, ANTES do gate de canal humano —
    e o público do João está justamente atrás desse gate)."""
    from app.automation import triggers as T

    with (
        patch("app.automation.triggers.get_campaigns_with_trigger_type", return_value=[]),
        patch("app.automation.triggers.processar_resposta_joao") as mock_resposta,
    ):
        await T.fire_trigger("message_received", "lead-1",
                             {"body": "Ainda tenho estoque"})
    mock_resposta.assert_called_once()
    assert mock_resposta.call_args[0][0] == "lead-1"
    assert mock_resposta.call_args[0][1] == "Ainda tenho estoque"


# ═══════════════════════════════════════════════════════════════════════════════
# 9. A sobreposição do banco, lida pelo agendador
# ═══════════════════════════════════════════════════════════════════════════════
def test_overrides_ausentes_valem_o_codigo():
    fake = _FakeSupabase(rows={"followup_joao_cadencia": [], "followup_joao_toque": []})
    with patch("app.follow_up.service.get_supabase", return_value=fake):
        assert S.carregar_overrides_joao() == {}


def test_overrides_montam_a_forma_que_resolver_consome():
    """A PK das duas tabelas mudou no Lote 1: `(funil, cadencia)` e
    `(funil, cadencia, toque)` — sem coluna `linha`. A forma devolvida acompanha:
    `{funil: {codigo: {gatilho_dias, ativa, toques}}}`."""
    fake = _FakeSupabase(rows={
        "followup_joao_cadencia": [
            {"funil": "reposicao_atacado", "cadencia": "reposicao",
             "gatilho_dias": 60, "ativa": True}],
        "followup_joao_toque": [
            {"funil": "reposicao_atacado", "cadencia": "reposicao", "toque": 2,
             "dias": 20, "template_name": None}],
    })
    with patch("app.follow_up.service.get_supabase", return_value=fake):
        overrides = S.carregar_overrides_joao()

    assert overrides["reposicao_atacado"]["reposicao"]["gatilho_dias"] == 60
    assert overrides["reposicao_atacado"]["reposicao"]["ativa"] is True
    assert overrides["reposicao_atacado"]["reposicao"]["toques"][2]["dias"] == 20


def test_overrides_de_par_invalido_sao_ignorados():
    """`(funil, cadencia)` que não existe em `cj.FUNIS` (ex. `atacado`/`reposicao`, ou
    qualquer par com `funil="recuperacao"`) é descartado — mesma trava que o CHECK do
    banco impõe, replicada aqui para o caso de a tabela ser editada por fora do CRM."""
    fake = _FakeSupabase(rows={
        "followup_joao_cadencia": [
            {"funil": "atacado", "cadencia": "reposicao",  # par inválido
             "gatilho_dias": 10, "ativa": True},
            {"funil": "recuperacao", "cadencia": "novo",  # recuperacao não tem par
             "gatilho_dias": 5, "ativa": True},
        ],
        "followup_joao_toque": [
            {"funil": "atacado", "cadencia": "reposicao", "toque": 1,
             "dias": 1, "template_name": "x"},
        ],
    })
    with patch("app.follow_up.service.get_supabase", return_value=fake):
        overrides = S.carregar_overrides_joao()

    assert overrides == {}


def test_tabela_ausente_desliga_tudo_em_vez_de_ligar():
    """A migration NÃO é aplicada pelo deploy (é a decisão da Task J1). Até que um
    humano a rode, a leitura falha — e falhar para o lado de "desligado" é a única
    falha segura: o outro lado seriam 888 templates."""
    fake = _FakeSupabase(tabelas_quebradas={"followup_joao_cadencia"})
    with patch("app.follow_up.service.get_supabase", return_value=fake):
        assert S.carregar_overrides_joao() == {}


# ═══════════════════════════════════════════════════════════════════════════════
# 10. O BOTÃO POSITIVO — "Preciso repor" encerra a esteira (spec 2026-09-26 §2.3)
# ═══════════════════════════════════════════════════════════════════════════════
#
# Até 25/09 esta frase caía no ramo genérico: adiava 3 dias e mandava outro "ainda
# tem estoque?" depois, possivelmente enquanto o João já negociava. É a mesma classe
# de botão morto que chegou a produção duas vezes nesta base (os rótulos de opt-out
# dos 3 templates antigos, e a ambiguidade de funil por substring).
def _matricula_com_move(cadencia="reposicao"):
    """Uma matrícula viva: um toque já enviado, dois pendentes e o job de mover."""
    return [
        _job_existente(cadencia, 1, "sent", sent_at=(NOW - timedelta(days=15)).isoformat(),
                       created_at=NOW - timedelta(days=15)),
        _job_existente(cadencia, 2, "pending", created_at=NOW - timedelta(days=15)),
        _job_existente(cadencia, 3, "pending", created_at=NOW - timedelta(days=15)),
        _job_de_mover_existente(cadencia, 5, "pending", created_at=NOW - timedelta(days=15)),
    ]


def _cancelados(fake):
    """`{cancel_reason: [ids cancelados]}` a partir dos updates que o dublê gravou."""
    saida: dict[str, list] = {}
    for _tabela, payload, filtros in fake.updates:
        if payload.get("status") != "cancelled":
            continue
        ids: list = []
        for _op, coluna, valor in filtros:
            if coluna == "id":
                ids.extend(valor if isinstance(valor, list) else [valor])
        saida.setdefault(payload.get("cancel_reason"), []).extend(ids)
    return saida


def test_o_botao_positivo_encerra_a_matricula_inteira_o_move_junto():
    """O objetivo foi alcançado: a esteira sai da frente e o vendedor assume.

    O JOB DE MOVER TEM DE CAIR JUNTO, e é por isso que ele é um job e não uma
    varredura à parte (spec 2026-09-23 §3): mover para "Em atenção" o card de um lead
    que acabou de dizer "preciso repor" seria marcar como abandonado exatamente quem
    levantou a mão.
    """
    jobs = _matricula_com_move()
    resultado, fake, optout = _responder("Preciso repor", jobs)

    assert resultado == C.RESPOSTA_INTERESSE
    por_motivo = _cancelados(fake)
    assert set(por_motivo) == {S.MOTIVO_INTERESSE}
    cancelados = set(por_motivo[S.MOTIVO_INTERESSE])
    assert cancelados == {
        "job-reposicao-2-pending",
        "job-reposicao-3-pending",
        "job-reposicao-mover-pending",
    }, "os toques restantes E o move"
    # o toque JÁ ENVIADO não é tocado — cancelar um `sent` reescreveria a história
    assert "job-reposicao-1-sent" not in cancelados


def test_o_botao_positivo_NAO_e_blacklist():
    """"Preciso repor" é o lead mais quente da esteira. Blacklistá-lo seria perder a
    venda e mais todas as futuras — `handle_optout_reply` grava `leads.opt_out` e joga
    o card no funil Blacklist. O `cancel_reason` também é OUTRO, e é o que separa os
    dois casos num relatório."""
    optout = MagicMock(return_value=True)
    resultado, fake, _ = _responder("Quero a tabela", _matricula_com_move(),
                                    optout=optout)

    assert resultado == C.RESPOSTA_INTERESSE
    optout.assert_not_called()
    assert S.MOTIVO_INTERESSE != C.RESPOSTA_OPTOUT
    assert list(_cancelados(fake)) == [S.MOTIVO_INTERESSE]


def test_o_botao_positivo_nao_adia_nem_cria_nada():
    """Encerrar é encerrar: nenhum `fire_at` empurrado (o que deixaria o toque vivo
    para daqui a 30 dias) e nenhum job novo."""
    _resultado, fake, _ = _responder("Quero repor agora", _matricula_com_move())

    assert not fake.inserts
    assert all(payload.get("status") == "cancelled"
               for _t, payload, _f in fake.updates), \
        "o ramo de interesse não empurra fire_at — ele cancela"


@pytest.mark.parametrize("texto, esperado", [
    # A PRECEDÊNCIA de ponta a ponta: saída → interesse → adiamento → comum.
    ("Parar mensagens", C.RESPOSTA_OPTOUT),
    ("Preciso repor", C.RESPOSTA_INTERESSE),
    ("Quero os números", C.RESPOSTA_INTERESSE),      # Private Label t3
    ("Quero programar", C.RESPOSTA_INTERESSE),       # Private Label t4
    ("Ainda tenho estoque", C.RESPOSTA_ADIAR),
    # Resposta comum ENCERRA desde 05/12/2026 (A3/D5); de 25/09 a 04/12 adiava 3 dias.
    ("bom dia, tudo bem?", S.RESPOSTA_ENCERRAR),
])
def test_a_precedencia_dos_quatro_ramos(texto, esperado):
    """O ramo escolhido é observável no RETORNO, e é o retorno que o webhook lê.

    A ordem importa nas duas pontas: saída primeiro porque é a única irreversível, e
    interesse ANTES de adiamento porque tratar "quero repor agora" como adiamento
    calaria a esteira por 30 dias em cima do sinal mais quente que ela produz.
    """
    resultado, _fake, _optout = _responder(texto, _matricula_com_move())
    assert resultado == esperado


def test_lead_sem_matricula_aberta_nao_e_encerrado_por_interesse():
    """O escopo desta função é a cadência do João, nos QUATRO ramos. Sem matrícula
    aberta não há o que encerrar, e agir fora dela reabriria por outra porta o buraco
    que `_optout_deterministico_cabe` fecha no `buffer/processor.py`."""
    resultado, fake, _ = _responder("Preciso repor", [])
    assert resultado is None
    assert fake.updates == []


def test_matricula_encerrada_por_interesse_NAO_libera_rematricula():
    """A trava que impede o encerramento de virar laço.

    `motivo_para_pular_joao` lê job `cancelled` como "o lead respondeu no meio" e por
    isso NÃO deixa a matrícula segurar o cooldown (regra de 23/09, e ela está certa
    para aquele caso). Com o ramo novo, o mesmo `cancelled` passaria a significar o
    CONTRÁRIO — a esteira alcançou o objetivo — e o card voltaria a ser elegível no
    tick seguinte, 30 segundos depois: rematriculado do toque 1, em cima de uma
    negociação em andamento, a um template de marketing por volta.

    Na Reposição o move do toque 1 já tira o card da etapa de entrada e fecha o laço
    por fora. Esta trava cobre o resto: as três cadências de prospecção não movem card
    no meio, e "quero a tabela" é uma frase perfeitamente natural para um lead de
    Atacado DIGITAR.
    """
    cadencia = S.resolver_para_agendar("atacado", "novo", {"ativa": True})
    encerrada = [
        _job_existente("novo", 1, "sent", sent_at=NOW.isoformat()),
        _job_existente("novo", 2, "cancelled", cancel_reason=S.MOTIVO_INTERESSE),
    ]
    assert S.motivo_para_pular_joao(cadencia, encerrada, NOW) == "cooldown"

    # o contraste, que é a regra de 23/09 intacta: quem respondeu no meio REENTRA
    interrompida = [
        _job_existente("novo", 1, "sent", sent_at=NOW.isoformat()),
        _job_existente("novo", 2, "cancelled", cancel_reason="client_replied"),
    ]
    assert S.motivo_para_pular_joao(cadencia, interrompida, NOW) is None

    # e uma matrícula em que o opt-out entrou no meio do encerramento continua
    # INTERROMPIDA: basta um cancelado que não seja por interesse
    misto = interrompida + [
        _job_existente("novo", 3, "cancelled", cancel_reason=S.MOTIVO_INTERESSE)]
    assert S.motivo_para_pular_joao(cadencia, misto, NOW) is None


# ═══════════════════════════════════════════════════════════════════════════════
# 11. OS AJUSTES GLOBAIS — dois números do MOTOR, não da cadência
# ═══════════════════════════════════════════════════════════════════════════════
_CHAVES_DOS_AJUSTES = {
    # as duas de 26/09/2026
    "teto_diario_disparos", "adiamento_estoque_dias",
    # as nove da régua de 05/12/2026 (P4, base fria, N37/E19, E15, N9)
    "terceiro_toque", "base_fria_dias", "abertura_automatica",
    "abertura_piloto_por_dia", "abertura_hora_inicio", "abertura_hora_fim",
    "teto_diario_ligado", "em_atencao_para_perdido", "em_atencao_dias",
}


def test_os_defaults_de_codigo_sao_os_da_spec():
    """Os dois números de 26/09 não mudaram; a régua de 05/12/2026 acrescentou nove
    chaves, e TODA chave liga/desliga de comportamento novo nasce DESLIGADA (0) — só o
    teto diário, que já existia, nasce ligado."""
    assert S.AJUSTES_PADRAO == {
        "teto_diario_disparos": 100, "adiamento_estoque_dias": 30,
        "terceiro_toque": 0,
        "base_fria_dias": 14,
        "abertura_automatica": 0,
        "abertura_piloto_por_dia": 5,
        "abertura_hora_inicio": 8,
        "abertura_hora_fim": 21,
        "teto_diario_ligado": 1,
        "em_atencao_para_perdido": 0,
        "em_atencao_dias": 30,
    }


def test_o_default_do_adiamento_e_o_MESMO_dos_dois_lados():
    """`cadence_joao.ADIAMENTO_ESTOQUE` e `AJUSTES_PADRAO["adiamento_estoque_dias"]`
    são o mesmo número escrito em dois módulos — o primeiro porque `adiar_toques` é
    uma função pura que precisa de um default, o segundo porque a tela precisa mostrar
    "o valor de código" ao lado do efetivo. Divergir seria a tela prometer 30 e o
    motor esperar 60."""
    assert C.ADIAMENTO_ESTOQUE == timedelta(
        days=S.AJUSTES_PADRAO["adiamento_estoque_dias"])


def test_leitura_fail_closed_devolve_os_defaults_sem_a_tabela():
    """A migration 20260926 NÃO é aplicada pelo deploy — um humano a roda à mão. Até
    lá a leitura falha, e falhar para os defaults é a única falha segura: o teto de
    100/dia continua valendo e o botão continua adiando 30 dias. O outro lado ("não li
    o teto, logo não há teto") seria o incidente de 16/09 por uma tabela inexistente.
    """
    fake = _FakeSupabase(tabelas_quebradas={"followup_joao_ajustes"})
    with patch("app.follow_up.service.get_supabase", return_value=fake):
        lidos = S.carregar_ajustes_joao()
    assert lidos == S.AJUSTES_PADRAO
    # o motor segue de pé: a exceção é engolida, e TODAS as chaves voltam preenchidas
    # (quem chama indexa direto, sem `.get` com default espalhado por três arquivos).
    # Eram duas até 04/12; a régua de 05/12/2026 acrescentou nove.
    assert set(lidos) == _CHAVES_DOS_AJUSTES


def test_o_aviso_da_tabela_ausente_sai_uma_vez_por_processo(caplog):
    """Mesma disciplina de `carregar_overrides_joao`: o tick roda a cada 30s e este
    erro é ESPERADO enquanto a migration não for aplicada à mão. Repeti-lo em todo
    tick afogaria o log de verdade — ~2.880 linhas por dia, por processo."""
    fake = _FakeSupabase(tabelas_quebradas={"followup_joao_ajustes"})
    with patch("app.follow_up.service.get_supabase", return_value=fake), \
            patch.object(S, "_joao_ajustes_aviso_dado", False):
        with caplog.at_level("WARNING", logger="app.follow_up.service"):
            S.carregar_ajustes_joao()
            S.carregar_ajustes_joao()
            S.carregar_ajustes_joao()
    avisos = [r for r in caplog.records if "ajustes globais" in r.getMessage()]
    assert len(avisos) == 1


def test_tabela_vazia_tambem_vale_o_codigo():
    """Ausência de LINHA significa o mesmo que ausência de TABELA: vale o código."""
    fake = _FakeSupabase(rows={"followup_joao_ajustes": []})
    with patch("app.follow_up.service.get_supabase", return_value=fake):
        assert S.carregar_ajustes_joao() == S.AJUSTES_PADRAO


def test_o_banco_sobrepoe_chave_a_chave():
    """Gravar um dos dois não apaga o outro — a tela edita os campos separadamente."""
    fake = _FakeSupabase(rows={"followup_joao_ajustes": [
        {"chave": "teto_diario_disparos", "valor": 30}]})
    with patch("app.follow_up.service.get_supabase", return_value=fake):
        ajustes = S.carregar_ajustes_joao()
    assert ajustes["teto_diario_disparos"] == 30
    assert ajustes["adiamento_estoque_dias"] == \
        S.AJUSTES_PADRAO["adiamento_estoque_dias"]


@pytest.mark.parametrize("linha", [
    {"chave": "teto_diario", "valor": 50},            # chave que o motor não lê
    {"chave": "teto_diario_disparos", "valor": 0},    # zero pararia o motor em silêncio
    {"chave": "teto_diario_disparos", "valor": -1},
    {"chave": "teto_diario_disparos", "valor": None},
    {"chave": "adiamento_estoque_dias", "valor": "trinta"},
])
def test_linha_invalida_e_descartada_em_vez_de_derrubar_o_motor(linha):
    """Mesmas travas do CHECK da migration, replicadas aqui para o caso de a tabela
    ser editada por fora do CRM — a mesma disciplina de
    `test_overrides_de_par_invalido_sao_ignorados`."""
    fake = _FakeSupabase(rows={"followup_joao_ajustes": [linha]})
    with patch("app.follow_up.service.get_supabase", return_value=fake):
        assert S.carregar_ajustes_joao() == S.AJUSTES_PADRAO


def test_as_chaves_sao_as_MESMAS_do_check_da_migration():
    """Uma chave que exista só de um lado é configuração que a tela grava e o motor
    nunca lê — ou o contrário. O CHECK `followup_joao_ajustes_chave_valida` foi
    REDEFINIDO por `supabase/migrations/20261205_s3b_cadencia.sql` (antes morava na
    20260926 e na 20261006c), e é a redefinição que vale no banco."""
    import re
    from pathlib import Path
    sql = (Path(__file__).resolve().parents[2] / "supabase" / "migrations"
           / "20261205_s3b_cadencia.sql").read_text(encoding="utf-8")
    sem_comentarios = "\n".join(
        linha for linha in sql.splitlines() if not linha.lstrip().startswith("--"))
    bloco = re.search(
        r"ADD CONSTRAINT followup_joao_ajustes_chave_valida CHECK \((.*?)\);",
        sem_comentarios, re.S)
    assert bloco, "a 20261205 deixou de redefinir o CHECK das chaves"
    no_check = set(re.findall(r"'([a-z_]+)'", bloco.group(1)))

    for chave in S.AJUSTES_PADRAO:
        assert chave in no_check, chave
    # e o outro lado: o CHECK só aceita o que o motor lê. A única chave fora de
    # `AJUSTES_PADRAO` é a do P6.1, lida por `carregar_dias_sem_prospeccao_apos_venda`.
    assert no_check - set(S.AJUSTES_PADRAO) == {"dias_sem_prospeccao_apos_venda"}


def test_o_adiamento_do_botao_vem_do_banco_e_nao_da_constante():
    """§3.4: `ADIAMENTO_ESTOQUE` virou o DEFAULT DE CÓDIGO; o valor efetivo é do dono.

    MUTAÇÃO: trocar `carregar_ajustes_joao()["adiamento_estoque_dias"]` de volta pela
    constante deixa este teste vermelho — o slide seria de 30 dias e não de 45.
    """
    jobs = _pendentes_e_enviados()
    jobs[1]["fire_at"] = (NOW + timedelta(days=1)).isoformat()
    jobs[2]["fire_at"] = (NOW + timedelta(days=16)).isoformat()
    antigos = {j["id"]: datetime.fromisoformat(j["fire_at"]) for j in jobs}

    resultado, fake, _ = _responder("Ainda tenho estoque", jobs,
                                    ajustes={"adiamento_estoque_dias": 45})

    assert resultado == C.RESPOSTA_ADIAR
    atualizados = {filtros[0][2]: payload for _t, payload, filtros in fake.updates}
    assert atualizados
    for job_id, payload in atualizados.items():
        novo = datetime.fromisoformat(payload["fire_at"])
        assert novo >= antigos[job_id] + timedelta(days=45)
        # e NÃO os 30 do código: a distância tem de vir do banco
        assert novo > antigos[job_id] + C.ADIAMENTO_ESTOQUE
        assert S.is_within_business_window(novo)


# ═══════════════════════════════════════════════════════════════════════════════
# 12. O TETO DIÁRIO DE DISPAROS (spec 2026-09-26 §4)
# ═══════════════════════════════════════════════════════════════════════════════
#
# `JOAO_TETO_PADRAO = 20` é POR PASSAGEM, e o polling roda a cada 30s — até 2.400
# matrículas por hora numa esteira. Com os 672 cards elegíveis medidos em 26/09, o
# toque 1 sairia para todos em minutos: a forma já medida em 16/09 ("888 cards em 6
# minutos"). Os dois tetos coexistem e NÃO são a mesma coisa.
def _job_disparado(job_type="joao_reposicao", *, hora_utc, lead="lead-disparado",
                   acao=None):
    return {
        "id": f"disparo-{hora_utc.isoformat()}-{lead}",
        "lead_id": lead,
        "job_type": job_type,
        "status": "sent",
        "sequence": 1,
        "sent_at": hora_utc.isoformat(),
        "fire_at": hora_utc.isoformat(),
        "created_at": hora_utc.isoformat(),
        "metadata": {"acao": acao} if acao else {},
    }


def _filtros_do_select(fake, tabela="follow_up_jobs"):
    return [filtros for nome, filtros in fake.selects if nome == tabela]


def _limite(filtros, op):
    return next(valor for o, _coluna, valor in filtros if o == op)


def test_disparos_de_hoje_conta_os_templates_do_joao():
    fake = _FakeSupabase(rows={"follow_up_jobs": [
        _job_disparado(hora_utc=NOW, lead="a"),
        _job_disparado("joao_novo", hora_utc=NOW, lead="b"),
    ]})
    assert S.disparos_de_hoje(fake, now=NOW) == 2


def test_o_job_de_mover_nao_gasta_orcamento_de_disparo():
    """Ele é do João, é marcado `sent` e ganha `sent_at` como qualquer outro — mas não
    manda mensagem nenhuma. A unidade declarada do teto é TEMPLATE (spec §4); contar o
    move gastaria orçamento de disparo com uma escrita em `deals`."""
    fake = _FakeSupabase(rows={"follow_up_jobs": [
        _job_disparado(hora_utc=NOW, lead="a"),
        _job_disparado(hora_utc=NOW, lead="b", acao="mover_etapa"),
    ]})
    assert S.disparos_de_hoje(fake, now=NOW) == 1


def test_a_contagem_pergunta_so_pelos_job_types_do_joao():
    """O caminho `standard` da ValerIA fica FORA do teto, de propósito: lá é texto
    livre do LLM dentro de uma janela de 24h que o lead abriu, e é o único follow-up
    que roda de verdade em produção (8.140 jobs).

    Desde 05/12/2026 (N37/E19) a consulta também traz `handoff_rescue`, porque a
    ABERTURA NOVA do repasse é um template do João que viaja nesse job_type. O resgate
    ANTIGO continua fora da conta, como sempre esteve: quem separa os dois é
    `job_consome_o_teto`, pela marca `metadata.abertura`.
    """
    fake = _FakeSupabase(rows={"follow_up_jobs": []})
    S.disparos_de_hoje(fake, now=NOW)

    filtros = _filtros_do_select(fake)[0]
    tipos = next(valor for op, coluna, valor in filtros
                 if op == "in" and coluna == "job_type")
    # o kit (P6) também conta no teto
    assert set(tipos) == set(C.JOB_TYPES_TODOS) | {"handoff_rescue"}
    assert "standard" not in tipos

    resgate_antigo = _job_disparado("handoff_rescue", hora_utc=NOW, lead="resgate")
    abertura_nova = _job_disparado("handoff_rescue", hora_utc=NOW, lead="abertura")
    abertura_nova["metadata"] = {"abertura": S.ABERTURA_NOVA}
    com_repasse = _FakeSupabase(rows={"follow_up_jobs": [
        _job_disparado(hora_utc=NOW, lead="toque"), resgate_antigo, abertura_nova]})
    assert S.disparos_de_hoje(com_repasse, now=NOW) == 1, \
        "conta só o toque: a abertura nova saiu do teto em 11/12/2026 (H113, 'abertura " \
        "de repasse nao conta como follow-up'); o resgate antigo NUNCA contou"


def test_a_contagem_e_UMA_consulta_so():
    """"UMA consulta por tick, nunca uma por job" (spec §4). O tick roda a cada 30s."""
    fake = _FakeSupabase(rows={"follow_up_jobs": [
        _job_disparado(hora_utc=NOW, lead=str(n)) for n in range(20)]})
    S.disparos_de_hoje(fake, now=NOW)
    assert len(_filtros_do_select(fake)) == 1


def test_a_contagem_e_fail_closed_quando_a_leitura_falha():
    """Não saber quantos templates já saíram hoje não é razão para mandar mais. O
    sentinela é maior que qualquer teto que o CHECK da tabela aceite, para que tanto
    `>= teto` quanto `teto - disparos` leiam "sem saldo"."""
    fake = _FakeSupabase(tabelas_quebradas={"follow_up_jobs"})
    assert S.disparos_de_hoje(fake, now=NOW) == S.DISPAROS_ILEGIVEIS
    assert S.DISPAROS_ILEGIVEIS > S.AJUSTES_PADRAO["teto_diario_disparos"]


# ── A VIRADA DO DIA — America/Sao_Paulo, nunca UTC ───────────────────────────
#
# São Paulo está em UTC-3 o ano inteiro (o horário de verão acabou em 2019), então
# das 21h à meia-noite BRT o relógio UTC JÁ ESTÁ no dia seguinte. Contar por UTC
# viraria a conta às 21h e daria um segundo orçamento de 100 disparos em cima do
# primeiro, todo santo dia — e justamente na faixa em que um atraso de fila empurra
# os toques acumulados.
VINTE_E_UMA_BRT = datetime(2026, 9, 15, 0, 30, tzinfo=timezone.utc)   # 14/09, 21h30 BRT


def test_a_virada_do_dia_e_por_sao_paulo_e_nao_por_utc():
    """Às 21h30 BRT o UTC já é dia 15 — e a janela contada tem de ser a do dia 14."""
    fake = _FakeSupabase(rows={"follow_up_jobs": []})
    S.disparos_de_hoje(fake, now=VINTE_E_UMA_BRT)

    filtros = _filtros_do_select(fake)[0]
    inicio = datetime.fromisoformat(_limite(filtros, "gte"))
    fim = datetime.fromisoformat(_limite(filtros, "lt"))

    assert inicio == datetime(2026, 9, 14, 3, 0, tzinfo=timezone.utc)   # 14/09 00h BRT
    assert fim == datetime(2026, 9, 15, 3, 0, tzinfo=timezone.utc)      # 15/09 00h BRT
    assert fim - inicio == timedelta(days=1)

    # o que a conta por UTC teria feito, e que este teste existe para impedir:
    assert inicio != VINTE_E_UMA_BRT.replace(hour=0, minute=0)


def test_o_toque_da_manha_continua_dentro_da_janela_as_21h():
    """A prova de que a contagem NÃO PULA na virada de UTC: um template que saiu às
    10h BRT do mesmo dia ainda pertence à janela quando o relógio UTC marca 00h30 do
    dia seguinte. Pela conta de UTC ele ficaria de fora, o saldo voltaria a 100 às
    21h, e a esteira ganharia um segundo orçamento diário."""
    de_manha = datetime(2026, 9, 14, 13, 0, tzinfo=timezone.utc)        # 10h BRT
    a_noite = datetime(2026, 9, 15, 0, 10, tzinfo=timezone.utc)         # 21h10 BRT
    fake = _FakeSupabase(rows={"follow_up_jobs": [
        _job_disparado(hora_utc=de_manha, lead="manha"),
        _job_disparado(hora_utc=a_noite, lead="noite"),
    ]})

    assert S.disparos_de_hoje(fake, now=VINTE_E_UMA_BRT) == 2

    filtros = _filtros_do_select(fake)[0]
    inicio = datetime.fromisoformat(_limite(filtros, "gte"))
    fim = datetime.fromisoformat(_limite(filtros, "lt"))
    for disparado in (de_manha, a_noite):
        assert inicio <= disparado < fim

    # e o dia SEGUINTE é outra janela — o saldo só se renova à meia-noite BRT
    meia_noite_e_dez = datetime(2026, 9, 15, 3, 10, tzinfo=timezone.utc)
    outro = _FakeSupabase(rows={"follow_up_jobs": []})
    S.disparos_de_hoje(outro, now=meia_noite_e_dez)
    novo_inicio = datetime.fromisoformat(_limite(_filtros_do_select(outro)[0], "gte"))
    assert novo_inicio == fim


# ── O ADIAMENTO do job que estourou o teto — nunca o cancelamento ────────────
def test_adiar_job_para_amanha_empurra_para_as_9h_do_proximo_dia_util():
    fake = _FakeSupabase()
    S.adiar_job_para_amanha("job-1", fake, now=NOW)         # segunda, 10h BRT

    assert len(fake.updates) == 1
    _tabela, payload, filtros = fake.updates[0]
    assert datetime.fromisoformat(payload["fire_at"]) == \
        datetime(2026, 9, 15, 12, 0, tzinfo=timezone.utc)   # terça, 09h BRT
    assert filtros == [("eq", "id", "job-1")]


def test_adiar_na_sexta_pula_o_fim_de_semana():
    """Reusa `_clamp_to_business_window` em vez de repetir a regra: uma segunda cópia
    divergiria, e o sintoma seria um template saindo num sábado."""
    sexta = datetime(2026, 9, 18, 13, 0, tzinfo=timezone.utc)
    fake = _FakeSupabase()
    S.adiar_job_para_amanha("job-1", fake, now=sexta)

    alvo = datetime.fromisoformat(fake.updates[0][1]["fire_at"])
    assert alvo == datetime(2026, 9, 21, 12, 0, tzinfo=timezone.utc)   # segunda, 09h
    assert S.is_within_business_window(alvo)


def test_adiar_NUNCA_cancela():
    """MUTAÇÃO OBRIGATÓRIA do plano, do lado do service: trocar o adiamento por um
    cancelamento deixa este teste vermelho.

    E o motivo não é estilo. `motivo_para_pular_joao` lê job `cancelled` como "o lead
    respondeu no meio" e por isso NÃO deixa a matrícula segurar o cooldown: o card
    voltaria a ser elegível na varredura seguinte, seria rematriculado do toque 1,
    estouraria o teto de novo e seria cancelado de novo. Laço.
    """
    fake = _FakeSupabase()
    S.adiar_job_para_amanha("job-1", fake, now=NOW)

    payload = fake.updates[0][1]
    assert set(payload) == {"fire_at"}
    assert "status" not in payload and "cancel_reason" not in payload
    assert _cancelados(fake) == {}


def test_adiar_engole_a_falha_de_escrita():
    """Quem chama está no meio de um tick de envio: propagar derrubaria os jobs
    seguintes da mesma passagem. O job segue `pending` e volta no próximo tick."""
    fake = _FakeSupabase(tabelas_quebradas={"follow_up_jobs"})
    S.adiar_job_para_amanha("job-1", fake, now=NOW)         # não levanta


# ── O ORÇAMENTO NA MATRÍCULA ─────────────────────────────────────────────────
def _com_orcamento(teto_diario=None, disparados=0, rpc_rows=None):
    """Um dublê com o teto gravado na tela e N templates já disparados hoje."""
    linhas: dict = {"follow_up_jobs": [
        _job_disparado(hora_utc=NOW, lead=f"ja-{n}") for n in range(disparados)]}
    if teto_diario is not None:
        linhas["followup_joao_ajustes"] = [
            {"chave": "teto_diario_disparos", "valor": teto_diario}]
    return _FakeSupabase(rows=linhas, rpc_rows=rpc_rows or [])


def _rpc_por_cadencia(quantos=990):
    """Candidatos DIFERENTES para cada (funil, etapa) que a varredura perguntar.

    O dublê padrão devolve a MESMA lista de leads para todas as esteiras. Com isso,
    qualquer asserção que conte `{lead_id}` num set fica cega para o gasto DUPLICADO
    do orçamento entre cadências: a segunda esteira rematricula os mesmos leads da
    primeira e o set não cresce. Medido em 30/09/2026 — apagar `saldo -= matriculados`
    (a linha que reparte o teto entre as seis esteiras) não quebrava um único dos 1.017
    testes do motor.
    """
    def _linhas(_nome, args):
        marca = f"{args['p_pipeline_id']}-{args['p_stage_key']}"
        return [_linha_rpc(n, lead=f"lead-{marca}-{n}", deal=f"deal-{marca}-{n}")
                for n in range(1, quantos + 1)]
    return _linhas


def test_o_orcamento_esgotado_zera_a_matricula_do_dia():
    """"Para de matricular quando o saldo acabou" (spec §4). O toque 1 sai
    praticamente na hora, então matricular N cards gasta N do orçamento.

    E a parada é ANTES da RPC: um card que não entrou hoje continua parado na etapa e
    será varrido amanhã, com a régua inteira começando do zero. Matricular e só depois
    segurar o envio construiria fila que nunca drena — o toque do dia 15 chegaria no
    dia 40, corrompendo a cadência em silêncio.
    """
    fake = _com_orcamento(teto_diario=2, disparados=2,
                          rpc_rows=[_linha_rpc(n) for n in range(1, 6)])
    assert _rodar(fake, _ligada("novo")) == 0
    assert fake.rpcs == [], "nem chega a perguntar ao banco quem seria elegível"
    assert fake.inserts == []


def test_o_orcamento_parcial_corta_no_saldo_e_nao_no_teto_por_passagem():
    """Os DOIS tetos coexistem, e aqui é o do DIA que morde: sobrou 1 de saldo, a RPC
    devolve 5 cards e o teto por passagem (20) deixaria os 5 passarem."""
    fake = _com_orcamento(teto_diario=3, disparados=2,
                          rpc_rows=[_linha_rpc(n) for n in range(1, 6)])
    _rodar(fake, _ligada("novo"))

    leads = {j["lead_id"] for j in _jobs_criados(fake)}
    assert len(leads) == 1


def test_o_orcamento_e_UM_so_repartido_entre_as_cadencias():
    """O saldo é do MOTOR e não da cadência: o que o funil Atacado gastar falta para o
    Private Label. Somar 5 esteiras × 100 seria 500 templates/dia num teto de 100."""
    # Candidatos DISTINTOS por funil (ver `_rpc_por_cadencia`): com a lista repetida
    # do dublê padrão, o Private Label rematricularia os MESMOS leads do Atacado e o
    # set não cresceria — o teste passaria mesmo sem o motor repartir nada.
    fake = _com_orcamento(teto_diario=2, rpc_rows=_rpc_por_cadencia(quantos=5))
    _rodar(fake, _ligada("novo"))          # liga nos DOIS funis-irmãos

    leads = {j["lead_id"] for j in _jobs_criados(fake)}
    assert len(leads) == 2, "dois cards no total, não dois por funil"


def test_a_contagem_do_orcamento_e_UMA_por_passagem():
    """"UMA contagem por tick, nunca uma por job" — nem uma por cadência. `_ligada`
    liga a mesma cadência nos dois funis-irmãos, e mesmo assim a conta sai uma vez."""
    fake = _com_orcamento(rpc_rows=[])
    _rodar(fake, _ligada("novo"))

    ajustes = [f for nome, f in fake.selects if nome == "followup_joao_ajustes"]
    assert len(ajustes) == 1
    contagens = [f for f in _filtros_do_select(fake)
                 if any(op == "gte" for op, _c, _v in f)]
    assert len(contagens) == 1


def test_cadencia_desligada_nao_paga_nem_a_conta_do_orcamento():
    """"Cadência desligada não varre NADA — nem chega a perguntar ao banco." O
    orçamento é preguiçoso pelo mesmo motivo: 30s de tick × 2 consultas para nada."""
    fake = _com_orcamento(rpc_rows=[_linha_rpc()])
    assert _rodar(fake, {}) == 0
    assert fake.selects == []
    assert fake.rpcs == []


def test_os_dois_tetos_sao_coisas_diferentes_e_ambos_existem():
    """O teto POR PASSAGEM protege contra varrer a base inteira numa consulta; o do
    DIA limita volume. Remover um em nome do outro é o defeito que esta dupla de
    asserções trava.

    Aqui o saldo do dia é folgado (100) e quem corta é o teto por passagem (2), com a
    RPC devolvendo 5 — o espelho exato de
    `test_o_orcamento_parcial_corta_no_saldo_e_nao_no_teto_por_passagem`.
    """
    assert S.JOAO_TETO_PADRAO == 20
    assert S.AJUSTES_PADRAO["teto_diario_disparos"] == 100

    fake = _com_orcamento(rpc_rows=[_linha_rpc(n) for n in range(1, 6)])
    _rodar(fake, _ligada("novo"), teto=2)

    por_funil: dict[str, set] = {}
    for job in _jobs_criados(fake):
        por_funil.setdefault(job["metadata"]["funil"], set()).add(job["lead_id"])
    assert por_funil == {"atacado": {"lead-1", "lead-2"},
                         "private_label": {"lead-1", "lead-2"}}, \
        "o teto por passagem é POR (funil, cadência) — e não gastou o saldo do dia"


# ═══════════════════════════════════════════════════════════════════════════════
# O ORÇAMENTO DA MATRÍCULA conta o que está COMPROMETIDO, não o que já saiu
# ═══════════════════════════════════════════════════════════════════════════════
# Avaria medida em 29/09/2026, simulando ligar as esteiras de prospecção.
#
# `disparos_de_hoje` conta `status='sent'`. A janela comercial é 09h-16h. Ligar a
# esteira às 03h significa que NADA foi enviado hoje — então, a cada tick de 30s, o
# agendador via saldo CHEIO e matriculava mais um lote. Em ~11 minutos os ~1.100
# cards elegíveis estariam matriculados, todos com o toque 1 às 09:00, contra um teto
# declarado de 50/dia.
#
# O teto de ENVIO segurava o estrago (50 sairiam), mas os outros 1.050 ficariam numa
# fila adiada um dia por vez, com os toques 2 e 3 vencendo enquanto o 1 ainda não
# saiu — exatamente a "fila que nunca drena" que o comentário de
# `_varrer_cadencia_joao` diz existir para impedir.
def _job_agendado(job_type="joao_novo", *, fire_at, lead="lead-agendado",
                  status="pending", acao=None):
    """Job JÁ AGENDADO para hoje e ainda NÃO enviado — o que a contagem antiga não via."""
    return {
        "id": f"agendado-{fire_at.isoformat()}-{lead}",
        "lead_id": lead,
        "job_type": job_type,
        "status": status,
        "sequence": 1,
        "sent_at": None,
        "fire_at": fire_at.isoformat(),
        "created_at": fire_at.isoformat(),
        "metadata": {"acao": acao} if acao else {},
    }


def test_orcamento_conta_job_agendado_para_hoje_que_ainda_nao_saiu():
    """A REPRODUÇÃO da avaria: 3 toques já agendados para hoje, zero enviados."""
    fake = _FakeSupabase(rows={"follow_up_jobs": [
        _job_agendado(fire_at=NOW, lead="a"),
        _job_agendado(fire_at=NOW, lead="b"),
        _job_agendado(fire_at=NOW, lead="c"),
    ]})
    assert S.disparos_comprometidos(fake, now=NOW) == 3


def test_orcamento_conta_o_que_saiu_junto_com_o_que_esta_agendado():
    fake = _FakeSupabase(rows={"follow_up_jobs": [
        _job_disparado(hora_utc=NOW, lead="ja-saiu"),
        _job_agendado(fire_at=NOW, lead="ainda-nao"),
    ]})
    assert S.disparos_comprometidos(fake, now=NOW) == 2


def test_o_move_nao_gasta_orcamento_de_matricula_tambem():
    """Mesma regra da contagem de envio: a unidade é TEMPLATE, e o move não manda um."""
    fake = _FakeSupabase(rows={"follow_up_jobs": [
        _job_agendado(fire_at=NOW, lead="a"),
        _job_agendado(fire_at=NOW, lead="b", acao="mover_etapa"),
    ]})
    assert S.disparos_comprometidos(fake, now=NOW) == 1


def test_abertura_nova_agendada_para_hoje_nao_gasta_orcamento_de_matricula():
    """H113 (11/12/2026): "abertura de repasse nao conta como follow-up". A abertura nova
    já agendada para hoje não tira vaga das cadências; o toque agendado continua contando."""
    abertura = _job_agendado("handoff_rescue", fire_at=NOW, lead="abertura")
    abertura["metadata"] = {"abertura": S.ABERTURA_NOVA}
    fake = _FakeSupabase(rows={"follow_up_jobs": [
        _job_agendado(fire_at=NOW, lead="toque"), abertura]})
    assert S.disparos_comprometidos(fake, now=NOW) == 1


def test_o_orcamento_pergunta_por_fire_at_e_nao_por_sent_at():
    """É o recorte que distingue as duas contagens, e o que conserta a avaria."""
    fake = _FakeSupabase(rows={"follow_up_jobs": []})
    S.disparos_comprometidos(fake, now=NOW)
    filtros = _filtros_do_select(fake)[0]
    colunas = {coluna for op, coluna, _ in filtros if op in ("gte", "lt")}
    assert colunas == {"fire_at"}, filtros


def test_orcamento_ilegivel_e_fail_closed():
    fake = _FakeSupabase(tabelas_quebradas={"follow_up_jobs"})
    assert S.disparos_comprometidos(fake, now=NOW) == S.DISPAROS_ILEGIVEIS


def test_o_agendador_decide_pelo_que_esta_NA_FILA_e_nao_pelo_que_ja_saiu():
    """A AVARIA, pelo comportamento do AGENDADOR — este teste prende a FIAÇÃO.

    Cenário real de 29/09/2026: ligar a esteira às 03h. A janela comercial é 09h-16h,
    então ZERO templates saíram hoje, mas o tick anterior já deixou toques agendados
    para as 09h. Medindo por `sent_at` o saldo voltaria CHEIO a cada tick de 30s, e a
    base inteira seria matriculada de madrugada.

    Os dois contadores são forçados a discordar: "já saiu" diz 0 (saldo cheio) e "está
    comprometido" diz 99 (estourado). O agendador TEM de obedecer ao segundo. O dublê
    de Supabase não filtra por status, então é aqui — e não no dublê — que a diferença
    entre as duas contagens pode ser observada.
    """
    fake = _FakeSupabase(
        rows={"follow_up_jobs": [],
              "followup_joao_ajustes": [
                  {"chave": "teto_diario_disparos", "valor": 2}]},
        rpc_rows=[_linha_rpc(n) for n in range(1, 6)],
    )
    with patch.object(S, "disparos_de_hoje", return_value=0),          patch.object(S, "disparos_comprometidos", return_value=99):
        criados = _rodar(fake, _ligada("novo"))

    assert criados == 0, (
        "matriculou com a fila do dia cheia — o agendador voltou a decidir por sent_at"
    )
    assert fake.rpcs == [], "nem deveria perguntar quem é elegível"
    assert fake.inserts == []


# ═══════════════════════════════════════════════════════════════════════════════
# A JANELA DE CANDIDATOS NÃO É O TETO DE MATRÍCULA
# ═══════════════════════════════════════════════════════════════════════════════
# Avaria medida em produção em 30/09/2026, com as esteiras já ligadas: o código
# mandava `p_limit=teto`. A RPC ordena por silêncio mais antigo, então devolvia
# sempre os MESMOS 20 — e assim que eles eram matriculados, `motivo_para_pular_joao`
# passava a pular todos (`cadencia_em_andamento`). Como a matrícula não move o card
# nem muda o `last_message_at`, eles seguiam sendo os 20 mais antigos. A varredura
# devolvia 20, pulava 20 e matriculava ZERO, para sempre, sem erro e sem alerta.
#
# 88 cards entraram no primeiro tick e a varredura não avançou mais nenhum.
def test_a_janela_da_rpc_e_muito_maior_que_o_teto_por_passagem():
    """Se as duas voltarem a ser o mesmo número, a fome volta.

    Quem limita VOLUME é o corte em Python (teto por passagem + orçamento do dia). A
    janela só precisa ser larga o bastante para que os pulos permanentes não escondam
    quem ainda não entrou.
    """
    assert S.JOAO_JANELA_CANDIDATOS >= 50 * S.JOAO_TETO_PADRAO, (
        f"janela {S.JOAO_JANELA_CANDIDATOS} perto demais do teto {S.JOAO_TETO_PADRAO}"
    )


def test_a_varredura_pede_a_JANELA_e_nao_o_teto():
    """O argumento que vai para o banco é o que estava errado — é ele que o teste prende."""
    fake = _com_orcamento(teto_diario=150, rpc_rows=[])
    _rodar(fake, _ligada("novo"))

    assert fake.rpcs, "não chegou a consultar a RPC"
    _, args = fake.rpcs[0]
    assert args["p_limit"] == S.JOAO_JANELA_CANDIDATOS, args
    assert args["p_limit"] != S.JOAO_TETO_PADRAO, (
        "p_limit voltou a ser o teto — a varredura vai travar nos mesmos cards"
    )


def test_o_teto_por_passagem_continua_cortando_mesmo_com_a_janela_larga():
    """A janela larga NÃO pode virar avalanche: o corte em Python é quem segura."""
    fake = _com_orcamento(teto_diario=150,
                          rpc_rows=[_linha_rpc(n) for n in range(1, 61)])
    _rodar(fake, _ligada("novo"))

    matriculas = {
        (linha.get("metadata") or {}).get("matricula_id")
        for _tabela, linhas in fake.inserts for linha in linhas
    }
    # DOIS funis: `_ligada("novo")` liga a cadência em Atacado E Private Label, e o
    # teto é POR PASSAGEM de cada par (funil, cadência) — não um teto global.
    esperado = 2 * S.JOAO_TETO_PADRAO
    assert len(matriculas) == esperado, (
        f"{len(matriculas)} matrículas com 60 candidatos por funil — o teto por "
        f"passagem ({S.JOAO_TETO_PADRAO} x 2 funis) deixou de cortar"
    )


# ── O teto da TELA contra a base inteira (verificação de 30/09/2026) ──────────
# Alargar a janela de candidatos (`JOAO_JANELA_CANDIDATOS`) tirou a fome — e, com ela,
# tirou o limite ACIDENTAL que a fome impunha. Medido em produção no mesmo dia: 990
# cards ficam elegíveis no instante em que a janela abre. A partir daqui a ÚNICA coisa
# entre esses 990 e uma avalanche é o teto diário que o dono digita na tela.
#
# Os testes acima provam o teto em pequena escala (saldo 1, 2, 3). Estes dois provam
# na escala real, que é a pergunta que importa depois da correção da janela.

def _ligadas(*codigos: str) -> dict:
    """Várias cadências ligadas de uma vez, no formato funil-primeiro.

    `_ligada` devolve `{funil: {codigo: {...}}}` para UM código; juntar três exige
    mesclar por funil, e não `dict.update` no topo — senão o último código apagaria
    os anteriores do mesmo funil e o teste rodaria com uma esteira só.
    """
    juntos: dict[str, dict] = {}
    for codigo in codigos:
        for funil, cadencias in _ligada(codigo).items():
            juntos.setdefault(funil, {}).update(cadencias)
    return juntos


AS_SEIS_DE_PROSPECCAO = ("novo", "em_conversa", "proposta")


def test_o_teto_da_tela_segura_a_base_inteira_numa_passagem():
    """990 elegíveis, teto da tela em 150: entram 150. Nem 151, nem os 990.

    O teto por passagem é posto em 10.000 de propósito — ele não pode ser quem segura
    aqui. Quem tem de morder é o número que o dono digitou na tela.
    """
    fake = _com_orcamento(teto_diario=150, rpc_rows=_rpc_por_cadencia())
    _rodar(fake, _ligadas(*AS_SEIS_DE_PROSPECCAO), teto=10_000)

    matriculas = {j["lead_id"] for j in _so_toques(_jobs_criados(fake))}
    assert len(matriculas) == 150, (
        f"{len(matriculas)} matrículas com teto de 150 — o teto da tela não segurou a "
        f"base inteira"
    )


def test_o_teto_da_tela_segura_o_DIA_inteiro_e_nao_so_um_tick():
    """O tick roda a cada 30s. O teto é do DIA, não da passagem.

    Este é o modo de falha que o teto existe para impedir e que o teto por passagem
    nunca impediu: 20 cards por esteira por tick, a cada 30s, são ~2.400 matrículas por
    hora por esteira. Somem-se seis esteiras e a base de 990 sai inteira em minutos —
    o incidente de 16/09/2026 (888 mensagens em 6 minutos) com outro nome.

    Cada volta reconstrói o dublê com o acumulado do dia, que é o que
    `disparos_comprometidos` leria do banco no tick seguinte.
    """
    acumulado = 0
    por_tick = []
    for _ in range(20):
        fake = _com_orcamento(teto_diario=150, disparados=acumulado,
                              rpc_rows=_rpc_por_cadencia())
        _rodar(fake, _ligadas(*AS_SEIS_DE_PROSPECCAO))   # teto por passagem REAL (20)
        novos = len({j["lead_id"] for j in _so_toques(_jobs_criados(fake))})
        acumulado += novos
        por_tick.append(novos)
        assert acumulado <= 150, (
            f"o dia estourou o teto: {acumulado} matrículas depois dos ticks {por_tick}"
        )

    assert acumulado == 150, (
        f"o dia parou em {acumulado} de 150 (ticks: {por_tick}) — com 990 elegíveis o "
        f"teto tem de ser consumido por inteiro, senão a esteira anda devagar demais"
    )
    assert por_tick[-1] == 0, "depois de estourar o teto, o tick tem de matricular ZERO"
