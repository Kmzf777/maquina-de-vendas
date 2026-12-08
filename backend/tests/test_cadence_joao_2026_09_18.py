# backend/tests/test_cadence_joao_2026_09_18.py
"""Contrato das cadências de follow-up do vendedor João, por FUNIL.

`app/follow_up/cadence_joao.py` é config-as-code, no mesmo molde de
`follow_up/cadence.py` (a cadência da ValerIA): dataclass congelada + tupla de
toques, função pura, zero I/O. A diferença que justifica um módulo novo é uma só:
o lead do João está em SILÊNCIO por definição — a janela de 24h da Meta está
fechada — então o toque não é texto de LLM, é **template aprovado**. Por isso o
`Touch` daqui carrega `template_name` onde o da ValerIA carrega `objective_prompt`.

Reescrito em 21/09/2026 (spec
`docs/superpowers/specs/2026-09-21-followup-funil-por-funil-design.md`) para
funil-primeiro: o eixo deixou de ser a cadência (com duas "linhas" genéricas dentro)
e passou a ser o FUNIL (`Funil{codigo, rotulo, pipeline_id, cadencias}`) — cada
cadência mora dentro de UM funil, identificado pelo par `(funil, codigo)`.

Reformulado em 23/09/2026 (spec
`docs/superpowers/specs/2026-09-23-esteiras-joao-v2-design.md`): as cadências de
PROSPECÇÃO (Atacado e Private Label) passaram de duas para TRÊS, mais curtas, com
uma saída explícita para o lead que nunca responde. As duas cadências dos funis de
REPOSIÇÃO não foram tocadas — os números delas continuam sendo os da ata de
10/09/2026, e é por isso que este arquivo ainda cita a ata em metade dos casos.

O que este arquivo trava:

  1. os números: os da ata de 10/09/2026 na Reposição, os da decisão de 23/09/2026
     na prospecção — nunca os da memória de quem editar;
  2. os nomes de template são os REAIS, cruzados contra
     `scripts/create_templates_esteiras_joao.py` — o script que os submeteu à Meta
     e que sobreviveu ao rollback do caminho do builder. Nome de template inventado
     é envio que morre em runtime, no meio da cadência, sem ninguém olhando;
  3. o banco SOBREPÕE o código, e vazio vale o código (requisito da ata 33:28,
     "45 dias, mas opção do João editar o número de dias"), sem nunca conseguir
     ADICIONAR ou REMOVER toque — isso continua sendo mudança de código;
  4. as duas regras de resposta da ata: "ainda tenho estoque" adia 60 dias SEM
     recomeçar a contagem (41:40) e o botão de saída é opt-out real;
  5. (21/09) cada par (funil, cadência) é único — a mesma string de cadência
     ("novo", "reposicao", ...) nunca aponta para dois pipelines diferentes; e o
     rótulo do gatilho de "Em atenção" é sempre "Cliente Ativo", nunca "Em atenção"
     (a armadilha nomeada na spec §2);
  6. (23/09) que os 16 templates de prospecção continuem DESCONECTADOS. É o teste
     mais contraintuitivo deste arquivo: ele exige que toques com template aprovado
     na Meta apontem para `None`. É decisão do dono do funil (spec 23/09 §2) — os
     textos passam a ser preenchidos pela tela, sem deploy — e o teste existe
     justamente para que a próxima pessoa não "conserte" o que não está quebrado.

ALINHADO EM 05/12/2026 à régua nova (decisões A3, A4, P4, D5, N43, K1, E21 — sessão
S3b; especificação em `tests/test_s3b_*.py`). O que mudou nos itens acima:

  · item 1: Novo 0/2/4, Em conversa 0/3/7, Proposta 0/3/7 — sempre 3 toques, e o 3º
    (a despedida) só existe com a chave `terceiro_toque` ligada (P4). Reposição do
    Atacado: 45/75/105 dias do ÚLTIMO PEDIDO (A4). A do Private Label segue declarada
    como era, mas com `bloqueio` (não liga). O pós-kit virou cadência do funil novo
    "João - Degustação" (K1/N43): são SEIS funis e SEIS job types;
  · item 2: a fonte dos nomes de template novos é `follow_up/templates_joao.CATALOGO`;
    o script de 13/09 continua sendo a fonte só dos 4 do Private Label;
  · item 6: REVOGADO. Os toques da prospecção voltaram a nascer com template; os 16
    antigos (e os 4 `joao_reposicao_atacado_t*`) seguem desconectados, agora porque
    foram substituídos;
  · os CHECKs de pares, toques e ajustes foram redefinidos por
    `20261205_s3b_cadencia.sql`: os cruzamentos código × banco leem esse arquivo.

A suíte não tem banco: sobre a migration o único guarda-rail possível é o TEXTO do
arquivo — mesmo padrão de `test_sql_apaga_esteiras_joao_2026_09_18.py`.
"""
import ast
import importlib.util
import re
from dataclasses import FrozenInstanceError
from datetime import timedelta
from pathlib import Path

import pytest

from app.follow_up import cadence_joao as cj

RAIZ = Path(__file__).resolve().parents[2]
SQL_PATH = RAIZ / "supabase" / "migrations" / "20260918_followup_joao_config.sql"
# Os dois SQL de 26/09/2026. A migration dos ajustes globais é INDEPENDENTE da de
# 18/09 (nenhuma referência nas duas direções); o backfill não é migration nenhuma —
# é correção pontual de DADO, descartável depois de aplicada uma única vez.
SQL_AJUSTES = RAIZ / "supabase" / "migrations" / "20260926_followup_joao_ajustes.sql"
# A migração de 05/12/2026 (S3b) REDEFINE os CHECKs de pares (funil, cadência) e de teto
# de toques: os cruzamentos código × banco leem ESTA, não mais a de 18/09.
SQL_S3B = RAIZ / "supabase" / "migrations" / "20261205_s3b_cadencia.sql"
SQL_BACKFILL = RAIZ / "scripts" / "backfill_reposicao_ja_chamado.sql"
SCRIPT_TEMPLATES = RAIZ / "scripts" / "create_templates_esteiras_joao.py"
MIGRATION_FUNIS = RAIZ / "supabase" / "migrations" / "20260910_contrato_etapas_joao.sql"
MODULO = RAIZ / "backend" / "app" / "follow_up" / "cadence_joao.py"
CADENCE_VALERIA = RAIZ / "backend" / "app" / "follow_up" / "cadence.py"


def _campos_de_dataclass(caminho: Path, nome_classe: str) -> set:
    """Os campos de uma dataclass, lidos do TEXTO via AST — sem importar o módulo.

    `app.follow_up.cadence` (a cadência da ValerIA) importa `app.follow_up.service`,
    que ainda referencia os símbolos antigos deste módulo (`CADENCIAS`, `CODIGOS`,
    `LINHAS`) enquanto o Lote 2 (scheduler/service/api) não fizer o rename
    linha→funil — território de outra task, não deste arquivo. Ler os campos por
    AST mantém o teste fiel ao contrato REAL do arquivo, sem herdar uma quebra de
    import que não é dele.
    """
    arvore = ast.parse(caminho.read_text(encoding="utf-8"))
    for no in ast.walk(arvore):
        if isinstance(no, ast.ClassDef) and no.name == nome_classe:
            return {
                alvo.target.id
                for alvo in no.body
                if isinstance(alvo, ast.AnnAssign) and isinstance(alvo.target, ast.Name)
            }
    raise AssertionError(f"classe {nome_classe} não encontrada em {caminho}")

# ── Os números da ata (spec 18/09 §4). Ver o timestamp ao lado de cada um. ──────
#
# offsets em DIAS, contados a partir da MATRÍCULA (o instante em que o gatilho
# disparou), nunca do toque anterior — é assim que `cadence.py` conta e é o que a
# tela vai editar. Indexado por CÓDIGO da cadência: os dois funis-irmãos de cada
# par (Atacado/Private Label, Reposição Atacado/Reposição Private Label) usam os
# mesmos offsets — só o template muda.
OFFSETS = {
    # ── Prospecção: spec 2026-09-23 §1 (a tabela da reunião de 23/09). ──────────
    # Novo: 3 toques, dias 0/2/4 (era 1 toque só).
    "novo": [0, 2, 4],
    # Em conversa: régua de 05/12/2026 (A3/P4) — 3 toques, dias 0/3/7 (eram 4: 0/2/4/9).
    "em_conversa": [0, 3, 7],
    # Proposta Enviada: régua de 05/12/2026 (A3/P4) — 3 toques, dias 0/3/7 (eram 4: 0/1/4/8).
    "proposta": [0, 3, 7],
    # ── Reposição do PRIVATE LABEL: declarada como na ata de 10/09/2026 (e bloqueada
    # pela A4). A do Atacado mudou — ver `OFFSETS_POR_PAR`. ─────────────────────
    # 34:24 "o dia 45 ele vai receber uma mensagem... de 15 em 15".
    "reposicao": [0, 15, 30, 45],
    # 38:08/41:12 "uma mensagem a cada três dias até ele falar que não quer mais".
    "em_atencao": [3],
    # Pós-kit (N43, 05/12/2026): dias 14, 18 e 26 da VENDA = gatilho 14 + 0/4/12.
    "kit": [0, 4, 12],
}

# Desde 05/12/2026 os funis-irmãos de Reposição NÃO têm mais os mesmos offsets
# (decisão A4): o Atacado lembra em 3 toques, 0/30/60 dias depois do 1º; o Private Label
# segue declarado como era. O par vence o código. Régua de 08/12/2026 (H56/H64): o 1º
# toque do Atacado é no ciclo do cliente + 10 (declarado: 42 + 10 = 52).
OFFSETS_POR_PAR = {
    ("reposicao_atacado", "reposicao"): [0, 30, 60],
}


def _offsets(funil_codigo: str, codigo: str) -> list:
    return OFFSETS_POR_PAR.get((funil_codigo, codigo), OFFSETS[codigo])


GATILHO_DIAS = {
    "novo": 2,          # 23/09 §1 (e 01:07:10, "é de dois dias")
    "em_conversa": 2,   # 23/09 §1
    "proposta": 1,      # 23/09 §1 — "24h depois" da proposta
    "reposicao": 45,    # 26:35, 33:28, 34:24
    "em_atencao": 90,   # 38:08, 41:12
    "kit": 14,          # N43 (05/12/2026): dia 14 depois da VENDA do kit
}

# Régua de 08/12/2026 (H56/H64): a Reposição do ATACADO declara 52 (ciclo 42 do atacado + 10,
# o cliente de 1 pedido); a de cada cliente sai do ciclo dele. A do Private Label segue 45.
GATILHO_DIAS_POR_PAR = {
    ("reposicao_atacado", "reposicao"): 52,
}


def _gatilho(funil_codigo: str, codigo: str) -> int:
    return GATILHO_DIAS_POR_PAR.get((funil_codigo, codigo), GATILHO_DIAS[codigo])

# O SEGUNDO relógio do gatilho (spec 23/09 §5): dias sem NENHUMA conversa, em AND
# com o de etapa. 0 = filtro desligado, e é o que as duas de Reposição sempre
# fizeram — o relógio delas é mesmo o da etapa ("45 dias em Cliente Ativo").
GATILHO_SILENCIO_DIAS = {
    "novo": 2,
    "em_conversa": 2,
    "proposta": 0,      # a proposta recém-enviada É o momento em que houve conversa
    "reposicao": 0,
    "em_atencao": 0,
    "kit": 0,
}

# Para onde o card vai 24h depois do último toque, quando o lead nunca respondeu
# (spec 23/09 §3). As três de prospecção sempre moveram; `reposicao` passou a mover
# em 26/09/2026 (spec §1, "fim, sem ter ido para Proposta Enviada → Em atenção").
# Só `em_atencao` não move: ela não TERMINA (`repete_ultimo`), então não há "fim".
ETAPA_FINAL_KEY = {
    "novo": "em_atencao",
    "em_conversa": "em_atencao",
    "proposta": "em_atencao",
    "reposicao": "em_atencao",
    "em_atencao": None,
    "kit": "em_atencao",   # E21 (05/12/2026): sem resposta depois do dia 26
}

# O CONJUNTO de etapas em que cada esteira segue viva (spec 26/09 §3.1) — o campo
# CRU, com `()` significando "só a de entrada". É o default vazio que mantém as
# quatro cadências antigas com o comportamento de etapa única que sempre tiveram.
ETAPAS_VIVAS = {
    "novo": (),
    "em_conversa": (),
    "proposta": (),
    "reposicao": ("novo", "chamado_reposicao"),
    "em_atencao": (),
    "kit": (),
}

# O toque que MOVE o card depois de enviar (spec 26/09 §3.2), por código de
# cadência: {sequence: etapa de destino}. Só a Reposição tem um, e é o toque 1.
MOVE_POR_TOQUE = {
    "novo": {},
    "em_conversa": {},
    "proposta": {},
    "reposicao": {1: "chamado_reposicao"},
    "em_atencao": {},
    "kit": {},
}

GATILHO_STAGE_KEY = {
    "novo": "novo",
    "em_conversa": "respondeu",
    "proposta": "proposta_enviada",
    "reposicao": "novo",
    "em_atencao": "novo",
    "kit": "kit_enviado",   # K1: etapa "Kit enviado" do funil de Degustação
}

# NOVO (21/09): o rótulo hardcoded da etapa que o gatilho vigia. "Cliente Ativo" é a
# key `novo` do funil de Reposição (confirmado em
# `20260910_contrato_etapas_joao.sql:131`) — NUNCA "Em atenção", que é o nome de uma
# etapa DE VERDADE que a cadência "Em atenção" não vigia (spec §2, "Armadilha a
# evitar").
GATILHO_STAGE_ROTULO = {
    "novo": "Novo",
    "em_conversa": "Em conversa",
    "proposta": "Proposta Enviada",
    "reposicao": "Cliente Ativo",
    "em_atencao": "Cliente Ativo",
    "kit": "Kit enviado",
}

# Seis desde 05/12/2026: o `kit` virou cadência de tela, no funil de Degustação.
CODIGOS = ("novo", "em_conversa", "proposta", "reposicao", "em_atencao", "kit")

# As três cadências de prospecção — as que mudaram em 23/09/2026 e as únicas que
# movem card no fim. `PROSPECCAO` é o par (funil, código) de cada uma.
CODIGOS_PROSPECCAO = ("novo", "em_conversa", "proposta")
FUNIS_PROSPECCAO = ("atacado", "private_label")
# Os dois funis de Reposição — o par que a entrega de 26/09/2026 mexe.
FUNIS_REPOSICAO = ("reposicao_atacado", "reposicao_private_label")
PROSPECCAO = tuple(
    (f, c) for f in FUNIS_PROSPECCAO for c in CODIGOS_PROSPECCAO
)

# Os SEIS funis: os cinco do spec §1 e, desde 05/12/2026 (K1), "João - Degustação",
# acrescentado no fim. "recuperacao" não tem par válido em CODIGOS — cadência vazia,
# de propósito.
FUNIL_CODIGOS = (
    "atacado", "private_label", "reposicao_atacado", "reposicao_private_label",
    "recuperacao", "degustacao",
)

FUNIS_ATACADO = ("atacado", "reposicao_atacado")
FUNIS_PRIVATE_LABEL = ("private_label", "reposicao_private_label")

# UUIDs de produção dos funis do João, medidos em 10/09/2026. Ficam também em
# supabase/migrations/20260910_contrato_etapas_joao.sql — e o teste
# `test_os_uuids_de_funil_existem_na_migration_dos_funis` cruza os dois.
PIPELINES = {
    "atacado": "9706a14a-3d9a-413b-bceb-26838fc2cc45",
    "private_label": "24fb6ce8-6b7b-4612-970d-8debb8c041b7",
    "reposicao_atacado": "79e35e6b-01d1-482a-bdf0-64c733ff1ca4",
    "reposicao_private_label": "9c027143-72f6-42d6-861f-a494ba5bbb4f",
    "recuperacao": "fa94029b-d524-4550-919e-67233dfe3a94",
    # João - Degustação (K1, 04/12/2026). O funil é criado pela migração de OUTRA
    # sessão (`crm-s3a-degustacao`), que não está nesta branch — por isso ele fica de
    # fora do cruzamento com `20260910_contrato_etapas_joao.sql`.
    "degustacao": "28512569-84d4-4319-ac3d-d4eef6843027",
}
PIPELINES_FORA_DA_MIGRATION_DOS_FUNIS = ("degustacao",)

# Os pares (funil, cadência) que realmente existem — o equivalente novo de
# "(codigo, linha)" na suíte antiga. `recuperacao` não aparece: zero cadência.
PARES = (
    ("atacado", "novo"),
    ("atacado", "em_conversa"),
    ("atacado", "proposta"),
    ("private_label", "novo"),
    ("private_label", "em_conversa"),
    ("private_label", "proposta"),
    ("reposicao_atacado", "reposicao"),
    ("reposicao_atacado", "em_atencao"),
    ("reposicao_private_label", "reposicao"),
    ("reposicao_private_label", "em_atencao"),
    ("degustacao", "kit"),
)

PARES_REPOSICAO = tuple(p for p in PARES if p[0].startswith("reposicao_"))

# Quantas cadências cada funil tem. A assimetria é o desenho: só a prospecção ganhou
# a terceira cadência em 23/09 (spec §7, "o que NÃO muda").
CADENCIAS_POR_FUNIL = {
    "atacado": 3,
    "private_label": 3,
    "reposicao_atacado": 2,
    "reposicao_private_label": 2,
    "recuperacao": 0,
    "degustacao": 1,   # só o pós-kit (K1/N43, 05/12/2026)
}


@pytest.fixture(scope="module")
def script_templates():
    """O módulo de `scripts/create_templates_esteiras_joao.py`, importado do disco.

    Importar em vez de redigitar os 24 nomes é o ponto: um teste que repete a
    lista à mão passa a concordar consigo mesmo, não com a Meta.
    """
    assert SCRIPT_TEMPLATES.exists(), SCRIPT_TEMPLATES
    spec = importlib.util.spec_from_file_location("_tpl_joao", SCRIPT_TEMPLATES)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def nomes_reais(script_templates) -> set:
    return {t["name"] for t in script_templates.TEMPLATES}


@pytest.fixture(scope="module")
def botoes_por_template(script_templates) -> dict:
    mapa = {}
    for t in script_templates.TEMPLATES:
        mapa[t["name"]] = [
            b["text"]
            for c in t["components"] if c["type"] == "BUTTONS"
            for b in c["buttons"]
        ]
    return mapa


@pytest.fixture(scope="module")
def botoes_de_todos(botoes_por_template) -> dict:
    """Os botões de TODO template que o código declara: os do script de 13/09 e os do
    catálogo de 05/12/2026 (`templates_joao.CATALOGO`, a fonte dos templates novos).

    Só RESPOSTA RÁPIDA: botão de link abre uma URL, o lead não "responde" com ele.
    """
    from app.follow_up.templates_joao import BOTAO_RESPOSTA, CATALOGO
    mapa = dict(botoes_por_template)
    for nome, template in CATALOGO.items():
        mapa[nome] = [b.texto for b in template.botoes if b.tipo == BOTAO_RESPOSTA]
    return mapa


@pytest.fixture(scope="module")
def sql() -> str:
    assert SQL_PATH.exists(), f"migration não encontrada em {SQL_PATH}"
    return SQL_PATH.read_text(encoding="utf-8")


def _sem_comentarios(texto: str) -> str:
    """O SQL sem comentários `--`, linha a linha.

    Os cabeçalhos destes arquivos explicam o desenho em português e citam os mesmos
    termos que os testes de comando destrutivo procuram — um `in sql` cru leria a
    explicação como se fosse o comando. Mesma receita de
    `test_sql_cards_extraviados_2026_09_16.py`.
    """
    return "\n".join(linha.split("--", 1)[0] for linha in texto.splitlines())


@pytest.fixture(scope="module")
def sql_codigo(sql) -> str:
    return _sem_comentarios(sql)


@pytest.fixture(scope="module")
def sql_s3b_codigo() -> str:
    """O SQL EXECUTÁVEL da migração de 05/12/2026 (o bloco DESFAZER mora em comentário)."""
    assert SQL_S3B.exists(), f"migration não encontrada em {SQL_S3B}"
    return _sem_comentarios(SQL_S3B.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def check_de_toques(sql_s3b_codigo) -> str:
    """Só o corpo do CHECK `followup_joao_toque_dentro_da_cadencia` da migração de 05/12.

    Recortar o bloco importa: o mesmo arquivo tem `WHERE cadencia = 'kit' AND funil <> ...`
    nas travas, que um regex solto leria como se fosse o CHECK.
    """
    m = re.search(
        r"ADD CONSTRAINT followup_joao_toque_dentro_da_cadencia CHECK \((.*?)\n\s*\);",
        sql_s3b_codigo, re.S)
    assert m, "CHECK de teto de toques não encontrado em 20261205_s3b_cadencia.sql"
    return m.group(1)


@pytest.fixture(scope="module")
def sql_ajustes() -> str:
    assert SQL_AJUSTES.exists(), f"migration não encontrada em {SQL_AJUSTES}"
    return SQL_AJUSTES.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def sql_ajustes_codigo(sql_ajustes) -> str:
    return _sem_comentarios(sql_ajustes)


@pytest.fixture(scope="module")
def sql_backfill() -> str:
    assert SQL_BACKFILL.exists(), f"backfill não encontrado em {SQL_BACKFILL}"
    return SQL_BACKFILL.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def sql_backfill_codigo(sql_backfill) -> str:
    return _sem_comentarios(sql_backfill)


@pytest.fixture(autouse=True)
def _default_followup_claim_db():
    """Sobrescreve o autouse homônimo de `tests/conftest.py` SÓ NESTE ARQUIVO.

    O autouse de conftest.py faz `monkeypatch.setattr("app.follow_up.scheduler...")`,
    e a resolução de alvo por string do monkeypatch IMPORTA o módulo — que importa
    `app.follow_up.service`, que ainda importa `CADENCIAS`/`CODIGOS`/`LINHAS` do
    `cadence_joao` antigo (rename para funil-primeiro pendente até o Lote 2 —
    `service.py`/`scheduler.py` não são território desta task). Sem este override, TODO
    teste deste arquivo erraria no setup por uma cadeia de import alheia ao que ele
    testa — `cadence_joao.py` é puro, zero I/O, não precisa de Supabase mockado.
    Fixture de mesmo nome definida no módulo do teste tem prioridade sobre a de
    conftest.py (regra padrão do pytest); não é edição de conftest.py, é escopo local.
    """
    yield


@pytest.fixture(autouse=True)
def _stub_catalog():
    """Sobrescreve o autouse `_stub_catalog` de `tests/conftest.py` SÓ NESTE ARQUIVO.

    Mesma classe de problema do override acima, cadeia de import diferente:
    `monkeypatch.setattr("app.agent.orchestrator...")` importa `app.agent.orchestrator`
    → `app.agent.tools` → `app.follow_up.service` → os símbolos antigos de
    `cadence_joao`. Este módulo de teste não usa orchestrator/catálogo — o override
    só existe para não herdar uma quebra de import que é território do Lote 2.
    """
    yield


# ═══════════════════════════════════════════════════════════════════════════════
# 1. Os seis funis, os pares (funil, cadência), os números da ata
# ═══════════════════════════════════════════════════════════════════════════════
class TestOsCincoFunis:
    """Eram cinco até 04/12/2026; a decisão K1 criou o sexto, "João - Degustação"."""

    def test_existem_os_seis_e_so_eles(self):
        assert cj.FUNIL_CODIGOS == FUNIL_CODIGOS

    def test_funis_tem_exatamente_seis_entradas(self):
        assert len(cj.FUNIS) == 6

    def test_a_degustacao_e_o_funil_do_pos_kit(self):
        # K1/N43 (05/12/2026): o kit saiu dos funis de Reposição e é a ÚNICA cadência
        # do funil novo.
        assert [c.codigo for c in cj.funil("degustacao").cadencias] == ["kit"]
        assert cj.CADENCIAS_COMPLEMENTARES == {}

    @pytest.mark.parametrize("funil_codigo", FUNIL_CODIGOS)
    def test_cada_funil_aponta_para_o_pipeline_certo(self, funil_codigo):
        assert cj.funil(funil_codigo).pipeline_id == PIPELINES[funil_codigo]

    def test_os_uuids_de_funil_existem_na_migration_dos_funis(self):
        # Cruzamento com a ÚNICA outra fonte desses UUIDs dentro do repo. Um dígito
        # trocado aqui apontaria a cadência para um funil que não é do João, e o
        # erro só apareceria em produção, como "a esteira não pega ninguém".
        fonte = MIGRATION_FUNIS.read_text(encoding="utf-8")
        cruzados = {
            c: u for c, u in PIPELINES.items()
            if c not in PIPELINES_FORA_DA_MIGRATION_DOS_FUNIS
        }
        assert len(cruzados) == 5
        for uuid in set(cruzados.values()):
            assert uuid in fonte, uuid

    def test_recuperacao_tem_zero_cadencia(self):
        # Espaço reservado — decisão 3 do cabeçalho do módulo. Não é ausência de
        # dado, é o estado real: nenhum gatilho, nenhum toque definido ainda.
        assert cj.funil("recuperacao").cadencias == ()

    @pytest.mark.parametrize("funil_codigo", FUNIL_CODIGOS)
    def test_cada_funil_tem_a_quantidade_de_cadencias_do_desenho(self, funil_codigo):
        # 3 na prospecção (Novo, Em conversa, Proposta Enviada — spec 23/09 §1) e
        # 2 na Reposição, que não foi tocada.
        assert len(cj.funil(funil_codigo).cadencias) == \
            CADENCIAS_POR_FUNIL[funil_codigo]

    @pytest.mark.parametrize("funil_codigo", FUNIS_PROSPECCAO)
    def test_a_prospeccao_tem_as_tres_cadencias_na_ordem_do_funil(self, funil_codigo):
        # A ordem é a do funil (Novo → Em conversa → Proposta Enviada) e a tela
        # renderiza `funil.cadencias` inteiro, na ordem em que estão aqui.
        assert [c.codigo for c in cj.funil(funil_codigo).cadencias] == \
            list(CODIGOS_PROSPECCAO)

    @pytest.mark.parametrize("funil_codigo", ("reposicao_atacado",
                                               "reposicao_private_label"))
    def test_a_reposicao_nao_ganhou_a_cadencia_de_proposta(self, funil_codigo):
        # spec 23/09 §7: os funis de Reposição não mudam. Só Atacado e Private
        # Label ganharam a terceira cadência.
        assert cj.cadencia_do_funil(funil_codigo, "proposta") is None
        assert [c.codigo for c in cj.funil(funil_codigo).cadencias] == \
            ["reposicao", "em_atencao"]


class TestParesFunilCadencia:
    @pytest.mark.parametrize("funil_codigo,codigo", PARES)
    def test_o_par_existe(self, funil_codigo, codigo):
        assert cj.cadencia_do_funil(funil_codigo, codigo) is not None

    @pytest.mark.parametrize("funil_codigo,codigo", PARES)
    def test_o_prazo_do_gatilho_e_o_da_ata(self, funil_codigo, codigo):
        assert cj.cadencia_do_funil(funil_codigo, codigo).gatilho_dias == \
            _gatilho(funil_codigo, codigo)

    @pytest.mark.parametrize("funil_codigo,codigo", PARES)
    def test_a_contagem_de_toques_e_a_da_ata(self, funil_codigo, codigo):
        toques = cj.cadencia_do_funil(funil_codigo, codigo).touches
        assert len(toques) == len(_offsets(funil_codigo, codigo))

    @pytest.mark.parametrize("funil_codigo,codigo", PARES)
    def test_os_offsets_sao_os_da_ata(self, funil_codigo, codigo):
        toques = cj.cadencia_do_funil(funil_codigo, codigo).touches
        assert [t.offset for t in toques] == [
            timedelta(days=d) for d in _offsets(funil_codigo, codigo)
        ]

    @pytest.mark.parametrize("funil_codigo,codigo", PARES)
    def test_as_sequences_sao_1_ate_n_em_ordem(self, funil_codigo, codigo):
        toques = cj.cadencia_do_funil(funil_codigo, codigo).touches
        assert [t.sequence for t in toques] == list(range(1, len(toques) + 1))

    @pytest.mark.parametrize("funil_codigo,codigo", PARES)
    def test_gatilho_stage_key_e_o_da_ata(self, funil_codigo, codigo):
        assert cj.cadencia_do_funil(funil_codigo, codigo).gatilho_stage_key == \
            GATILHO_STAGE_KEY[codigo]

    # ── A armadilha nomeada na spec §2: "Em atenção" vigia "Cliente Ativo", NUNCA
    # o rótulo "Em atenção". ──────────────────────────────────────────────────
    @pytest.mark.parametrize("funil_codigo,codigo", PARES)
    def test_gatilho_stage_rotulo_e_o_hardcoded_no_codigo(self, funil_codigo, codigo):
        assert cj.cadencia_do_funil(funil_codigo, codigo).gatilho_stage_rotulo == \
            GATILHO_STAGE_ROTULO[codigo]

    @pytest.mark.parametrize("funil_codigo", ("reposicao_atacado",
                                               "reposicao_private_label"))
    def test_em_atencao_nunca_tem_rotulo_em_atencao(self, funil_codigo):
        rotulo = cj.cadencia_do_funil(funil_codigo, "em_atencao").gatilho_stage_rotulo
        assert rotulo == "Cliente Ativo"
        assert rotulo != "Em atenção"

    @pytest.mark.parametrize("funil_codigo", ("reposicao_atacado",
                                               "reposicao_private_label"))
    def test_reposicao_e_em_atencao_vigiam_a_mesma_etapa(self, funil_codigo):
        # "45 dias em Cliente Ativo" e "90 dias sem comprar" são medidos na MESMA
        # etapa (key `novo` do funil de Reposição = a coluna "Cliente Ativo").
        reposicao = cj.cadencia_do_funil(funil_codigo, "reposicao")
        em_atencao = cj.cadencia_do_funil(funil_codigo, "em_atencao")
        assert reposicao.gatilho_stage_key == em_atencao.gatilho_stage_key == "novo"
        assert reposicao.gatilho_stage_rotulo == em_atencao.gatilho_stage_rotulo == \
            "Cliente Ativo"

    def test_novo_vigia_a_etapa_novo_e_em_conversa_a_etapa_respondeu(self):
        # `respondeu` e não `em_conversa`: é a key que 20260910_contrato_etapas_joao
        # atribuiu à coluna "Em conversa" (e que `advance_deal_on_reply` já procura).
        for funil_codigo in FUNIS_PROSPECCAO:
            assert cj.cadencia_do_funil(funil_codigo, "novo").gatilho_stage_key == \
                "novo"
            assert cj.cadencia_do_funil(funil_codigo, "em_conversa").gatilho_stage_key \
                == "respondeu"

    @pytest.mark.parametrize("funil_codigo", FUNIS_PROSPECCAO)
    def test_proposta_vigia_a_etapa_proposta_enviada(self, funil_codigo):
        # A etapa para onde `quotes/router.py` já move o card sozinho quando a
        # proposta é criada no /orcamento, e que existe nos dois funis de
        # prospecção (20260910_contrato_etapas_joao.sql:123).
        cadencia = cj.cadencia_do_funil(funil_codigo, "proposta")
        assert cadencia.gatilho_stage_key == "proposta_enviada"
        assert cadencia.gatilho_stage_rotulo == "Proposta Enviada"
        assert cadencia.rotulo == "Proposta Enviada"

    def test_a_etapa_proposta_enviada_existe_na_migration_dos_funis(self):
        # Mesmo cruzamento dos UUIDs: uma key que não existe em `pipeline_stages`
        # faria a RPC do gatilho não achar card nenhum, em silêncio.
        fonte = MIGRATION_FUNIS.read_text(encoding="utf-8")
        assert "'proposta_enviada'" in fonte

    # ── O segundo relógio do gatilho (spec 23/09 §5) ──────────────────────────
    @pytest.mark.parametrize("funil_codigo,codigo", PARES)
    def test_o_gatilho_de_silencio_e_o_do_desenho(self, funil_codigo, codigo):
        assert cj.cadencia_do_funil(funil_codigo, codigo).gatilho_silencio_dias == \
            GATILHO_SILENCIO_DIAS[codigo]

    @pytest.mark.parametrize("funil_codigo,codigo", PARES_REPOSICAO)
    def test_reposicao_continua_sem_filtro_de_silencio(self, funil_codigo, codigo):
        # O default do campo novo foi escolhido para PRESERVAR o comportamento
        # destas duas: o relógio delas é o da etapa, não o da conversa. Um 2 aqui
        # mudaria silenciosamente quem a Reposição pega.
        assert cj.cadencia_do_funil(funil_codigo, codigo).gatilho_silencio_dias == 0

    def test_so_novo_e_em_conversa_exigem_silencio(self):
        com_silencio = {
            (f.codigo, c.codigo)
            for f in cj.FUNIS for c in f.cadencias if c.gatilho_silencio_dias
        }
        assert com_silencio == {
            (f, c) for f in FUNIS_PROSPECCAO for c in ("novo", "em_conversa")
        }

    # ── A saída para "Em atenção" (spec 23/09 §3) ─────────────────────────────
    @pytest.mark.parametrize("funil_codigo,codigo", PROSPECCAO)
    def test_as_tres_de_prospeccao_movem_o_card_para_em_atencao(
        self, funil_codigo, codigo,
    ):
        cadencia = cj.cadencia_do_funil(funil_codigo, codigo)
        assert cadencia.etapa_final_key == "em_atencao"
        assert cadencia.etapa_final_rotulo == "Em atenção"
        assert cadencia.dias_ate_mover == 1

    @pytest.mark.parametrize("funil_codigo", FUNIS_REPOSICAO)
    def test_a_reposicao_passou_a_mover_para_em_atencao_no_fim(self, funil_codigo):
        # Mudou em 26/09/2026: era `None` (a metade do desenho que 23/09 não tocou)
        # e virou "Em atenção", o mesmo destino das três de prospecção. Os PRAZOS
        # não mudaram junto — ver `test_os_prazos_da_reposicao_nao_foram_tocados`.
        cadencia = cj.cadencia_do_funil(funil_codigo, "reposicao")
        assert cadencia.etapa_final_key == "em_atencao"
        assert cadencia.etapa_final_rotulo == "Em atenção"
        assert cadencia.dias_ate_mover == 1

    @pytest.mark.parametrize("funil_codigo", FUNIS_REPOSICAO)
    def test_em_atencao_continua_sem_destino_final(self, funil_codigo):
        # A cadência que NÃO terminou de mudar, e o motivo é estrutural: ela
        # `repete_ultimo`, ou seja não tem fim declarado — "uma mensagem a cada três
        # dias até ele falar que não quer mais" (ata 38:08). Sem fim não há "para
        # onde ir depois do fim", e um destino aqui seria um job de mover agendado
        # para um dia que nunca chega.
        cadencia = cj.cadencia_do_funil(funil_codigo, "em_atencao")
        assert cadencia.repete_ultimo is True
        assert cadencia.etapa_final_key is None
        assert cadencia.etapa_final_rotulo is None

    @pytest.mark.parametrize("funil_codigo,codigo", PARES)
    def test_etapa_final_bate_com_a_tabela_do_desenho(self, funil_codigo, codigo):
        assert cj.cadencia_do_funil(funil_codigo, codigo).etapa_final_key == \
            ETAPA_FINAL_KEY[codigo]

    def test_a_etapa_de_destino_existe_na_migration_dos_funis(self):
        # "Em atenção" foi CRIADA em Atacado e Private Label pela migration de
        # 10/09 (linha 146, "CRIAR Em atencao onde falta"). Sem a etapa, o move
        # não teria para onde ir.
        fonte = MIGRATION_FUNIS.read_text(encoding="utf-8")
        assert "'em_atencao'" in fonte

    def test_etapa_final_nunca_e_a_etapa_que_a_propria_cadencia_vigia(self):
        # Mover o card para a etapa que a cadência vigia recolocaria o lead na fila
        # da própria esteira — laço.
        for f in cj.FUNIS:
            for cadencia in f.cadencias:
                if cadencia.etapa_final_key is None:
                    continue
                assert cadencia.etapa_final_key != cadencia.gatilho_stage_key

    def test_em_atencao_como_ETAPA_nao_se_confunde_com_em_atencao_como_CADENCIA(self):
        """A ambiguidade da decisão 5, agora convivendo DENTRO do mesmo funil.

        Até 25/09 a separação era geográfica e o teste podia exigi-la: quem tinha a
        CADÊNCIA `em_atencao` (os funis de Reposição) não tinha nenhuma etapa final
        `em_atencao`, e vice-versa. Em 26/09 a Reposição passou a mover para a ETAPA
        `em_atencao`, no MESMO funil onde mora a CADÊNCIA de mesmo nome — a
        separação por funil acabou, e fingir que ela continua seria o teste mentindo.

        O que continua verdade, e é o que importa de fato, é que as duas coisas
        nunca são a MESMA coisa dentro de uma cadência: nenhuma cadência tem como
        destino final a etapa que ela própria vigia, e a cadência `em_atencao` não
        tem destino final nenhum. A etapa `em_atencao` do funil de Reposição existe
        de verdade (criada por 20260910:151) e é para lá que a Reposição manda o
        card — a CADÊNCIA `em_atencao`, por sua vez, vigia `novo`/"Cliente Ativo".
        """
        for f in cj.FUNIS:
            for cadencia in f.cadencias:
                if cadencia.codigo == "em_atencao":
                    assert cadencia.etapa_final_key is None
                    assert cadencia.gatilho_stage_key == "novo"
                assert cadencia.etapa_final_key != cadencia.gatilho_stage_key

    def test_a_etapa_em_atencao_existe_nos_funis_de_reposicao(self):
        # O destino novo da Reposição. Sem esta etapa no funil, `_mover_card_joao`
        # registra e devolve False — a cadência termina e o card não anda, em
        # silêncio. Ela foi criada em Reposição Private Label pela migration de
        # 10/09 (linha 151) e já existia em Reposição Atacado (linha 119).
        fonte = MIGRATION_FUNIS.read_text(encoding="utf-8")
        assert "'em_atencao'" in fonte
        assert "repos_pl_id" in fonte  # o funil que ganhou a etapa no passo 5

    def test_atacado_e_reposicao_atacado_nao_compartilham_pipeline(self):
        # O bug de identidade que a mudança para funil-primeiro corrige (spec §1):
        # "atacado" não é mais uma string ambígua entre dois pipelines diferentes —
        # agora são dois FUNIS diferentes, cada um com seu próprio pipeline_id.
        assert cj.funil("atacado").pipeline_id != cj.funil("reposicao_atacado").pipeline_id


class TestATabelaDePrazosDaReuniao:
    """A tabela de prazos da prospecção, redigitada à mão e conferida célula a célula.

    Os números são os da RÉGUA DE 05/12/2026 (decisões A3 e P4): três toques em cada
    cadência, o terceiro (a despedida) atrás da chave `terceiro_toque`. Até 04/12 valia
    a tabela do spec 2026-09-23 §1 (Em conversa 0/2/4/9, Proposta 0/1/4/8).

    É de propósito que ela NÃO seja derivada de `OFFSETS`: este é o teste que existe
    para brigar com o código quando alguém mexer nos dias, e um teste que deriva do
    mesmo dicionário que o resto do arquivo usa concordaria com qualquer mudança.
    Cada linha é (funil, cadência, toque, dia desde a matrícula).
    """

    #  funil           cadência        toque  dia
    TABELA = [
        ("atacado",       "novo",        1,  0),
        ("atacado",       "novo",        2,  2),
        ("atacado",       "novo",        3,  4),
        ("atacado",       "em_conversa", 1,  0),
        ("atacado",       "em_conversa", 2,  3),
        ("atacado",       "em_conversa", 3,  7),
        ("atacado",       "proposta",    1,  0),
        ("atacado",       "proposta",    2,  3),
        ("atacado",       "proposta",    3,  7),
        ("private_label", "novo",        1,  0),
        ("private_label", "novo",        2,  2),
        ("private_label", "novo",        3,  4),
        ("private_label", "em_conversa", 1,  0),
        ("private_label", "em_conversa", 2,  3),
        ("private_label", "em_conversa", 3,  7),
        ("private_label", "proposta",    1,  0),
        ("private_label", "proposta",    2,  3),
        ("private_label", "proposta",    3,  7),
    ]

    @pytest.mark.parametrize("funil_codigo,codigo,toque,dia", TABELA)
    def test_o_toque_cai_no_dia_da_reuniao(self, funil_codigo, codigo, toque, dia):
        toques = cj.cadencia_do_funil(funil_codigo, codigo).touches
        assert toques[toque - 1].sequence == toque
        assert toques[toque - 1].offset == timedelta(days=dia)

    def test_a_tabela_cobre_TODOS_os_toques_da_prospeccao(self):
        # Sem isto, apagar um toque do código passaria despercebido: as linhas que
        # sobraram continuariam batendo.
        do_codigo = [
            (f.codigo, c.codigo, t.sequence)
            for f in cj.FUNIS if f.codigo in FUNIS_PROSPECCAO
            for c in f.cadencias
            for t in c.touches
        ]
        assert do_codigo == [(f, c, t) for f, c, t, _ in self.TABELA]

    @pytest.mark.parametrize("funil_codigo,codigo", PROSPECCAO)
    def test_o_card_se_move_24h_depois_do_ultimo_toque(self, funil_codigo, codigo):
        # O outro número da tabela: o dia em que o card vai para "Em atenção".
        # Régua de 05/12/2026 (A3/P4). Com os TRÊS toques (chave `terceiro_toque`
        # ligada): Novo termina no dia 4 e move no 5; Em conversa e Proposta terminam
        # no 7 e movem no 8.
        cadencia = cj.cadencia_do_funil(funil_codigo, codigo)
        dia_do_move = cadencia.touches[-1].offset.days + cadencia.dias_ate_mover
        assert dia_do_move == {"novo": 5, "em_conversa": 8, "proposta": 8}[codigo]
        # Com a chave DESLIGADA (o padrão), o último toque que existe é o 2º, e é dele
        # que o dia do move conta: Novo no 3, Em conversa e Proposta no 4.
        ligados = cj.toques_ligados(cadencia.touches, {})
        assert [t.sequence for t in ligados] == [1, 2]
        assert ligados[-1].offset.days + cadencia.dias_ate_mover == \
            {"novo": 3, "em_conversa": 4, "proposta": 4}[codigo]

    @pytest.mark.parametrize("funil_codigo,codigo", PROSPECCAO)
    def test_so_o_ultimo_toque_fica_atras_da_chave(self, funil_codigo, codigo):
        # P4 (05/12/2026): a despedida só existe com `terceiro_toque` ligado.
        toques = cj.cadencia_do_funil(funil_codigo, codigo).touches
        assert [t.chave for t in toques] == [None, None, cj.CHAVE_TERCEIRO_TOQUE]
        assert cj.toques_ligados(toques, {cj.CHAVE_TERCEIRO_TOQUE: 1}) == toques

    @pytest.mark.parametrize("funil_codigo,codigo", PROSPECCAO)
    def test_o_primeiro_toque_sai_no_disparo_do_gatilho(self, funil_codigo, codigo):
        # O gatilho já consumiu a espera (2 dias na etapa, ou 1 em Proposta), então
        # o toque 1 é sempre o dia 0 — um offset maior seria a espera contada duas
        # vezes.
        assert cj.cadencia_do_funil(funil_codigo, codigo).touches[0].offset == \
            timedelta(0)

    def test_atacado_e_private_label_tem_os_MESMOS_prazos(self):
        # "Idêntico nos dois funis" (spec §1). Continuam sendo objetos separados,
        # um por funil — mas os números são os mesmos.
        for codigo in CODIGOS_PROSPECCAO:
            a = cj.cadencia_do_funil("atacado", codigo)
            b = cj.cadencia_do_funil("private_label", codigo)
            assert [t.offset for t in a.touches] == [t.offset for t in b.touches]
            assert a.gatilho_dias == b.gatilho_dias
            assert a.gatilho_silencio_dias == b.gatilho_silencio_dias

    def test_os_prazos_da_reposicao_sao_os_da_a4(self):
        # Substitui `test_os_prazos_da_reposicao_nao_foram_tocados`: a decisão A4
        # (04/12/2026) TOCOU a Reposição do Atacado — 3 toques (0/30/60), pelo relógio da
        # VENDA. Régua de 08/12/2026 (H56/H64): o 1º toque é no ciclo do cliente + 10; o
        # declarado é o do cliente de 1 pedido (ciclo 42): 52, 82 e 112. A do Private Label e as
        # duas "Em atenção" seguem declaradas com os números da ata de 10/09, e as três
        # estão bloqueadas (nenhuma mensagem automática).
        esperado = {
            ("reposicao_atacado", "reposicao"): [0, 30, 60],
            ("reposicao_atacado", "em_atencao"): [3],
            ("reposicao_private_label", "reposicao"): [0, 15, 30, 45],
            ("reposicao_private_label", "em_atencao"): [3],
        }
        assert set(esperado) == set(PARES_REPOSICAO)
        for (funil_codigo, codigo), dias in esperado.items():
            cadencia = cj.cadencia_do_funil(funil_codigo, codigo)
            assert [t.offset.days for t in cadencia.touches] == dias
            eh_a_regua_viva = (funil_codigo, codigo) == ("reposicao_atacado", "reposicao")
            assert bool(cadencia.bloqueio) is (not eh_a_regua_viva)
            assert cadencia.gatilho_por_venda is eh_a_regua_viva
            assert cadencia.regua_por_ciclo is eh_a_regua_viva
        atacado = cj.cadencia_do_funil("reposicao_atacado", "reposicao")
        assert [atacado.gatilho_dias + t.offset.days for t in atacado.touches] == \
            [52, 82, 112]


class TestHelpersDeFunil:
    def test_funil_pelo_codigo(self):
        f = cj.funil("atacado")
        assert f is not None
        assert f.codigo == "atacado"
        assert f.rotulo == "João - Atacado"

    def test_funil_desconhecido_devolve_none(self):
        assert cj.funil("varejo") is None

    def test_cadencia_do_funil_par_invalido_devolve_none(self):
        # "atacado" existe, "reposicao" existe, mas o PAR não — Atacado não tem
        # cadência de Reposição.
        assert cj.cadencia_do_funil("atacado", "reposicao") is None

    def test_cadencia_do_funil_funil_inexistente_devolve_none(self):
        assert cj.cadencia_do_funil("varejo", "novo") is None

    def test_cadencia_do_funil_codigo_inexistente_devolve_none(self):
        assert cj.cadencia_do_funil("atacado", "inexistente") is None

    def test_recuperacao_nao_aceita_nenhum_par(self):
        for codigo in CODIGOS:
            assert cj.cadencia_do_funil("recuperacao", codigo) is None


class TestFormaDoDado:
    def test_touch_e_congelado(self):
        toque = cj.cadencia_do_funil("atacado", "novo").touches[0]
        with pytest.raises(FrozenInstanceError):
            toque.offset = timedelta(days=99)

    def test_cadencia_e_congelada(self):
        with pytest.raises(FrozenInstanceError):
            cj.cadencia_do_funil("atacado", "novo").gatilho_dias = 99

    def test_funil_e_congelado(self):
        with pytest.raises(FrozenInstanceError):
            cj.funil("atacado").rotulo = "outro nome"

    def test_os_toques_vivem_numa_tupla(self):
        # Mesma escolha de `cadence.py`: tupla, não lista — ninguém acrescenta toque
        # em runtime por acidente.
        assert isinstance(cj.cadencia_do_funil("atacado", "em_conversa").touches, tuple)

    def test_touch_carrega_template_name_e_nao_objective_prompt(self):
        campos_joao = set(cj.Touch.__dataclass_fields__)
        campos_valeria = _campos_de_dataclass(CADENCE_VALERIA, "Touch")
        assert "template_name" in campos_joao
        assert "objective_prompt" not in campos_joao
        assert "objective_prompt" in campos_valeria  # o contraste é o ponto


class TestTudoNasceDesligado:
    @pytest.mark.parametrize("funil_codigo,codigo", PARES)
    def test_nenhuma_cadencia_nasce_ativa(self, funil_codigo, codigo):
        # "Tudo nasce desligado". Medido em 16/09/2026: 888 cards ficam elegíveis
        # no instante em que uma liga.
        assert cj.cadencia_do_funil(funil_codigo, codigo).ativa is False

    def test_sem_override_a_cadencia_resolvida_continua_desligada(self):
        assert cj.resolver("reposicao_atacado", "reposicao", {}).ativa is False


class TestJobType:
    @pytest.mark.parametrize("funil_codigo,codigo", PARES)
    def test_o_job_type_e_derivado_do_codigo(self, funil_codigo, codigo):
        assert cj.cadencia_do_funil(funil_codigo, codigo).job_type == f"joao_{codigo}"

    def test_os_job_types_sao_seis_e_distintos(self):
        # Eram cinco; `joao_kit` entrou em 05/12/2026, quando o pós-kit virou cadência
        # de um funil de tela (K1/N43).
        assert cj.JOB_TYPES == frozenset(f"joao_{c}" for c in CODIGOS)
        assert len(cj.JOB_TYPES) == 6
        assert "joao_kit" in cj.JOB_TYPES

    def test_joao_proposta_entra_sozinho_em_job_types(self):
        # `JOB_TYPES` é derivado de `FUNIS`, então a cadência nova aparece aqui sem
        # ninguém digitar o nome. A lista hardcoded do handler dos jobs
        # (`JOAO_JOB_TYPES`) é outra história, e é de outro lote.
        assert "joao_proposta" in cj.JOB_TYPES

    def test_nenhum_job_type_colide_com_os_cinco_que_ja_existem(self):
        # `follow_up_jobs` já é executor multi-tipo. Colidir com um tipo existente
        # faria o job do João cair no handler da ValerIA.
        existentes = {"standard", "ai_scheduled_return", "ai_reengage",
                      "handoff_rescue", "lp_welcome"}
        assert not (cj.JOB_TYPES & existentes)

    def test_funis_irmaos_compartilham_job_type_de_proposito(self):
        # job_type continua ambíguo entre funis que compartilham cadência (ex.
        # reposicao_atacado e reposicao_private_label compartilham
        # job_type="joao_reposicao") — já era assim (Atacado/Private Label
        # compartilhavam joao_novo). Quem resolve o funil certo é o metadata do job.
        a = cj.cadencia_do_funil("reposicao_atacado", "reposicao")
        b = cj.cadencia_do_funil("reposicao_private_label", "reposicao")
        assert a.job_type == b.job_type == "joao_reposicao"


# ═══════════════════════════════════════════════════════════════════════════════
# 2. Os templates são os 24 reais
# ═══════════════════════════════════════════════════════════════════════════════
def _templates_declarados():
    return [
        t.template_name
        for f in cj.FUNIS
        for cad in f.cadencias
        for t in cad.touches
        if t.template_name is not None
    ]


# Os 16 templates que as cadências de prospecção usavam até 22/09/2026. Continuam
# APROVADOS na Meta e ficaram DESCONECTADOS de propósito em 23/09 (spec §2) — a forma
# das cadências mudou (7 toques viraram 4) e escolher quais 4 dos 7 sobreviveriam
# seria uma decisão de TEXTO tomada por quem não escreve o texto.
#
# 05/12/2026 (A4): os 4 `joao_reposicao_atacado_t*` se juntaram a eles — a Reposição do
# Atacado passou a usar `joao_reposicao_45/_75/_105`. São 20 desconectados; dos 24 do
# script, o código só referencia os 4 do Private Label (cadência bloqueada).
TEMPLATES_DESCONECTADOS = frozenset(
    {"joao_novo_atacado_t1", "joao_novo_privatelabel_t1"}
    | {f"joao_conversa_atacado_t{n}" for n in range(1, 8)}
    | {f"joao_conversa_privatelabel_t{n}" for n in range(1, 8)}
    | {f"joao_reposicao_atacado_t{n}" for n in range(1, 5)}
)
# Os únicos do script de 13/09 que o código ainda nomeia.
TEMPLATES_DO_SCRIPT_AINDA_DECLARADOS = frozenset(
    f"joao_reposicao_privatelabel_t{n}" for n in range(1, 5)
)
# Os nomes que APARECEM em mais de um par (funil, cadência), de propósito (régua de
# 05/12/2026): a despedida é uma só para as seis cadências de prospecção, e os textos
# de "Em conversa" (toque 1) e de "Proposta" são os mesmos nos dois funis.
TEMPLATES_COMPARTILHADOS = frozenset(
    {"joao_despedida", "joao_conversa_1", "joao_proposta_1", "joao_proposta_2"}
)


class TestOsTemplatesSaoOsReais:
    def test_o_script_ainda_declara_24_templates(self, nomes_reais):
        assert len(nomes_reais) == 24

    def test_todo_template_declarado_tem_fonte(self, nomes_reais):
        # Substitui `test_todo_template_declarado_existe_no_script` (05/12/2026): a
        # fonte dos nomes NOVOS é o catálogo em código (`templates_joao.CATALOGO`); o
        # script de 13/09 segue sendo a fonte só dos antigos. Nome que não está em
        # NENHUMA das duas é envio que morre em runtime — a regra não mudou.
        from app.follow_up.templates_joao import CATALOGO
        for f in cj.FUNIS:
            for cadencia in f.cadencias:
                nomes = {t.template_name for t in cadencia.touches if t.template_name}
                if cadencia.bloqueio:
                    # Cadência que não liga (A4): seguem os nomes antigos, do script.
                    assert nomes <= nomes_reais, (f.codigo, cadencia.codigo, nomes - nomes_reais)
                else:
                    faltam = nomes - set(CATALOGO)
                    assert not faltam, (f.codigo, cadencia.codigo, faltam)

    def test_do_script_so_os_4_do_private_label_seguem_conectados(self, nomes_reais):
        # Substitui `test_so_os_8_da_reposicao_seguem_conectados` (A4, 05/12/2026): a
        # Reposição do Atacado trocou os `_t1.._t4` por `joao_reposicao_45/_75/_105`.
        # Dos 24 do script sobram os 4 do Private Label — e a cadência deles tem
        # `bloqueio`: nenhum template do script de 13/09 é enviado hoje.
        declarados = set(_templates_declarados())
        assert declarados & nomes_reais == TEMPLATES_DO_SCRIPT_AINDA_DECLARADOS
        assert cj.cadencia_do_funil("reposicao_private_label", "reposicao").bloqueio

    def test_os_20_antigos_estao_desconectados_DE_PROPOSITO(self, nomes_reais):
        # ⚠️ Este teste falha se alguém "consertar" o código reconectando os nomes
        # antigos. Eram 16 (spec 2026-09-23 §2) e viraram 20 com a A4. A régua de
        # 05/12/2026 usa os nomes NOVOS do catálogo; reconectar um `_tN` antigo
        # mandaria o texto que a validação de 04/12 reprovou.
        assert nomes_reais - set(_templates_declarados()) == TEMPLATES_DESCONECTADOS
        assert len(TEMPLATES_DESCONECTADOS) == 20

    def test_os_desconectados_continuam_existindo_na_meta(self, nomes_reais):
        # Desconectado não é apagado: eles seguem aprovados, prontos para serem
        # escolhidos pela tela.
        assert TEMPLATES_DESCONECTADOS <= nomes_reais

    def test_nenhum_template_se_repete_entre_toques(self):
        # `broadcast/worker.py::_template_dedup_guardrail` não vale aqui: reusar um
        # nome DENTRO de uma cadência faria o MESMO texto sair duas vezes para o
        # mesmo lead.
        for f in cj.FUNIS:
            for cadencia in f.cadencias:
                nomes = [t.template_name for t in cadencia.touches if t.template_name]
                assert len(nomes) == len(set(nomes)), (f.codigo, cadencia.codigo, nomes)
        # Entre cadências, desde 05/12/2026 a repetição existe e é uma lista FECHADA
        # (a despedida única e os textos iguais nos dois funis). Qualquer outro nome
        # repetido é engano de digitação, e este teste o pega.
        declarados = _templates_declarados()
        repetidos = {nome for nome in declarados if declarados.count(nome) > 1}
        assert repetidos == TEMPLATES_COMPARTILHADOS

    def test_o_toque_n_do_private_label_usa_o_template_terminado_em_tn(self):
        # Só o Private Label ficou com os nomes `_tN` (cadência declarada e bloqueada).
        for toque in cj.cadencia_do_funil("reposicao_private_label", "reposicao").touches:
            assert toque.template_name.endswith(f"_t{toque.sequence}"), toque

    def test_o_template_da_reposicao_do_atacado_leva_o_dia_do_ultimo_pedido(self):
        # A4 (05/12/2026): os nomes `joao_reposicao_45/_75/_105` diziam o dia contado do
        # último pedido. Régua de 08/12/2026 (H56/H64): os dias passaram a ser os do ciclo
        # de cada cliente (declarado 52/82/112), mas os nomes são os dos templates aprovados
        # na Meta e NÃO mudam (o mesmo que `test_s3b_reposicao_2026_12_05` fixa). O que
        # continua valendo: o 1º, o 2º e o 3º toque usam, nessa ordem, o _45, o _75 e o
        # _105 — trocar a ordem mandaria a "última mensagem" no lugar da primeira.
        cadencia = cj.cadencia_do_funil("reposicao_atacado", "reposicao")
        assert [t.sequence for t in cadencia.touches] == [1, 2, 3]
        assert [t.template_name for t in cadencia.touches] == [
            "joao_reposicao_45", "joao_reposicao_75", "joao_reposicao_105"]
        assert [cadencia.gatilho_dias + t.offset.days for t in cadencia.touches] == \
            [52, 82, 112]

    def test_o_funil_do_template_bate_com_o_funil_da_cadencia(self):
        # Trocar Atacado por Private Label mandaria a cadência inteira com o texto
        # da linha errada, sem erro em lugar nenhum. Desde 05/12/2026 a prospecção
        # voltou a ter template no código, então a conferência vale para TODO toque:
        # nome que diz a linha só pode morar num funil daquela linha.
        for f in cj.FUNIS:
            for cadencia in f.cadencias:
                for toque in cadencia.touches:
                    nome = toque.template_name or ""
                    if "_atacado_" in nome:
                        assert f.codigo in FUNIS_ATACADO, (f.codigo, nome)
                    if "_pl_" in nome or "_privatelabel_" in nome:
                        assert f.codigo in FUNIS_PRIVATE_LABEL, (f.codigo, nome)
        # E os toques que TÊM texto por linha continuam dizendo a linha (senão o laço
        # acima passaria por vacuidade).
        por_linha = {"atacado": "_atacado_", "private_label": "_pl_"}
        for funil_codigo, marca in por_linha.items():
            novo = cj.cadencia_do_funil(funil_codigo, "novo").touches
            conversa = cj.cadencia_do_funil(funil_codigo, "em_conversa").touches
            assert marca in novo[0].template_name
            assert marca in novo[1].template_name
            assert marca in conversa[1].template_name
        for toque in cj.cadencia_do_funil("reposicao_private_label", "reposicao").touches:
            assert "_privatelabel_" in toque.template_name

    def test_em_atencao_ainda_nao_tem_template(self):
        # A 4ª cadência nasceu depois do lote de 13/09 e NÃO tem texto aprovado na
        # Meta. `None` aqui é declaração, não esquecimento: é o que faz a trava de
        # ativação (API) recusar ligar "Em atenção".
        for funil_codigo in ("reposicao_atacado", "reposicao_private_label"):
            for toque in cj.cadencia_do_funil(funil_codigo, "em_atencao").touches:
                assert toque.template_name is None

    # `test_TODOS_os_toques_da_prospeccao_nascem_sem_template`: premissa REVOGADA em 05/12/2026 (A3/P4/D5) — o teste novo é `test_s3b_prospeccao_2026_12_05.py::test_toques_declarados`.

    def test_sao_18_toques_na_prospeccao_e_todos_com_template(self):
        # Substitui `test_sao_22_toques_sem_template_na_prospeccao`: a régua de
        # 05/12/2026 tem 3 toques em cada uma das 6 cadências (eram 3+4+4, vezes dois
        # funis), e todos nascem com o nome do template. Com a chave `terceiro_toque`
        # desligada (o padrão), EXISTEM 12.
        toques = [t for f, c in PROSPECCAO for t in cj.cadencia_do_funil(f, c).touches]
        assert len(toques) == 18
        assert all(t.template_name for t in toques)
        assert sum(
            len(cj.toques_ligados(cj.cadencia_do_funil(f, c).touches, {}))
            for f, c in PROSPECCAO
        ) == 12

    @pytest.mark.parametrize("funil_codigo", ("reposicao_atacado",
                                               "reposicao_private_label"))
    def test_reposicao_e_a_unica_cadencia_que_PODE_ser_ligada_hoje(self, funil_codigo):
        assert cj.toques_sem_template(funil_codigo, "reposicao") == ()
        assert cj.toques_sem_template(funil_codigo, "em_atencao") == (1,)

    @pytest.mark.parametrize("funil_codigo,codigo", PROSPECCAO)
    def test_as_tres_ja_nascem_sem_toque_vazio(self, funil_codigo, codigo):
        # Substitui `test_nenhuma_das_tres_pode_ser_ligada_e_a_recusa_nomeia_todo_toque`
        # (premissa revogada em 05/12/2026): os toques nascem com template, então
        # `toques_sem_template` não tem o que nomear. O que segura a ativação agora é
        # a APROVAÇÃO do template na Meta e a foto do toque 2 (trava da API).
        assert cj.toques_sem_template(funil_codigo, codigo) == ()

    def test_a_recusa_continua_nomeando_o_toque_vazio_onde_ele_existe(self):
        # O mecanismo não mudou: onde há toque sem template ("Em atenção"), a função
        # devolve a sequence dele — é o que a API usa para recusar nomeando o toque.
        for funil_codigo in FUNIS_REPOSICAO:
            assert cj.toques_sem_template(funil_codigo, "em_atencao") == (1,)

    def test_preencher_a_tela_destrava_a_cadencia_sem_deploy(self):
        # O outro lado da decisão: a sobreposição do banco (o que a tela grava) é o
        # caminho previsto para os textos. Preenchidos os 3 toques, a trava abre.
        faltando = cj.toques_sem_template(
            "atacado", "novo",
            {"toques": {
                1: {"template_name": "joao_novo_atacado_t1"},
                2: {"template_name": "um_template_novo_t2"},
                3: {"template_name": "um_template_novo_t3"},
            }},
        )
        assert faltando == ()

    def test_preencher_so_uma_parte_nao_destrava(self):
        # Até 04/12 o cenário era a Proposta com 4 toques vazios. Desde a régua de
        # 05/12/2026 a única cadência com toque vazio é "Em atenção" (1 toque), então
        # "uma parte" é preencher o toque ERRADO: gravar o template num toque que não
        # existe não fecha o buraco do que existe.
        faltando = cj.toques_sem_template(
            "reposicao_atacado", "em_atencao", {"toques": {2: {"template_name": "x"}}},
        )
        assert faltando == (1,)
        # E sobrepor UM toque da Proposta não apaga o template dos outros dois.
        toques = cj.resolver_cadencia(
            "atacado", "proposta", {"toques": {1: {"template_name": "x"}}})
        assert [t.template_name for t in toques] == ["x", "joao_proposta_2", "joao_despedida"]

    def test_override_de_template_fecha_o_buraco_de_em_atencao(self):
        faltando = cj.toques_sem_template(
            "reposicao_atacado", "em_atencao",
            {"toques": {1: {"template_name": "joao_atencao_atacado_t1"}}},
        )
        assert faltando == ()


# ═══════════════════════════════════════════════════════════════════════════════
# 3. As duas regras de resposta da ata
# ═══════════════════════════════════════════════════════════════════════════════
class TestAdiamentoDoBotaoDeEstoque:
    def test_o_adiamento_e_de_30_dias(self):
        # Era 60 até 26/09/2026 (spec §3.4). Virou 30 E virou EDITÁVEL: este é
        # agora o DEFAULT DE CÓDIGO, e `followup_joao_ajustes.adiamento_estoque_dias`
        # o sobrepõe. A leitura do banco é do `service.py` (outra task) e é
        # fail-closed para este valor.
        assert cj.ADIAMENTO_ESTOQUE == timedelta(days=30)

    def test_o_default_de_codigo_e_positivo_e_maior_que_a_resposta_comum(self):
        # As duas invariantes que sobrevivem a qualquer número que o dono escolher:
        # zero faria o botão não adiar nada (o toque seguinte sairia por cima de
        # quem acabou de dizer que não precisa), e um valor <= ADIAMENTO_RESPOSTA
        # faria apertar o botão valer o mesmo que responder qualquer coisa.
        assert cj.ADIAMENTO_ESTOQUE > timedelta(0)
        assert cj.ADIAMENTO_ESTOQUE > cj.ADIAMENTO_RESPOSTA

    @pytest.mark.parametrize("texto", [
        "Ainda tenho estoque",
        "ainda tenho estoque",
        "AINDA TENHO ESTOQUE",
        "  Ainda  tenho   estoque.  ",
    ])
    def test_o_botao_e_reconhecido_em_qualquer_caixa(self, texto):
        assert cj.classificar_resposta(texto) == cj.RESPOSTA_ADIAR

    @pytest.mark.parametrize("texto", [
        "ainda tenho estoque mas quero ver a tabela",
        "não, não tenho mais estoque",
        "estoque",
        "",
        None,
    ])
    def test_e_igualdade_e_nunca_substring(self, texto):
        # Mesma doutrina de `is_optout_reply`: "ainda tenho estoque mas quero ver a
        # tabela" é um lead QUENTE — adiá-lo seria perdê-lo.
        assert cj.classificar_resposta(texto) != cj.RESPOSTA_ADIAR

    def test_o_rotulo_do_adiamento_e_o_que_esta_nos_templates(self, botoes_por_template):
        # A frase é literal da ata (41:40) e literal dos templates aprovados. Se um
        # dia o rótulo do botão mudar na Meta sem mudar aqui, o botão vira MORTO —
        # foi exatamente o que aconteceu com "Nao atendo mais" em produção.
        rotulos = {
            re.sub(r"\s+", " ", b.strip().lower())
            for botoes in botoes_por_template.values() for b in botoes
        }
        assert cj.ROTULOS_ADIAMENTO <= rotulos

    def test_adiar_empurra_os_toques_restantes_pelo_adiamento_do_botao(self):
        # O número é lido de `ADIAMENTO_ESTOQUE`, não redigitado: este teste prova
        # o MECANISMO (o bloco inteiro desliza), e `test_o_adiamento_e_de_30_dias`
        # prova o NÚMERO. Separados, mudar o prazo não exige tocar nos dois.
        dias = cj.ADIAMENTO_ESTOQUE.days
        toques = cj.resolver_cadencia("reposicao_atacado", "reposicao")
        adiados = cj.adiar_toques(toques, ultimo_enviado=1)
        # Régua de 05/12/2026 (A4): a Reposição do Atacado tem 3 toques (0/30/60).
        assert [t.sequence for t in adiados] == [2, 3]
        assert [t.offset.days for t in adiados] == [30 + dias, 60 + dias]

    def test_adiar_nao_recomeca_a_contagem(self):
        # 41:40: "adia, sem recomeçar". Recomeçar seria devolver a cadência
        # inteira a partir do toque 1 — o lead receberia de novo o texto que já leu.
        toques = cj.resolver_cadencia("reposicao_atacado", "reposicao")
        adiados = cj.adiar_toques(toques, ultimo_enviado=2)
        assert [t.sequence for t in adiados] == [3]
        # No funil-irmão, que segue com 4 toques declarados, sobram os dois últimos.
        do_pl = cj.resolver_cadencia("reposicao_private_label", "reposicao")
        assert [t.sequence for t in cj.adiar_toques(do_pl, ultimo_enviado=2)] == [3, 4]

    def test_adiar_preserva_o_espacamento_entre_os_toques(self):
        toques = cj.resolver_cadencia("reposicao_atacado", "reposicao")
        adiados = cj.adiar_toques(toques, ultimo_enviado=1)
        gaps_antes = [b.offset - a.offset for a, b in zip(toques[1:], toques[2:])]
        gaps_depois = [b.offset - a.offset for a, b in zip(adiados, adiados[1:])]
        assert gaps_antes == gaps_depois

    def test_adiar_depois_do_ultimo_toque_nao_sobra_nada(self):
        toques = cj.resolver_cadencia("reposicao_atacado", "reposicao")
        assert cj.adiar_toques(toques, ultimo_enviado=len(toques)) == ()
        assert len(toques) == 3

    def test_adiar_nao_muta_a_tupla_de_origem(self):
        toques = cj.resolver_cadencia("reposicao_atacado", "reposicao")
        antes = [t.offset for t in toques]
        cj.adiar_toques(toques, ultimo_enviado=1)
        assert [t.offset for t in toques] == antes

    def test_so_aceita_adiamento_o_toque_cujo_template_tem_o_botao(self, botoes_de_todos):
        # A verdade está no template, não na nossa memória: o toque que NÃO tem o
        # botão "Ainda tenho estoque" não pode declarar que aceita o adiamento —
        # ninguém conseguiria apertá-lo. Desde 05/12/2026 os botões vêm do script de
        # 13/09 (Private Label) OU do catálogo em código (todo o resto); na régua
        # nova só o toque 2 da Reposição do Atacado tem o botão.
        botoes_por_template = botoes_de_todos
        for f in cj.FUNIS:
            for cadencia in f.cadencias:
                for toque in cadencia.touches:
                    if toque.template_name is None:
                        continue
                    rotulos = {
                        re.sub(r"\s+", " ", b.strip().lower())
                        for b in botoes_por_template[toque.template_name]
                    }
                    tem_botao = bool(cj.ROTULOS_ADIAMENTO & rotulos)
                    assert toque.aceita_adiamento is tem_botao, toque.template_name
        atacado = cj.cadencia_do_funil("reposicao_atacado", "reposicao")
        assert [t.aceita_adiamento for t in atacado.touches] == [False, True, False]

    def test_o_ultimo_toque_da_reposicao_nao_aceita_adiamento(self):
        # É a despedida ("vou parar de te chamar") — não tem o que adiar.
        ultimo = cj.cadencia_do_funil("reposicao_atacado", "reposicao").touches[-1]
        assert ultimo.aceita_adiamento is False

    @pytest.mark.parametrize("funil_codigo,codigo", PROSPECCAO)
    def test_a_prospeccao_nao_promete_botao_de_adiamento(self, funil_codigo, codigo):
        # Sem template, não há botão — e prometer um botão que não existe é
        # exatamente o modo de falha que o teste acima protege. "Em atenção" é a
        # única exceção, e ela tem a ata (41:40) mandando incluir o botão.
        for toque in cj.cadencia_do_funil(funil_codigo, codigo).touches:
            assert toque.aceita_adiamento is False, toque

    def test_em_atencao_aceita_adiamento_mesmo_sem_template(self):
        # 41:40 é literal sobre a fase de atenção: "essa mensagem pode ser com o
        # botão: ainda tenho estoque". Quem for criar o template tem de incluí-lo.
        toque = cj.cadencia_do_funil("reposicao_atacado", "em_atencao").touches[0]
        assert toque.aceita_adiamento is True


class TestAdiamentoDaRespostaComum:
    """O TERCEIRO ramo (spec 2026-09-25 §3.3): responder qualquer coisa adia 3 dias.

    ⚠️ Desde 05/12/2026 (A3/D5) o SERVIÇO não usa mais este ramo: resposta comum
    ENCERRA a matrícula (`service.RESPOSTA_ENCERRAR`; ver
    `test_s3b_prospeccao_2026_12_05.py::test_resposta_comum_encerra_a_matricula`). O que
    este bloco segue travando é só o que continua em `cadence_joao`: a constante, a
    relação dela com o adiamento do botão e a função pura que serve aos dois prazos.

    Nasce aqui, ao lado do adiamento de 60 dias, porque os dois são o MESMO mecanismo
    com distâncias diferentes — e porque é só lado a lado que dá para ver a relação que
    não pode se inverter: o botão tem de pesar MAIS que uma resposta qualquer.
    """

    def test_o_adiamento_da_resposta_comum_e_de_3_dias(self):
        assert cj.ADIAMENTO_RESPOSTA == timedelta(days=3)

    def test_o_botao_pesa_mais_que_uma_resposta_qualquer(self):
        # Se os dois fossem iguais (ou o botão menor), apertá-lo deixaria de significar
        # alguma coisa — seria a mesma classe de defeito do rótulo que não casa: um
        # botão vivo na tela e morto no efeito. "Ainda tenho estoque" é uma declaração
        # de que o lead não precisa de nada tão cedo; "oi, quanto custa?" não é.
        # A relação tem de sobreviver ao número novo: 3 < 30 como era 3 < 60.
        assert cj.ADIAMENTO_RESPOSTA < cj.ADIAMENTO_ESTOQUE

    def test_o_adiamento_curto_nao_zera_a_espera(self):
        # 0 dias seria "responder não faz nada", e o toque seguinte sairia por cima da
        # conversa em andamento.
        assert cj.ADIAMENTO_RESPOSTA > timedelta(0)

    def test_a_mesma_funcao_pura_serve_os_dois_ramos(self):
        # `adiar_toques` já recebia a distância como parâmetro; o ramo novo não ganhou
        # cálculo próprio. Duas implementações de "empurrar o bloco sem recomeçar"
        # divergiriam, e o sintoma seria o lead relendo o toque 1.
        toques = cj.resolver_cadencia("reposicao_atacado", "reposicao")
        adiados = cj.adiar_toques(
            toques, ultimo_enviado=1, adiamento=cj.ADIAMENTO_RESPOSTA)
        # Régua de 05/12/2026 (A4): 3 toques, 0/30/60.
        assert [t.sequence for t in adiados] == [2, 3]
        assert [t.offset.days for t in adiados] == [30 + 3, 60 + 3]

    def test_o_adiamento_curto_tambem_preserva_o_espacamento(self):
        toques = cj.resolver_cadencia("reposicao_atacado", "reposicao")
        adiados = cj.adiar_toques(
            toques, ultimo_enviado=1, adiamento=cj.ADIAMENTO_RESPOSTA)
        gaps_antes = [b.offset - a.offset for a, b in zip(toques[1:], toques[2:])]
        gaps_depois = [b.offset - a.offset for a, b in zip(adiados, adiados[1:])]
        assert gaps_antes == gaps_depois

    def test_o_classificador_continua_devolvendo_None_para_texto_comum(self):
        # O ramo do adiamento curto mora no SERVIÇO (`processar_resposta_joao`), não
        # aqui. `classificar_resposta` ganhou um quarto retorno em 26/09
        # (`RESPOSTA_INTERESSE`), mas o None para texto comum é justamente o que ela
        # NÃO pode perder: ela é quem separa "apertou um botão" de "escreveu alguma
        # coisa" — se passasse a devolver um rótulo para tudo, "ainda tenho estoque
        # mas me manda a tabela" viraria um lead adiado, que é perdê-lo.
        assert cj.classificar_resposta("quero comprar 50kg") is None
        assert cj.classificar_resposta("ainda tenho estoque mas me manda a tabela") is None
        assert cj.classificar_resposta("preciso repor mas so mes que vem") is None


class TestOptOutReal:
    @pytest.mark.parametrize("texto", ["Não tenho interesse", "Parar mensagens",
                                       "nao tenho interesse", "parar mensagens"])
    def test_as_duas_frases_de_saida_sao_optout(self, texto):
        assert cj.classificar_resposta(texto) == cj.RESPOSTA_OPTOUT

    def test_o_optout_delega_para_is_optout_reply(self, monkeypatch):
        # Não reimplementamos a regra: `campaigns/worker.py::is_optout_reply` é a
        # única autoridade sobre o que conta como botão de saída (frozenset de duas
        # frases, igualdade normalizada). Duas cópias divergiriam no primeiro dia.
        from app.campaigns import worker
        chamadas = []

        def _fake(texto):
            chamadas.append(texto)
            return texto == "xyz"

        monkeypatch.setattr(worker, "is_optout_reply", _fake)
        assert cj.classificar_resposta("xyz") == cj.RESPOSTA_OPTOUT
        assert chamadas == ["xyz"]

    def test_texto_qualquer_nao_e_nem_optout_nem_adiamento(self):
        assert cj.classificar_resposta("quero comprar 50kg") is None

    def test_o_botao_de_saida_esta_em_todos_os_24_templates(self, botoes_por_template):
        from app.campaigns.worker import is_optout_reply
        for nome, botoes in botoes_por_template.items():
            assert botoes and is_optout_reply(botoes[-1]), nome


# ═══════════════════════════════════════════════════════════════════════════════
# 3b. O BOTÃO POSITIVO (spec 2026-09-26 §2.3 e §3.3)
# ═══════════════════════════════════════════════════════════════════════════════
def _positivos(botoes_por_template, prefixo: str) -> set:
    """Os botões dos templates com este prefixo que NÃO são saída nem adiamento.

    Normalizados por `_normalize_reply` — a MESMA função que o runtime usa para
    comparar a resposta do lead, não uma imitação. Uma segunda receita de
    normalização aqui faria o teste concordar consigo mesmo e não com o motor.
    """
    from app.campaigns.worker import _normalize_reply, is_optout_reply
    return {
        _normalize_reply(b)
        for nome, botoes in botoes_por_template.items() if nome.startswith(prefixo)
        for b in botoes
        if not is_optout_reply(b) and _normalize_reply(b) not in cj.ROTULOS_ADIAMENTO
    }


class TestOBotaoPositivoEncerraAEsteira:
    """O sinal mais quente da esteira de Reposição, e ele não tinha ramo nenhum.

    Até 25/09 o motor conhecia dois botões: "ainda tenho estoque" (adia) e as duas
    frases de saída. "Preciso repor" caía no ramo genérico — adiava 3 dias e mandava
    outro "ainda tem estoque?" depois, possivelmente enquanto o João já negociava.
    É a mesma classe de botão morto que já apareceu duas vezes nesta base ("Nao
    atendo mais", "Tirar dos contatos").
    """

    def test_o_rotulo_de_resposta_e_distinto_dos_outros_dois(self):
        assert cj.RESPOSTA_INTERESSE not in (cj.RESPOSTA_ADIAR, cj.RESPOSTA_OPTOUT)

    @pytest.mark.parametrize("texto", [
        "Preciso repor", "preciso repor", "PRECISO REPOR", "  Preciso   repor. ",
        "Quero a tabela", "quero a tabela",
        "Quero repor agora", "QUERO REPOR AGORA",
    ])
    def test_o_botao_positivo_e_reconhecido_em_qualquer_caixa(self, texto):
        assert cj.classificar_resposta(texto) == cj.RESPOSTA_INTERESSE

    @pytest.mark.parametrize("texto", [
        "preciso repor mas so mes que vem",
        "acho que nao preciso repor agora",
        "repor",
        "quero a tabela de precos do concorrente",
        "",
        None,
    ])
    def test_e_igualdade_e_nunca_substring(self, texto):
        # A regra que existe porque `"atacado"` é substring de `"reposicao_atacado"`
        # e isso já reabriu um bug aqui. O custo neste ramo é outro e igualmente
        # caro: "preciso repor mas só mês que vem" encerraria a esteira de um lead
        # que ainda não vai comprar — e a esteira é o que o traria de volta.
        assert cj.classificar_resposta(texto) != cj.RESPOSTA_INTERESSE

    # ── A precedência: saída → interesse → adiamento → None ──────────────────
    def test_a_saida_pesa_mais_que_o_interesse(self, monkeypatch):
        # Um texto que casasse com os dois tem de cair no ramo que PROTEGE o lead.
        # Opt-out é a única classificação irreversível (vira blacklist): continuar
        # falando com quem pediu para parar é o erro que não se desfaz.
        from app.campaigns import worker
        monkeypatch.setattr(worker, "is_optout_reply", lambda t: t == "preciso repor")
        assert cj.classificar_resposta("preciso repor") == cj.RESPOSTA_OPTOUT

    def test_o_interesse_pesa_mais_que_o_adiamento(self, monkeypatch):
        # O custo de errar é assimétrico: tratar "quero repor agora" como adiamento
        # cala a esteira por semanas em cima do sinal mais quente que ela produz.
        monkeypatch.setattr(cj, "ROTULOS_ADIAMENTO", frozenset({"preciso repor"}))
        assert cj.classificar_resposta("preciso repor") == cj.RESPOSTA_INTERESSE

    def test_o_adiamento_ainda_vem_antes_do_None(self):
        assert cj.classificar_resposta("ainda tenho estoque") == cj.RESPOSTA_ADIAR

    def test_os_tres_vocabularios_nao_se_sobrepoem(self):
        # Interseção entre eles seria uma precedência escondida — a mesma frase
        # significando duas coisas, e o resultado dependendo da ordem dos `if`.
        from app.campaigns.worker import _OPTOUT_REPLY_LABELS
        assert not (cj.ROTULOS_INTERESSE & cj.ROTULOS_ADIAMENTO)
        assert not (cj.ROTULOS_INTERESSE & _OPTOUT_REPLY_LABELS)

    def test_os_rotulos_ja_estao_normalizados(self):
        # Um rótulo gravado aqui com acento ou maiúscula nunca casaria: a comparação
        # é contra o texto JÁ normalizado. Seria um botão morto criado pelo próprio
        # vocabulário que existe para evitá-los.
        from app.campaigns.worker import _normalize_reply
        for rotulo in cj.ROTULOS_INTERESSE:
            assert _normalize_reply(rotulo) == rotulo

    # ── O cruzamento com os botões REAIS dos templates aprovados ─────────────
    def test_todo_rotulo_de_interesse_e_um_botao_real_de_reposicao(
        self, botoes_por_template,
    ):
        """Nenhuma frase inventada: as três estão nos templates APROVADOS na Meta.

        Mesmo espírito de `test_o_rotulo_do_adiamento_e_o_que_esta_nos_templates`.
        Declarar aqui uma frase que nenhum template traz é prometer um ramo que
        ninguém consegue acionar — e a suíte passaria, porque o código concordaria
        consigo mesmo.
        """
        reais = _positivos(botoes_por_template, "joao_reposicao_")
        assert cj.ROTULOS_INTERESSE <= reais, cj.ROTULOS_INTERESSE - reais

    def test_no_atacado_todo_botao_positivo_tem_ramo(self, botoes_por_template):
        # A direção que importa de verdade, e é a que pega BOTÃO MORTO: todo botão
        # positivo que o cliente vê tem de ter efeito. Nos 4 templates de Reposição
        # Atacado a cobertura é total, e não pode regredir.
        sem_ramo = _positivos(botoes_por_template, "joao_reposicao_atacado_") - \
            cj.ROTULOS_INTERESSE
        assert sem_ramo == set(), sem_ramo

    def test_todo_botao_positivo_de_reposicao_tem_ramo(self, botoes_por_template):
        """NENHUM botão positivo de Reposição pode cair no ramo genérico.

        É a trava contra botão morto, e ela olha para os OITO templates — não só
        para os quatro do Atacado. A spec de 26/09 listou três frases porque foi
        escrita lendo só o Atacado; o cruzamento com os botões REAIS mostrou que o
        Private Label escreve os toques 3 e 4 com palavras próprias ("Quero os
        números", "Quero programar"). As duas entraram em `ROTULOS_INTERESSE`: em
        termos de AÇÃO significam o mesmo que "Preciso repor" — o lead quer seguir,
        e a esteira sai da frente.

        Deixá-las de fora faria o cliente apertar o botão mais quente do fluxo e o
        motor responder com outro "ainda tem estoque?" dias depois. Essa classe de
        defeito já chegou a produção duas vezes nesta base (rótulos de opt-out que
        não casavam, e o próprio botão "ainda tenho estoque", inalcançável até
        25/09) — por isso a trava é um teste, não um comentário.
        """
        sem_ramo = _positivos(botoes_por_template, "joao_reposicao_") - \
            cj.ROTULOS_INTERESSE
        assert sem_ramo == set(), (
            f"botão positivo sem ramo (o cliente aperta e cai no genérico): {sem_ramo}"
        )


# ═══════════════════════════════════════════════════════════════════════════════
# 3c. `etapas_vivas` e o toque que move (spec 2026-09-26 §3.1 e §3.2)
# ═══════════════════════════════════════════════════════════════════════════════
class TestEtapasVivas:
    """Onde o card ENTRA e onde ele CONTINUA VIVO são perguntas diferentes.

    A guarda de 25/09 cancela todo toque cujo card saiu da etapa vigiada. A esteira
    de Reposição vigia `novo` ("Cliente Ativo") e, a partir de 26/09, MOVE o card no
    toque 1 — então, com um campo só, ela se mataria no primeiro toque, pela guarda
    que acabou de ser criada para proteger o funil. É a mesma parede que matou a
    abordagem do builder em setembro.
    """

    @pytest.mark.parametrize("funil_codigo,codigo", PARES)
    def test_o_campo_cru_e_o_do_desenho(self, funil_codigo, codigo):
        assert cj.cadencia_do_funil(funil_codigo, codigo).etapas_vivas == \
            ETAPAS_VIVAS[codigo]

    @pytest.mark.parametrize("funil_codigo,codigo", [
        p for p in PARES if p[1] != "reposicao"
    ])
    def test_as_quatro_cadencias_antigas_continuam_com_etapa_unica(
        self, funil_codigo, codigo,
    ):
        # O default vazio é o que preserva o comportamento de hoje. Se ele mudar de
        # significado, TODAS elas mudam de uma vez, em silêncio.
        cadencia = cj.cadencia_do_funil(funil_codigo, codigo)
        assert cadencia.etapas_vivas == ()
        assert cadencia.etapas_vivas_efetivas == (cadencia.gatilho_stage_key,)

    @pytest.mark.parametrize("funil_codigo", FUNIS_REPOSICAO)
    def test_a_reposicao_vive_em_cliente_ativo_e_ja_chamado(self, funil_codigo):
        cadencia = cj.cadencia_do_funil(funil_codigo, "reposicao")
        assert cadencia.etapas_vivas_efetivas == ("novo", "chamado_reposicao")

    @pytest.mark.parametrize("funil_codigo", FUNIS_REPOSICAO)
    def test_o_toque_sobrevive_ao_card_que_foi_para_ja_chamado(self, funil_codigo):
        # O caso que a entrega inteira existe para permitir: depois do toque 1 o
        # card está em "Já chamado", e os toques 2, 3 e 4 continuam valendo.
        cadencia = cj.cadencia_do_funil(funil_codigo, "reposicao")
        assert cadencia.vive_na_etapa("chamado_reposicao") is True

    @pytest.mark.parametrize("etapa", [
        "fechado_ganho", "fechado_perdido", "em_atencao", "perdido", "entrada",
    ])
    def test_nenhuma_cadencia_vive_numa_etapa_terminal_ou_alheia(self, etapa):
        # MUTAÇÃO desta regra: se o default virasse "aceita qualquer etapa", este
        # teste fica vermelho — e tem de ficar. Um `etapas_vivas` permissivo mandaria
        # template de esteira para quem já comprou, já recusou, ou já saiu do funil.
        # Nenhuma das cinco etapas acima é declarada viva por cadência nenhuma.
        for f in cj.FUNIS:
            for cadencia in f.cadencias:
                assert cadencia.vive_na_etapa(etapa) is False, (
                    f.codigo, cadencia.codigo, etapa)

    @pytest.mark.parametrize("etapa", [
        "novo", "respondeu", "proposta_enviada", "chamado_reposicao", "fechado_ganho",
    ])
    def test_a_pergunta_e_pertencimento_ao_conjunto(self, etapa):
        # O predicado e o conjunto não podem discordar: são duas leituras da MESMA
        # regra, e é da divergência entre elas que sai "a guarda do envio deixou
        # passar e a do move recusou" no mesmo card.
        for f in cj.FUNIS:
            for cadencia in f.cadencias:
                assert cadencia.vive_na_etapa(etapa) is (
                    etapa in cadencia.etapas_vivas_efetivas
                )

    def test_a_reposicao_nao_vive_nas_etapas_terminais(self):
        cadencia = cj.cadencia_do_funil("reposicao_atacado", "reposicao")
        for etapa in ("fechado_ganho", "fechado_perdido", "em_atencao"):
            assert cadencia.vive_na_etapa(etapa) is False, etapa

    @pytest.mark.parametrize("etapa", [None, ""])
    def test_etapa_ilegivel_falha_fechada(self, etapa):
        # Card sumido, ou etapa que perdeu a `key` no CRM. Não saber onde o card
        # está é razão para NÃO mandar template — pode ser alguém que já saiu.
        assert cj.cadencia_do_funil("reposicao_atacado", "reposicao") \
            .vive_na_etapa(etapa) is False

    # ── As três invariantes do conjunto (decisão 6 no módulo) ────────────────
    @pytest.mark.parametrize("funil_codigo,codigo", PARES)
    def test_a_etapa_de_entrada_esta_sempre_entre_as_vivas(self, funil_codigo, codigo):
        # Senão a esteira morre no primeiro toque, antes de sair do lugar: a
        # matrícula acontece na etapa do gatilho e a guarda de envio a reprovaria.
        cadencia = cj.cadencia_do_funil(funil_codigo, codigo)
        assert cadencia.gatilho_stage_key in cadencia.etapas_vivas_efetivas

    def test_todo_move_para_esta_entre_as_etapas_vivas(self):
        # A invariante que impede o defeito original de voltar: um toque que move o
        # card para FORA do conjunto cancela os toques seguintes.
        for f in cj.FUNIS:
            for cadencia in f.cadencias:
                for toque in cadencia.touches:
                    if toque.move_para is None:
                        continue
                    assert toque.move_para in cadencia.etapas_vivas_efetivas, (
                        f.codigo, cadencia.codigo, toque.sequence)

    def test_a_etapa_final_nunca_esta_entre_as_vivas(self):
        # O contrário da anterior: o card movido para o destino FINAL tem de sair do
        # alcance da esteira. Se ele continuasse vivo lá, o fim viraria laço.
        for f in cj.FUNIS:
            for cadencia in f.cadencias:
                if cadencia.etapa_final_key is None:
                    continue
                assert cadencia.etapa_final_key not in cadencia.etapas_vivas_efetivas

    # ── Rótulos, nunca chave crua (a regra da entrega de 21/09) ──────────────
    @pytest.mark.parametrize("funil_codigo,codigo", PARES)
    def test_toda_etapa_viva_tem_rotulo_declarado(self, funil_codigo, codigo):
        cadencia = cj.cadencia_do_funil(funil_codigo, codigo)
        assert len(cadencia.etapas_vivas_rotulos) == \
            len(cadencia.etapas_vivas_efetivas)

    @pytest.mark.parametrize("funil_codigo,codigo", PARES)
    def test_nenhum_rotulo_e_a_chave_crua(self, funil_codigo, codigo):
        cadencia = cj.cadencia_do_funil(funil_codigo, codigo)
        for chave, rotulo in zip(cadencia.etapas_vivas_efetivas,
                                 cadencia.etapas_vivas_rotulos):
            assert rotulo != chave, chave

    @pytest.mark.parametrize("funil_codigo", FUNIS_REPOSICAO)
    def test_os_rotulos_da_reposicao_sao_os_da_tela(self, funil_codigo):
        cadencia = cj.cadencia_do_funil(funil_codigo, "reposicao")
        assert cadencia.etapas_vivas_rotulos == ("Cliente Ativo", "Já chamado")
        assert cadencia.rotulo_da_etapa("em_atencao") == "Em atenção"
        assert cadencia.rotulo_da_etapa("etapa_que_nao_existe") is None

    def test_a_key_de_ja_chamado_e_a_da_migration_e_nao_ja_chamado(self):
        # `chamado_reposicao`, e NÃO `ja_chamado` — a diferença está registrada em
        # 20260910_contrato_etapas_joao.sql:34 e errá-la faz o move não achar a
        # etapa (`_mover_card_joao` devolve False e o card fica onde está).
        assert cj.ETAPA_CHAMADO_REPOSICAO_KEY == "chamado_reposicao"
        fonte = MIGRATION_FUNIS.read_text(encoding="utf-8")
        assert "'chamado_reposicao'" in fonte

    # ── A resolvida carrega o conjunto até o agendador ───────────────────────
    @pytest.mark.parametrize("funil_codigo,codigo", PARES)
    def test_a_resolvida_carrega_as_etapas_vivas(self, funil_codigo, codigo):
        r = cj.resolver(funil_codigo, codigo, {})
        cadencia = cj.cadencia_do_funil(funil_codigo, codigo)
        assert r.etapas_vivas == cadencia.etapas_vivas
        assert r.etapas_vivas_efetivas == cadencia.etapas_vivas_efetivas
        assert r.vive_na_etapa(cadencia.gatilho_stage_key) is True

    def test_as_etapas_vivas_nao_sao_sobrepostas_pelo_banco(self):
        # É topologia de funil, não prazo. Editar isso pela tela daria ao operador a
        # chave de matar a esteira no toque que move.
        r = cj.resolver("reposicao_atacado", "reposicao",
                        {"etapas_vivas": ("fechado_ganho",)})
        assert r.etapas_vivas == ("novo", "chamado_reposicao")


class TestOToqueQueMoveOCard:
    def test_touch_tem_o_campo_e_ele_nasce_vazio(self):
        assert "move_para" in cj.Touch.__dataclass_fields__
        assert cj.Touch(sequence=1, offset=timedelta(0),
                        template_name=None).move_para is None

    @pytest.mark.parametrize("funil_codigo,codigo", PARES)
    def test_o_mapa_de_move_e_o_do_desenho(self, funil_codigo, codigo):
        do_codigo = {
            t.sequence: t.move_para
            for t in cj.cadencia_do_funil(funil_codigo, codigo).touches
            if t.move_para is not None
        }
        assert do_codigo == MOVE_POR_TOQUE[codigo]

    @pytest.mark.parametrize("funil_codigo", FUNIS_REPOSICAO)
    def test_so_o_primeiro_toque_da_reposicao_move(self, funil_codigo):
        toques = cj.cadencia_do_funil(funil_codigo, "reposicao").touches
        assert toques[0].move_para == "chamado_reposicao"
        # A4 (05/12/2026): 3 toques no Atacado; o Private Label segue com 4 declarados.
        resto = {"reposicao_atacado": 2, "reposicao_private_label": 3}[funil_codigo]
        assert [t.move_para for t in toques[1:]] == [None] * resto

    def test_nenhuma_cadencia_de_prospeccao_move_no_meio(self):
        # A exceção é estreita: quem move no MEIO é só a Reposição. As três de
        # prospecção movem uma vez só, no FIM, e por outro campo
        # (`etapa_final_key`) — são mecanismos diferentes de propósito.
        for funil_codigo, codigo in PROSPECCAO:
            for toque in cj.cadencia_do_funil(funil_codigo, codigo).touches:
                assert toque.move_para is None, (funil_codigo, codigo, toque.sequence)

    def test_o_move_nunca_aponta_para_a_propria_etapa_de_entrada(self):
        # Mover o card para onde ele já está é um no-op que o handler trataria como
        # sucesso — e a esteira ficaria contando uma história que não aconteceu.
        for f in cj.FUNIS:
            for cadencia in f.cadencias:
                for toque in cadencia.touches:
                    if toque.move_para is None:
                        continue
                    assert toque.move_para != cadencia.gatilho_stage_key

    def test_o_move_do_meio_nunca_aponta_para_a_etapa_final(self):
        # Seria terminar a esteira no toque 1 — os toques 2, 3 e 4 morreriam pela
        # guarda de etapa, que é exatamente o defeito que `etapas_vivas` corrige.
        for f in cj.FUNIS:
            for cadencia in f.cadencias:
                for toque in cadencia.touches:
                    if toque.move_para is None:
                        continue
                    assert toque.move_para != cadencia.etapa_final_key

    def test_o_toque_que_move_continua_mandando_template(self, botoes_de_todos):
        # O move é um EFEITO do toque, não um toque à parte: o toque 1 da Reposição
        # envia a mensagem E move. Um `move_para` num toque sem template seria um
        # job que só move card, que é outra coisa (o do fim da cadência).
        for f in cj.FUNIS:
            for cadencia in f.cadencias:
                for toque in cadencia.touches:
                    if toque.move_para is None:
                        continue
                    assert toque.template_name, (f.codigo, cadencia.codigo)
                    # Existe de verdade: no script de 13/09 ou no catálogo de 05/12.
                    assert toque.template_name in botoes_de_todos


# ═══════════════════════════════════════════════════════════════════════════════
# 4. resolver_cadencia — o banco sobrepõe o código, vazio vale o código
# ═══════════════════════════════════════════════════════════════════════════════
class TestResolverCadencia:
    def test_sem_override_vale_o_codigo(self):
        assert cj.resolver_cadencia("reposicao_atacado", "reposicao") == \
            cj.cadencia_do_funil("reposicao_atacado", "reposicao").touches

    @pytest.mark.parametrize("vazio", [None, {}, {"toques": {}}, {"toques": None}])
    def test_override_vazio_vale_o_codigo(self, vazio):
        # "Nasce vazia, e vazio = vale o código".
        assert cj.resolver_cadencia("reposicao_atacado", "reposicao", vazio) == \
            cj.cadencia_do_funil("reposicao_atacado", "reposicao").touches

    def test_override_completo_vale_o_banco(self):
        overrides = {"toques": {
            1: {"dias": 1, "template_name": "t_um"},
            2: {"dias": 2, "template_name": "t_dois"},
            3: {"dias": 3, "template_name": "t_tres"},
        }}
        # Régua de 05/12/2026 (A4): a Reposição do Atacado tem 3 toques.
        toques = cj.resolver_cadencia("reposicao_atacado", "reposicao", overrides)
        assert [t.offset.days for t in toques] == [1, 2, 3]
        assert [t.template_name for t in toques] == ["t_um", "t_dois", "t_tres"]

    def test_override_parcial_mistura_na_chave_certa(self):
        # O requisito central da ata (33:28) na sua forma mais fina: João mexe em UM
        # toque e os outros continuam sendo o que o código diz.
        codigo = cj.cadencia_do_funil("reposicao_atacado", "reposicao").touches
        toques = cj.resolver_cadencia(
            "reposicao_atacado", "reposicao", {"toques": {2: {"dias": 7}}}
        )
        assert toques[1].offset == timedelta(days=7)
        assert toques[1].template_name == codigo[1].template_name
        assert toques[0] == codigo[0]
        assert toques[2] == codigo[2]
        assert len(toques) == len(codigo) == 3  # A4 (05/12/2026): eram 4

    def test_override_so_de_template_nao_mexe_nos_dias(self):
        # O caminho normal da prospecção depois de 23/09: a tela preenche o TEXTO
        # de um toque, e os prazos continuam sendo os do código.
        codigo = cj.cadencia_do_funil("atacado", "em_conversa").touches
        toques = cj.resolver_cadencia(
            "atacado", "em_conversa", {"toques": {3: {"template_name": "outro"}}}
        )
        assert toques[2].template_name == "outro"
        assert [t.offset for t in toques] == [t.offset for t in codigo]

    def test_valor_nulo_no_banco_vale_o_codigo(self):
        # Coluna NULL é "não sobrescrito", nunca "apague o que o código diz" — sem
        # isto, gravar só os dias apagaria o template do toque.
        codigo = cj.cadencia_do_funil("reposicao_atacado", "reposicao").touches
        toques = cj.resolver_cadencia(
            "reposicao_atacado", "reposicao",
            {"toques": {1: {"dias": None, "template_name": None}}},
        )
        assert toques[0] == codigo[0]

    def test_chave_em_texto_funciona_igual(self):
        # O JSON que sobe do Postgres/PostgREST pode trazer a chave como string.
        toques = cj.resolver_cadencia(
            "reposicao_atacado", "reposicao", {"toques": {"2": {"dias": 9}}}
        )
        assert toques[1].offset == timedelta(days=9)

    def test_nao_da_para_adicionar_toque_pelo_banco(self):
        # "Não editável: adicionar ou remover toques". É o que impede a tela de
        # virar builder de novo.
        # "Novo" tem 3 toques desde 23/09 — o toque 4 não existe, e gravá-lo não o
        # cria. O banco tem a mesma trava, no CHECK.
        toques = cj.resolver_cadencia(
            "atacado", "novo", {"toques": {4: {"dias": 5, "template_name": "x"}}}
        )
        assert len(toques) == 3
        assert [t.sequence for t in toques] == [1, 2, 3]

    def test_nao_da_para_remover_toque_pelo_banco(self):
        toques = cj.resolver_cadencia(
            "reposicao_atacado", "reposicao",
            {"toques": {3: {"dias": None, "template_name": None}}},
        )
        assert len(toques) == 3  # A4 (05/12/2026): eram 4
        do_pl = cj.resolver_cadencia(
            "reposicao_private_label", "reposicao",
            {"toques": {3: {"dias": None, "template_name": None}}},
        )
        assert len(do_pl) == 4

    def test_devolve_tupla(self):
        assert isinstance(cj.resolver_cadencia("atacado", "novo"), tuple)

    def test_resolver_nao_muta_o_codigo(self):
        antes = cj.cadencia_do_funil("reposicao_atacado", "reposicao").touches
        cj.resolver_cadencia("reposicao_atacado", "reposicao", {"toques": {1: {"dias": 99}}})
        assert cj.cadencia_do_funil("reposicao_atacado", "reposicao").touches == antes
        assert antes[0].offset == timedelta(0)

    def test_codigo_desconhecido_levanta(self):
        with pytest.raises(KeyError):
            cj.resolver_cadencia("atacado", "inexistente")

    def test_funil_desconhecido_levanta(self):
        with pytest.raises(KeyError):
            cj.resolver_cadencia("varejo", "novo")

    def test_par_invalido_levanta(self):
        # "atacado" existe, "reposicao" existe, mas juntos não formam um par válido
        # — Atacado não tem cadência de Reposição.
        with pytest.raises(KeyError):
            cj.resolver_cadencia("atacado", "reposicao")


class TestResolverCadenciaCompleta:
    def test_o_gatilho_tambem_e_sobreposto(self):
        # 33:28 — "45 dias, mas opção do João editar o número de dias". É ESTE campo
        # que a frase da ata nomeia.
        assert cj.resolver("reposicao_atacado", "reposicao",
                            {"gatilho_dias": 60}).gatilho_dias == 60

    def test_gatilho_sem_override_vale_o_codigo(self):
        # Régua de 08/12/2026 (H56/H64): o declarado da Reposição do Atacado é 52 (42 + 10).
        assert cj.resolver("reposicao_atacado", "reposicao", {}).gatilho_dias == 52

    def test_gatilho_nulo_vale_o_codigo(self):
        # Régua de 08/12/2026 (H56/H64): o declarado da Reposição do Atacado é 52 (42 + 10).
        assert cj.resolver("reposicao_atacado", "reposicao",
                            {"gatilho_dias": None}).gatilho_dias == 52

    def test_ativa_vem_do_banco(self):
        assert cj.resolver("reposicao_atacado", "reposicao",
                            {"ativa": True}).ativa is True

    def test_a_resolvida_carrega_o_que_o_agendador_precisa(self):
        r = cj.resolver("reposicao_private_label", "reposicao", {})
        assert r.codigo == "reposicao"
        assert r.funil == "reposicao_private_label"
        assert r.job_type == "joao_reposicao"
        assert r.pipeline_id == PIPELINES["reposicao_private_label"]
        assert r.gatilho_stage_key == "novo"
        assert r.gatilho_stage_rotulo == "Cliente Ativo"
        assert r.touches == cj.cadencia_do_funil("reposicao_private_label", "reposicao").touches

    @pytest.mark.parametrize("funil_codigo,codigo", PARES)
    def test_a_resolvida_carrega_os_quatro_campos_de_23_09(self, funil_codigo, codigo):
        # O agendador consome a RESOLVIDA, não a `Cadencia` do código: se os campos
        # não descerem até aqui, o job de mover nunca é criado e o filtro de
        # silêncio nunca chega na RPC — os dois em silêncio absoluto.
        r = cj.resolver(funil_codigo, codigo, {})
        cadencia = cj.cadencia_do_funil(funil_codigo, codigo)
        assert r.gatilho_silencio_dias == cadencia.gatilho_silencio_dias
        assert r.etapa_final_key == cadencia.etapa_final_key
        assert r.etapa_final_rotulo == cadencia.etapa_final_rotulo
        assert r.dias_ate_mover == cadencia.dias_ate_mover

    @pytest.mark.parametrize("funil_codigo,codigo", PROSPECCAO)
    def test_a_resolvida_da_prospeccao_sabe_para_onde_mover(self, funil_codigo, codigo):
        r = cj.resolver(funil_codigo, codigo, {})
        assert r.etapa_final_key == "em_atencao"
        assert r.etapa_final_rotulo == "Em atenção"
        assert r.dias_ate_mover == 1

    @pytest.mark.parametrize("funil_codigo", FUNIS_REPOSICAO)
    def test_a_resolvida_da_reposicao_sabe_para_onde_mover(self, funil_codigo):
        # O agendador consome a RESOLVIDA: se o destino não descer até aqui, o job
        # de mover nunca é criado e o card fica em "Já chamado" para sempre.
        r = cj.resolver(funil_codigo, "reposicao", {})
        assert r.etapa_final_key == "em_atencao"
        assert r.etapa_final_rotulo == "Em atenção"
        assert r.dias_ate_mover == 1

    @pytest.mark.parametrize("funil_codigo", FUNIS_REPOSICAO)
    def test_a_resolvida_de_em_atencao_continua_sem_mover(self, funil_codigo):
        assert cj.resolver(funil_codigo, "em_atencao", {}).etapa_final_key is None

    def test_os_quatro_campos_novos_nao_sao_sobrepostos_pelo_banco(self):
        # spec §5: o prazo editável na tela é o de ETAPA (`gatilho_dias`). O de
        # silêncio e o destino do move ficam só no código nesta entrega — um corpo
        # que os traga é ignorado, nunca gravado por acidente.
        r = cj.resolver("atacado", "novo", {
            "gatilho_silencio_dias": 99,
            "etapa_final_key": "perdido",
            "etapa_final_rotulo": "Perdido",
            "dias_ate_mover": 99,
        })
        assert r.gatilho_silencio_dias == 2
        assert r.etapa_final_key == "em_atencao"
        assert r.etapa_final_rotulo == "Em atenção"
        assert r.dias_ate_mover == 1

    def test_o_gatilho_de_etapa_continua_sobreposto_normalmente(self):
        # O contraste com o teste acima: `gatilho_dias` É editável, e continua sendo.
        assert cj.resolver("atacado", "proposta", {"gatilho_dias": 3}).gatilho_dias == 3

    def test_a_resolvida_e_congelada(self):
        with pytest.raises(FrozenInstanceError):
            cj.resolver("atacado", "novo", {}).ativa = True

    def test_funil_desconhecido_levanta(self):
        with pytest.raises(KeyError):
            cj.resolver("varejo", "novo", {})

    def test_par_invalido_levanta(self):
        with pytest.raises(KeyError):
            cj.resolver("atacado", "reposicao", {})


class TestValidacaoDosToques:
    """O que a API precisa recusar ANTES de gravar."""

    @pytest.mark.parametrize("funil_codigo,codigo", PARES)
    def test_a_cadencia_do_codigo_e_valida(self, funil_codigo, codigo):
        assert cj.validar_toques(cj.resolver_cadencia(funil_codigo, codigo)) == ()

    def test_recusa_dias_negativos(self):
        toques = cj.resolver_cadencia(
            "reposicao_atacado", "reposicao", {"toques": {2: {"dias": -1}}}
        )
        assert cj.validar_toques(toques)

    def test_recusa_ordem_invertida(self):
        # Toque 3 antes do toque 2 faria a cadência sair fora de ordem — o lead
        # receberia a despedida antes da oferta.
        toques = cj.resolver_cadencia(
            "reposicao_atacado", "reposicao", {"toques": {3: {"dias": 1}}}
        )
        problemas = cj.validar_toques(toques)
        assert problemas and any("3" in p for p in problemas)


# ═══════════════════════════════════════════════════════════════════════════════
# 5. "Em atenção" repete até o lead dizer que não quer
# ═══════════════════════════════════════════════════════════════════════════════
class TestRepeticaoDeEmAtencao:
    @pytest.mark.parametrize("funil_codigo,codigo", PARES)
    def test_so_em_atencao_repete(self, funil_codigo, codigo):
        cadencia = cj.cadencia_do_funil(funil_codigo, codigo)
        assert cadencia.repete_ultimo is (codigo == "em_atencao")

    def test_o_intervalo_de_repeticao_e_de_tres_dias(self):
        # 38:08 — "uma mensagem a cada três dias até ele falar que não quer mais".
        assert cj.resolver("reposicao_atacado", "em_atencao", {}).intervalo_repeticao \
            == timedelta(days=3)

    @pytest.mark.parametrize("funil_codigo,codigo",
                              [p for p in PARES if p[1] != "em_atencao"])
    def test_cadencia_que_termina_nao_tem_intervalo(self, funil_codigo, codigo):
        assert cj.resolver(funil_codigo, codigo, {}).intervalo_repeticao is None

    def test_o_intervalo_acompanha_o_override_de_dias(self):
        # É por isso que o intervalo é o OFFSET do toque que repete, e não um campo à
        # parte: assim "a cada quantos dias" já é editável pelos mesmos `dias` do
        # toque, sem inventar uma quinta coluna fora do que o spec permite.
        r = cj.resolver("reposicao_atacado", "em_atencao", {"toques": {1: {"dias": 5}}})
        assert r.intervalo_repeticao == timedelta(days=5)

    def test_intervalo_zero_para_a_cadencia_em_vez_de_repetir(self):
        # Fail-safe do "a cada 0 dias": se alguém gravar 0 no toque que repete, o
        # motor não pode receber um intervalo que o faria reenviar em laço. Devolver
        # None faz a cadência PARAR depois do toque — falha para o lado silencioso,
        # não para o lado que bombardeia o cliente.
        r = cj.resolver("reposicao_atacado", "em_atencao", {"toques": {1: {"dias": 0}}})
        assert r.intervalo_repeticao is None


# ═══════════════════════════════════════════════════════════════════════════════
# 6. A migration (texto — a suíte não tem banco)
# ═══════════════════════════════════════════════════════════════════════════════
class TestMigrationCabecalho:
    def test_o_arquivo_existe_no_lugar_certo(self):
        assert SQL_PATH.exists()
        assert SQL_PATH.parent.name == "migrations"

    def test_avisa_que_nao_e_aplicada_pelo_deploy(self, sql):
        cabecalho = sql[:2500]
        assert "NAO E APLICADA PELO DEPLOY" in cabecalho
        assert "SQL editor do Supabase" in cabecalho
        assert "revisada por um humano" in cabecalho
        assert "Nenhum agente de IA" in cabecalho

    def test_aponta_para_o_spec_do_funil(self, sql):
        # A forma atual (funil-primeiro) é governada pelo spec de 21/09 — é ele que
        # esta migration implementa.
        assert "2026-09-21-followup-funil-por-funil-design.md" in sql[:3000]

    def test_declara_que_a_tabela_nasce_vazia(self, sql):
        assert "vazia" in sql.lower()

    def test_diz_que_reexecutar_e_seguro(self, sql):
        assert "Reexecutar" in sql

    def test_avisa_que_as_tabelas_antigas_ja_existem_em_producao(self, sql):
        """Medido em 23/09/2026: as duas tabelas EXISTEM em produção, VAZIAS, na
        forma ANTIGA (pré funil-primeiro — PK só `cadencia`, coluna `linha`).

        Ou seja: a versão de 18/09 deste arquivo foi aplicada; a reescrita de 21/09
        nunca foi. Como todo CREATE aqui é `IF NOT EXISTS`, aplicá-lo sem remover as
        tabelas antes seria um NO-OP silencioso — as tabelas velhas ficariam no
        lugar, sem a coluna `funil`, e a API quebraria em runtime sem nenhum erro na
        hora de aplicar. O aviso precisa estar no cabeçalho, onde o humano lê antes
        de colar no SQL editor.
        """
        cabecalho = sql[:2000]
        assert "PRE-CONDICAO" in cabecalho
        assert "JA EXISTEM" in cabecalho
        assert "NO-OP SILENCIOSO" in cabecalho.upper()
        assert "linha" in cabecalho  # a coluna que denuncia a forma antiga

    def test_o_aviso_diz_que_as_tabelas_antigas_estao_vazias(self, sql):
        # É o que torna a remoção segura — e o que um humano precisa saber antes de
        # apagar qualquer coisa em produção.
        assert "0 linhas" in sql[:2000]


class TestMigrationCriaAsDuasTabelas:
    def test_cria_a_tabela_de_toques(self, sql_codigo):
        assert re.search(r"CREATE TABLE IF NOT EXISTS\s+followup_joao_toque",
                         sql_codigo, re.I)

    def test_cria_a_tabela_de_cadencia(self, sql_codigo):
        assert re.search(r"CREATE TABLE IF NOT EXISTS\s+followup_joao_cadencia",
                         sql_codigo, re.I)

    def test_a_chave_do_toque_e_funil_cadencia_toque(self, sql_codigo):
        assert re.search(r"PRIMARY KEY\s*\(\s*funil\s*,\s*cadencia\s*,\s*toque\s*\)",
                         sql_codigo, re.I)

    def test_a_chave_da_cadencia_e_funil_cadencia(self, sql_codigo):
        assert re.search(r"PRIMARY KEY\s*\(\s*funil\s*,\s*cadencia\s*\)",
                         sql_codigo, re.I)

    def test_nao_tem_mais_coluna_linha(self, sql_codigo):
        # A coluna `linha` some: `funil` já carrega essa distinção — manter as duas
        # seria duas colunas dizendo a mesma coisa.
        assert not re.search(r"\blinha\b", sql_codigo, re.I)

    @pytest.mark.parametrize("coluna", ["dias", "template_name"])
    def test_dias_e_template_name_sao_opcionais(self, sql_codigo, coluna):
        # NULL é o que significa "vale o código". Um NOT NULL aqui obrigaria a tela a
        # gravar o valor do código junto — e o código deixaria de ser a origem.
        linha = re.search(rf"^\s*{coluna}\s+\w+.*$", sql_codigo, re.I | re.M)
        assert linha, coluna
        assert "NOT NULL" not in linha.group(0).upper(), linha.group(0)

    def test_gatilho_dias_e_ativa_sao_por_funil_e_cadencia(self, sql_codigo):
        bloco = re.search(
            r"CREATE TABLE IF NOT EXISTS\s+followup_joao_cadencia(.*?);",
            sql_codigo, re.I | re.S,
        )
        assert bloco
        assert "gatilho_dias" in bloco.group(1)
        assert "ativa" in bloco.group(1)
        assert "toque" not in bloco.group(1)

    def test_gatilho_dias_nao_mora_na_tabela_de_toque(self, sql_codigo):
        bloco = re.search(
            r"CREATE TABLE IF NOT EXISTS\s+followup_joao_toque(.*?);",
            sql_codigo, re.I | re.S,
        )
        assert bloco
        assert "gatilho_dias" not in bloco.group(1)


class TestMigrationNaoDeixaAdicionarToque:
    """A trava estrutural, do lado do banco: a tabela é sobreposição, não um
    builder. Sem o CHECK, um INSERT com toque=9 na cadência "Novo" seria aceito
    pelo banco e ignorado em silêncio pelo código.

    Desde 05/12/2026 o CHECK que vale é o de `20261205_s3b_cadencia.sql`, que derruba e
    recria o de 18/09 (fixture `check_de_toques`). O teto é por CADÊNCIA, sem funil: na
    Reposição ele é 4, o do Private Label, e cobre os 3 do Atacado.
    """

    @staticmethod
    def _teto_do_check(sql_codigo: str, codigo: str) -> int:
        """O maior número de toque que o CHECK aceita para esta cadência.

        Lê o SQL de verdade em vez de procurar um dígito solto: `BETWEEN 1 AND 4`
        e `toque = 1` são as duas formas usadas, e um `in` de string diria "passou"
        para `BETWEEN 1 AND 14` também.
        """
        trecho = re.search(rf"cadencia = '{codigo}'\s+AND\s+([^)]*)", sql_codigo)
        assert trecho, codigo
        corpo = trecho.group(1)
        entre = re.search(r"toque\s+BETWEEN\s+1\s+AND\s+(\d+)", corpo, re.I)
        if entre:
            return int(entre.group(1))
        igual = re.search(r"toque\s*=\s*(\d+)", corpo)
        assert igual, (codigo, corpo)
        return int(igual.group(1))

    @pytest.mark.parametrize("codigo", CODIGOS)
    def test_o_check_limita_o_numero_do_toque_ao_que_a_cadencia_tem(
        self, check_de_toques, codigo,
    ):
        maior = max(len(_offsets(f, c)) for f, c in PARES if c == codigo)
        assert self._teto_do_check(check_de_toques, codigo) == maior

    @pytest.mark.parametrize("codigo", CODIGOS)
    def test_o_teto_do_check_bate_com_FUNIS_de_verdade(self, check_de_toques, codigo):
        # O cruzamento que impede código e banco de divergir em silêncio: o teto do
        # CHECK contra a contagem REAL de toques em `cadence_joao.FUNIS` (e não
        # contra a tabela `OFFSETS` deste arquivo, que é uma terceira cópia).
        do_codigo = {
            f.codigo: len(c.touches)
            for f in cj.FUNIS for c in f.cadencias if c.codigo == codigo
        }
        assert do_codigo, codigo
        # Funis-irmãos são iguais em toda cadência MENOS na Reposição, desde a A4
        # (05/12/2026): 3 no Atacado, 4 declarados no Private Label. O CHECK não tem
        # funil, então o teto é o MAIOR dos dois.
        if codigo == "reposicao":
            assert do_codigo == {"reposicao_atacado": 3, "reposicao_private_label": 4}
        else:
            assert len(set(do_codigo.values())) == 1, (codigo, do_codigo)
        assert self._teto_do_check(check_de_toques, codigo) == max(do_codigo.values())

    def test_o_check_lista_as_seis_cadencias(self, check_de_toques):
        for codigo in CODIGOS:
            assert f"'{codigo}'" in check_de_toques

    def test_o_check_nao_tem_cadencia_a_mais_nem_a_menos(self, check_de_toques):
        # O outro lado: uma cadência apagada do código e esquecida no CHECK deixaria
        # o banco aceitando linha que o motor nunca lê.
        no_sql = set(re.findall(r"cadencia = '(\w+)'", check_de_toques))
        assert no_sql == {c.codigo for f in cj.FUNIS for c in f.cadencias}
        assert len(no_sql) == 6

    def test_o_check_lista_os_funis_com_cadencia(self, sql_codigo):
        for funil_codigo in ("atacado", "private_label", "reposicao_atacado",
                              "reposicao_private_label"):
            assert f"'{funil_codigo}'" in sql_codigo

    def test_recuperacao_nao_aparece_como_funil_valido_no_check(self, sql_codigo):
        # Zero cadência = zero linha aceita: "recuperacao" não deveria precisar
        # aparecer como valor aceito em nenhum CHECK.
        assert not re.search(r"funil\s*=\s*'recuperacao'", sql_codigo, re.I)

    def test_tem_check_de_toque_positivo(self, sql_codigo):
        assert re.search(r"toque\s*>=?\s*[01]", sql_codigo)


class TestMigrationParFunilCadenciaBateComOCodigo:
    """O teste que impede o código (`cadence_joao.FUNIS`) e o banco (o CHECK
    `followup_joao_cadencia_par_valido`) de divergir silenciosamente.

    O CHECK que vale é o de `20261205_s3b_cadencia.sql` (05/12/2026): o kit saiu dos
    funis de Reposição e entrou no funil `degustacao`.
    """

    def test_cada_funil_do_codigo_aceita_exatamente_as_cadencias_que_ele_declara(
        self, sql_s3b_codigo,
    ):
        sql_codigo = sql_s3b_codigo
        assert sorted(f.codigo for f in cj.FUNIS if f.cadencias) == sorted([
            "atacado", "private_label", "reposicao_atacado",
            "reposicao_private_label", "degustacao",
        ])
        esperado = {
            f.codigo: sorted(c.codigo for c in f.cadencias)
            for f in cj.FUNIS
            if f.cadencias
        }
        for funil_codigo, codigos_esperados in esperado.items():
            padrao = (
                rf"funil\s*=\s*'{funil_codigo}'\s+AND\s+cadencia\s+IN\s*\(([^)]*)\)"
            )
            m = re.search(padrao, sql_codigo, re.I)
            assert m, funil_codigo
            no_sql = sorted(
                trecho.strip().strip("'") for trecho in m.group(1).split(",")
            )
            assert no_sql == codigos_esperados, (funil_codigo, no_sql, codigos_esperados)

    def test_recuperacao_no_codigo_tambem_nao_tem_cadencia(self):
        # O espelho, do lado do código: se algum dia `recuperacao` ganhar uma
        # cadência, o teste acima muda de comportamento sozinho (o `if f.cadencias`
        # passa a incluí-la) — só falha aqui se o par não existir também no SQL.
        assert cj.funil("recuperacao").cadencias == ()


class TestMigrationRecusaAFormaAntiga:
    """A trava da pré-condição (bloco 0 da migration).

    Medido em 23/09/2026: as duas tabelas JÁ EXISTEM em produção na forma antiga
    (sem a coluna `funil`), vazias. Como todo CREATE do arquivo é IF NOT EXISTS,
    aplicá-lo sem apagá-las antes é um NO-OP SILENCIOSO — "Success" no editor,
    schema errado no banco, e o estrago aparecendo muito depois, em runtime.
    Um aviso em comentário não basta: ele depende de alguém lê-lo.
    """

    def test_tem_guarda_que_levanta_excecao(self, sql_codigo):
        assert re.search(r"RAISE\s+EXCEPTION", sql_codigo, re.I), (
            "a migration precisa RECUSAR a forma antiga, não passar por cima dela"
        )

    def test_a_guarda_olha_a_coluna_funil(self, sql_codigo):
        # É a coluna `funil` que distingue as duas formas — checar só a existência
        # da tabela não veria a diferença, que é justamente o buraco.
        bloco = sql_codigo[:sql_codigo.upper().find("CREATE TABLE")]
        assert "information_schema.columns" in bloco.lower()
        assert "funil" in bloco

    def test_a_guarda_nao_apaga_nada(self, sql_codigo):
        # A trava RECUSA; quem apaga é o humano, com as tabelas vazias à vista.
        # (`test_nao_tem_comando_destrutivo` já cobre o arquivo inteiro; aqui o
        # ponto é que o bloco NOVO não abriu exceção a essa regra.)
        bloco = sql_codigo[:sql_codigo.upper().find("CREATE TABLE")]
        for proibido in (r"DROP\s+TABLE", r"TRUNCATE", r"DELETE\s+FROM"):
            assert not re.search(proibido, bloco, re.I), proibido


class TestMigrationNasceVazia:
    def test_nao_tem_insert(self, sql_codigo):
        # "Nasce vazia" é literal: semear a tabela com os valores do código faria o
        # banco virar a origem, e um redeploy passaria a brigar com a tela.
        assert not re.search(r"\bINSERT\s+INTO\b", sql_codigo, re.I)

    @pytest.mark.parametrize("comando", [r"DROP\s+TABLE", r"TRUNCATE", r"DELETE\s+FROM"])
    def test_nao_tem_comando_destrutivo(self, sql_codigo, comando):
        assert not re.search(comando, sql_codigo, re.I), comando

    def test_nao_toca_em_outras_tabelas(self, sql_codigo):
        alvos = set(re.findall(
            r"(?:CREATE TABLE(?: IF NOT EXISTS)?|ALTER TABLE)\s+(\w+)", sql_codigo, re.I
        ))
        assert alvos <= {"followup_joao_toque", "followup_joao_cadencia"}, alvos

    def test_nao_mexe_em_follow_up_jobs(self, sql_codigo):
        # O caminho `standard` da ValerIA é o único follow-up que funciona em
        # produção (8.140 jobs). Esta migration não encosta nele.
        assert "follow_up_jobs" not in sql_codigo


class TestMigrationReexecutavel:
    def test_toda_criacao_e_if_not_exists(self, sql_codigo):
        criacoes = re.findall(r"CREATE\s+(?:UNIQUE\s+)?(TABLE|INDEX)\s+(IF NOT EXISTS)?",
                              sql_codigo, re.I)
        assert criacoes
        for tipo, guarda in criacoes:
            assert guarda, tipo

    def test_as_policies_sao_recriadas_com_drop_antes(self, sql_codigo):
        assert len(re.findall(r"DROP POLICY IF EXISTS", sql_codigo, re.I)) == \
            len(re.findall(r"CREATE POLICY", sql_codigo, re.I))


class TestMigrationSeguranca:
    @pytest.mark.parametrize("tabela", ["followup_joao_toque", "followup_joao_cadencia"])
    def test_liga_rls_nas_duas_tabelas(self, sql_codigo, tabela):
        assert re.search(
            rf"ALTER TABLE\s+{tabela}\s+ENABLE ROW LEVEL SECURITY", sql_codigo, re.I
        ), tabela

    def test_recarrega_o_cache_do_postgrest(self, sql_codigo):
        # Sem isto o PostgREST responde PGRST205 para tabela nova, e a tela abre
        # vazia sem erro visível.
        assert "NOTIFY pgrst" in sql_codigo


# ═══════════════════════════════════════════════════════════════════════════════
# 7. A migration dos AJUSTES GLOBAIS (texto — a suíte não tem banco)
# ═══════════════════════════════════════════════════════════════════════════════
# As duas chaves que `followup_joao_ajustes` aceita (spec 2026-09-26 §3.5). O motor
# as lê por `AJUSTES_PADRAO` em `app/follow_up/service.py` (outro lote) — aqui elas
# são fixadas do lado do BANCO, que é o lado que este arquivo possui. Uma chave que
# exista de um lado só é configuração que a tela grava e o motor nunca lê.
CHAVES_DE_AJUSTE = ("teto_diario_disparos", "adiamento_estoque_dias")


class TestMigrationDosAjustesCabecalho:
    def test_o_arquivo_existe_no_lugar_certo(self):
        assert SQL_AJUSTES.exists()
        assert SQL_AJUSTES.parent.name == "migrations"

    def test_avisa_que_nao_e_aplicada_pelo_deploy(self, sql_ajustes):
        cabecalho = sql_ajustes[:2500]
        assert "NAO E APLICADA PELO DEPLOY" in cabecalho
        assert "SQL editor do Supabase" in cabecalho
        assert "revisada por um humano" in cabecalho
        assert "Nenhum agente de IA" in cabecalho

    def test_aponta_para_o_spec_da_esteira_de_reposicao(self, sql_ajustes):
        assert "2026-09-26-esteira-reposicao-design.md" in sql_ajustes

    def test_declara_que_a_tabela_nasce_vazia(self, sql_ajustes):
        assert "vazia" in sql_ajustes.lower()

    def test_diz_que_reexecutar_e_seguro(self, sql_ajustes):
        assert "Reexecutar" in sql_ajustes

    def test_documenta_os_dois_defaults_de_codigo(self, sql_ajustes):
        # O humano que aplica precisa saber o que a tabela vazia significa: 100 e 30
        # são os números que valem enquanto ninguém gravar nada.
        assert "100" in sql_ajustes and "30" in sql_ajustes


class TestMigrationDosAjustesEIndependente:
    """A independência é o requisito (spec §3.5), e é verificável no texto.

    A outra migration deste motor (18/09) carrega uma pré-condição manual — duas
    tabelas na forma antiga que precisam ser apagadas antes — e nunca foi aplicada.
    Acoplar esta àquela faria um número que o dono quer editar esperar por um passo
    manual sem nenhuma razão técnica. As duas podem ser aplicadas em qualquer ordem.
    """

    @pytest.mark.parametrize("estranho", [
        "followup_joao_toque", "followup_joao_cadencia", "20260918",
    ])
    def test_nao_referencia_a_outra_migration_nem_as_tabelas_dela(
        self, sql_ajustes, estranho,
    ):
        assert estranho not in sql_ajustes, estranho

    def test_nao_tem_pre_condicao_nem_guarda_que_levante(self, sql_ajustes_codigo):
        # Sem `RAISE EXCEPTION` de pré-condição: não há forma antiga a recusar, e
        # uma guarda aqui só poderia recusar por um motivo que não existe.
        assert "RAISE EXCEPTION" not in sql_ajustes_codigo.upper()

    def test_nao_toca_em_outras_tabelas(self, sql_ajustes_codigo):
        alvos = set(re.findall(
            r"(?:CREATE TABLE(?: IF NOT EXISTS)?|ALTER TABLE)\s+(\w+)",
            sql_ajustes_codigo, re.I,
        ))
        assert alvos == {"followup_joao_ajustes"}, alvos

    def test_nao_mexe_em_follow_up_jobs(self, sql_ajustes_codigo):
        # O caminho `standard` da ValerIA é o único follow-up que funciona em
        # produção (8.140 jobs). Esta migration não encosta nele.
        assert "follow_up_jobs" not in sql_ajustes_codigo


class TestMigrationDosAjustesCriaATabela:
    def test_cria_a_tabela(self, sql_ajustes_codigo):
        assert re.search(r"CREATE TABLE IF NOT EXISTS\s+followup_joao_ajustes",
                         sql_ajustes_codigo, re.I)

    def test_a_chave_primaria_e_a_coluna_chave(self, sql_ajustes_codigo):
        assert re.search(r"PRIMARY KEY\s*\(\s*chave\s*\)", sql_ajustes_codigo, re.I)

    def test_chave_e_text_e_valor_e_integer(self, sql_ajustes_codigo):
        assert re.search(r"\bchave\s+text\s+NOT NULL", sql_ajustes_codigo, re.I)
        assert re.search(r"\bvalor\s+integer\s+NOT NULL", sql_ajustes_codigo, re.I)

    @pytest.mark.parametrize("coluna", ["atualizado_por", "updated_at"])
    def test_tem_as_colunas_de_auditoria(self, sql_ajustes_codigo, coluna):
        # Mesmo par das outras duas tabelas de configuração: quem mexeu e quando.
        assert re.search(rf"\b{coluna}\b", sql_ajustes_codigo, re.I), coluna

    def test_valor_nao_e_nullable(self, sql_ajustes_codigo):
        # Diferente das tabelas por-cadência, onde NULL significa "não sobreposto":
        # aqui quem diz isso é a AUSÊNCIA DA LINHA. Uma linha com valor NULL seria
        # um terceiro estado sem significado declarado.
        assert not re.search(r"\bvalor\s+integer\s*,", sql_ajustes_codigo, re.I)


class TestMigrationDosAjustesTravaAsChaves:
    def test_tem_check_de_chave_valida(self, sql_ajustes_codigo):
        assert re.search(r"CHECK\s*\(\s*\n?\s*chave IN", sql_ajustes_codigo, re.I)

    @pytest.mark.parametrize("chave", CHAVES_DE_AJUSTE)
    def test_o_check_aceita_a_chave(self, sql_ajustes_codigo, chave):
        assert f"'{chave}'" in sql_ajustes_codigo, chave

    def test_o_check_nao_aceita_chave_a_mais_nem_a_menos(self, sql_ajustes_codigo):
        # Uma chave a mais no banco é linha que a tela grava e o motor nunca lê: a
        # tela mostraria o valor novo e o motor seguiria com o antigo, que é o pior
        # modo de falha de uma tela de configuração.
        bloco = re.search(r"chave IN\s*\(([^)]*)\)", sql_ajustes_codigo, re.I)
        assert bloco, "CHECK de chave válida não encontrado"
        achadas = set(re.findall(r"'([a-z_]+)'", bloco.group(1)))
        assert achadas == set(CHAVES_DE_AJUSTE), achadas

    def test_tem_check_de_valor_maior_ou_igual_a_um(self, sql_ajustes_codigo):
        # Zero tem significados perigosos e DIFERENTES nas duas chaves: teto 0 para
        # o motor sem avisar ninguém; adiamento 0 faz o botão "Ainda tenho estoque"
        # não adiar nada, e o toque seguinte sai por cima de quem acabou de dizer
        # que não precisa.
        assert re.search(r"CHECK\s*\(\s*valor\s*>=\s*1\s*\)", sql_ajustes_codigo, re.I)

    def test_nao_aceita_zero_por_default_de_coluna(self, sql_ajustes_codigo):
        assert not re.search(r"valor\s+integer[^,]*DEFAULT\s+0", sql_ajustes_codigo, re.I)


class TestMigrationDosAjustesNasceVazia:
    def test_nao_tem_insert(self, sql_ajustes_codigo):
        # "Nasce vazia" é literal: semear a tabela com os defaults do código faria o
        # BANCO virar a origem, e um redeploy passaria a brigar com a tela.
        assert not re.search(r"\bINSERT\s+INTO\b", sql_ajustes_codigo, re.I)

    @pytest.mark.parametrize("comando", [r"DROP\s+TABLE", r"TRUNCATE", r"DELETE\s+FROM",
                                         r"UPDATE\s+\w+\s+SET"])
    def test_nao_tem_comando_destrutivo(self, sql_ajustes_codigo, comando):
        # `UPDATE ... SET`, e não `\bUPDATE\b`: o arquivo declara legitimamente um
        # trigger `BEFORE UPDATE ON followup_joao_ajustes`.
        assert not re.search(comando, sql_ajustes_codigo, re.I), comando


class TestMigrationDosAjustesSegurancaEReexecucao:
    def test_toda_criacao_e_if_not_exists(self, sql_ajustes_codigo):
        criacoes = re.findall(r"CREATE\s+(?:UNIQUE\s+)?(TABLE|INDEX)\s+(IF NOT EXISTS)?",
                              sql_ajustes_codigo, re.I)
        assert criacoes
        for tipo, guarda in criacoes:
            assert guarda, tipo

    def test_as_policies_sao_recriadas_com_drop_antes(self, sql_ajustes_codigo):
        assert len(re.findall(r"DROP POLICY IF EXISTS", sql_ajustes_codigo, re.I)) == \
            len(re.findall(r"CREATE POLICY", sql_ajustes_codigo, re.I))

    def test_liga_rls(self, sql_ajustes_codigo):
        assert re.search(
            r"ALTER TABLE\s+followup_joao_ajustes\s+ENABLE ROW LEVEL SECURITY",
            sql_ajustes_codigo, re.I,
        )

    def test_tem_trigger_de_updated_at_reusando_a_funcao_do_schema(
        self, sql_ajustes_codigo,
    ):
        # `public.set_updated_at()` já existe (002_crm_enrichment.sql) e é usada por
        # quotes/deals. Uma segunda versão da mesma regra divergiria.
        assert re.search(r"DROP TRIGGER IF EXISTS\s+followup_joao_ajustes_set_updated_at",
                         sql_ajustes_codigo, re.I)
        assert re.search(r"BEFORE UPDATE ON followup_joao_ajustes", sql_ajustes_codigo, re.I)
        assert "public.set_updated_at()" in sql_ajustes_codigo

    def test_recarrega_o_cache_do_postgrest(self, sql_ajustes_codigo):
        # Sem isto o PostgREST responde PGRST205 para tabela nova, e a tela abre sem
        # os campos novos, sem erro visível.
        assert "NOTIFY pgrst" in sql_ajustes_codigo


# ═══════════════════════════════════════════════════════════════════════════════
# 8. O backfill dos 672 cards de "Já chamado" (texto — a suíte não tem banco)
# ═══════════════════════════════════════════════════════════════════════════════
PIPELINE_REPOSICAO_ATACADO = "79e35e6b-01d1-482a-bdf0-64c733ff1ca4"
PIPELINE_REPOSICAO_PRIVATE_LABEL = "9c027143-72f6-42d6-861f-a494ba5bbb4f"


def _instrucoes_update(codigo: str) -> list:
    """Os UPDATE executáveis do arquivo, um por instrução, na ordem em que estão.

    Divide por `;` e fica com os pedaços que COMEÇAM em UPDATE. Os blocos `DO $$`
    também têm `;` dentro e viram pedaços, mas nenhum deles começa em UPDATE — e é
    justamente isso que se quer contar aqui: as instruções que ESCREVEM.
    """
    return [
        pedaco.strip()
        for pedaco in codigo.split(";")
        if re.match(r"^\s*UPDATE\b", pedaco, re.I)
    ]


class TestBackfillAvisoDeSeguranca:
    def test_o_arquivo_existe_no_lugar_certo(self):
        assert SQL_BACKFILL.exists()
        assert SQL_BACKFILL.parent.name == "scripts"

    def test_avisa_que_nao_deve_ser_executado_sem_autorizacao(self, sql_backfill):
        cabecalho = sql_backfill[:1200]
        assert "NÃO EXECUTAR SEM AUTORIZAÇÃO EXPLÍCITA DO DONO" in cabecalho
        assert "PRODUÇÃO" in cabecalho
        assert "Nenhum" in cabecalho and "agente de IA" in cabecalho

    def test_nao_e_migration(self, sql_backfill_codigo):
        # Correção pontual de DADO, descartável depois de aplicada uma vez — não
        # pertence ao histórico permanente de schema que `supabase/migrations/`
        # registra. A prova no texto: não cria nem altera estrutura NENHUMA. A única
        # tabela que ele cria é TEMP e morre no COMMIT.
        assert SQL_BACKFILL.parent.name != "migrations"
        assert not re.search(r"ALTER\s+TABLE", sql_backfill_codigo, re.I)
        criacoes = re.findall(r"CREATE\s+(TEMP\s+)?TABLE", sql_backfill_codigo, re.I)
        assert criacoes and all(c.strip() for c in criacoes), criacoes

    def test_explica_o_trigger_pelo_nome(self, sql_backfill):
        # É o trigger que obriga as duas instruções a existirem. Quem ler o arquivo
        # sem entender isso vai "simplificar" para um UPDATE só.
        assert "trg_update_deal_entered_stage_at" in sql_backfill
        assert "entered_stage_at" in sql_backfill


class TestBackfillSaoDuasInstrucoes:
    """O coração do arquivo (spec §5): uma instrução só ZERARIA o relógio.

    `trg_update_deal_entered_stage_at` é um BEFORE UPDATE que faz
    `NEW.entered_stage_at = now()` sempre que `stage_id` OU `stage` muda. Sendo
    BEFORE, ele sobrescreve o valor que a própria instrução passou — mover e
    restaurar a data juntos não funciona, e o sintoma seria os 672 esperando mais 45
    dias numa coluna onde ninguém os procura.
    """

    def test_sao_exatamente_dois_updates(self, sql_backfill_codigo):
        assert len(_instrucoes_update(sql_backfill_codigo)) == 2

    def test_a_primeira_move_as_duas_colunas_de_etapa(self, sql_backfill_codigo):
        # `stage_id` é a verdade do Kanban; `stage` é o texto legado que caminhos
        # antigos ainda leem (`_ACTIVE_DEAL_STAGES`, leads/service.py). Escrever só
        # uma deixa as duas discordando sobre onde o card está.
        primeira = _instrucoes_update(sql_backfill_codigo)[0]
        assert re.search(r"\bstage_id\s*=", primeira, re.I)
        assert re.search(r"\bstage\s*=", primeira, re.I)

    def test_a_primeira_manda_o_card_para_cliente_ativo_resolvido_por_key(
        self, sql_backfill_codigo,
    ):
        # Por KEY, nunca por rótulo: `pipeline_stages.label` é editável na tela por
        # qualquer operador do CRM.
        primeira = _instrucoes_update(sql_backfill_codigo)[0]
        assert "'novo'" in primeira
        assert re.search(r"key\s*=\s*'novo'", primeira, re.I)

    def test_a_segunda_devolve_o_relogio(self, sql_backfill_codigo):
        segunda = _instrucoes_update(sql_backfill_codigo)[1]
        assert re.search(r"entered_stage_at\s*=", segunda, re.I)

    def test_a_segunda_NAO_toca_em_etapa_e_e_isso_que_preserva_o_relogio(
        self, sql_backfill_codigo,
    ):
        """A asserção mais importante deste arquivo de teste.

        Acrescentar `stage_id` ou `stage` ao SET da segunda instrução faria o
        trigger disparar de novo e carimbar `now()` por cima da data restaurada —
        desfazendo silenciosamente o trabalho inteiro. O arquivo continuaria
        "rodando com sucesso".
        """
        segunda = _instrucoes_update(sql_backfill_codigo)[1]
        corpo = segunda[:segunda.upper().find("WHERE")] if "WHERE" in segunda.upper() \
            else segunda
        assert not re.search(r"\bstage_id\s*=", corpo, re.I)
        assert not re.search(r"\bstage\s*=", corpo, re.I)

    def test_o_relogio_e_capturado_antes_de_qualquer_escrita(self, sql_backfill_codigo):
        # Depois do primeiro UPDATE o valor original não existe mais em lugar
        # nenhum: o trigger já o substituiu. A cópia tem de vir antes.
        pos_temp = sql_backfill_codigo.upper().find("CREATE TEMP TABLE")
        pos_update = sql_backfill_codigo.upper().find("UPDATE DEALS")
        assert pos_temp != -1 and pos_update != -1
        assert pos_temp < pos_update

    def test_as_duas_rodam_na_mesma_transacao(self, sql_backfill_codigo):
        # Meio caminho é o pior resultado possível aqui: os cards movidos com o
        # relógio zerado, esperando 45 dias numa coluna onde ninguém os procura.
        assert re.search(r"^\s*BEGIN\s*;\s*$", sql_backfill_codigo, re.I | re.M)
        assert re.search(r"^\s*COMMIT\s*;\s*$", sql_backfill_codigo, re.I | re.M)
        pos_begin = sql_backfill_codigo.upper().find("\nBEGIN;")
        pos_commit = sql_backfill_codigo.upper().find("\nCOMMIT;")
        assert pos_begin != -1 and pos_commit > pos_begin
        for instrucao in _instrucoes_update(sql_backfill_codigo):
            pos = sql_backfill_codigo.find(instrucao[:40])
            assert pos_begin < pos < pos_commit, instrucao[:60]


class TestBackfillEscopoGuardado:
    def test_so_o_funil_de_reposicao_atacado(self, sql_backfill_codigo):
        assert PIPELINE_REPOSICAO_ATACADO in sql_backfill_codigo

    def test_private_label_nao_entra(self, sql_backfill):
        # Medido em 26/09/2026: Reposição Private Label tem 0 cards em "Já chamado".
        # Um UUID dele no arquivo seria escopo que ninguém pediu.
        assert PIPELINE_REPOSICAO_PRIVATE_LABEL not in sql_backfill

    def test_nenhum_outro_funil_do_joao_aparece(self, sql_backfill):
        for codigo, uuid in PIPELINES.items():
            if codigo == "reposicao_atacado":
                continue
            assert uuid not in sql_backfill, codigo

    def test_so_cards_hoje_em_ja_chamado(self, sql_backfill_codigo):
        # Por KEY (`chamado_reposicao`, e NÃO `ja_chamado` — 20260910:34).
        assert "'chamado_reposicao'" in sql_backfill_codigo
        assert "'ja_chamado'" not in sql_backfill_codigo

    def test_so_cards_com_45_dias_ou_mais(self, sql_backfill_codigo):
        assert re.search(r"entered_stage_at\s*<=\s*now\(\)\s*-\s*interval\s*'45 days'",
                         sql_backfill_codigo, re.I)

    def test_ignora_card_sem_relogio(self, sql_backfill_codigo):
        # `entered_stage_at IS NULL` é card que nunca teve o relógio preenchido —
        # não há o que preservar, e o filtro de 45 dias não o alcançaria mesmo.
        assert re.search(r"entered_stage_at IS NOT NULL", sql_backfill_codigo, re.I)

    def test_o_funil_e_conferido_nas_duas_pontas(self, sql_backfill_codigo):
        # `deals.pipeline_id` E o `pipeline_id` da etapa: card com etapa de outro
        # funil existe neste banco, e uma só das duas o moveria para o lugar errado.
        assert len(re.findall(re.escape(PIPELINE_REPOSICAO_ATACADO),
                              sql_backfill_codigo)) >= 4

    def test_tem_guarda_que_aborta_se_o_alvo_nao_bater(self, sql_backfill_codigo):
        assert "RAISE EXCEPTION" in sql_backfill_codigo.upper()

    def test_a_guarda_nao_apaga_nada(self, sql_backfill_codigo):
        for proibido in (r"DROP\s+TABLE\s+deals", r"TRUNCATE", r"DELETE\s+FROM"):
            assert not re.search(proibido, sql_backfill_codigo, re.I), proibido


class TestBackfillNaoFazMaisDoQueDeve:
    def test_nao_cria_nem_apaga_card(self, sql_backfill_codigo):
        assert not re.search(r"INSERT\s+INTO\s+deals", sql_backfill_codigo, re.I)
        assert not re.search(r"DELETE\s+FROM", sql_backfill_codigo, re.I)

    def test_a_unica_tabela_escrita_e_deals(self, sql_backfill_codigo):
        alvos = {m.lower() for m in re.findall(r"UPDATE\s+(\w+)",
                                               sql_backfill_codigo, re.I)}
        assert alvos == {"deals"}, alvos

    @pytest.mark.parametrize("tabela", ["follow_up_jobs", "campaigns", "leads", "sales"])
    def test_nao_encosta_nas_tabelas_que_nao_sao_dele(self, sql_backfill_codigo, tabela):
        # Em especial `follow_up_jobs`: o caminho `standard` da ValerIA é o único
        # follow-up que funciona em produção (8.140 jobs).
        assert not re.search(rf"(UPDATE|INSERT INTO|DELETE FROM)\s+{tabela}\b",
                             sql_backfill_codigo, re.I), tabela

    def test_nao_liga_esteira_nenhuma(self, sql_backfill_codigo):
        # Tudo continua nascendo desligado: este arquivo move card, não configura
        # motor. Uma linha em `followup_joao_cadencia` aqui ligaria a esteira junto
        # com o backfill, e os 672 sairiam de uma vez.
        assert "followup_joao_cadencia" not in sql_backfill_codigo
        assert "followup_joao_ajustes" not in sql_backfill_codigo

    def test_a_temporaria_some_no_commit(self, sql_backfill_codigo):
        assert re.search(r"CREATE TEMP TABLE\s+\w+\s+ON COMMIT DROP",
                         sql_backfill_codigo, re.I)


class TestBackfillConferencia:
    # Os cabeçalhos das DUAS seções, com o `-- ` que só o banner tem: o bloco "COMO
    # APLICAR" no topo cita os dois nomes entre aspas, e um `find` solto acharia a
    # citação em vez da seção — provando a ordem errada e passando por engano.
    BANNER_ANTES = "-- SELECT DE CONFERÊNCIA — ANTES"
    BANNER_DEPOIS = "-- SELECT DE CONFERÊNCIA — DEPOIS"

    def test_tem_select_de_conferencia_antes_e_depois(self, sql_backfill):
        assert self.BANNER_ANTES in sql_backfill
        assert self.BANNER_DEPOIS in sql_backfill

    def test_o_select_de_antes_vem_antes_do_begin(self, sql_backfill):
        # Rodar sozinho e LER o resultado é o passo 1 de aplicar este arquivo.
        assert sql_backfill.find(self.BANNER_ANTES) < \
            sql_backfill.upper().find("\nBEGIN;")

    def test_o_select_de_depois_vem_depois_do_commit(self, sql_backfill):
        assert sql_backfill.find(self.BANNER_DEPOIS) > \
            sql_backfill.upper().find("\nCOMMIT;")

    def test_registra_os_numeros_medidos(self, sql_backfill):
        # 672 de 698 em Reposição Atacado, medidos em 26/09/2026. Sem o número no
        # arquivo, quem aplicar daqui a um mês não tem com o que comparar.
        assert "672" in sql_backfill
        assert "698" in sql_backfill
        assert "26/09/2026" in sql_backfill

    def test_confere_que_o_relogio_sobreviveu(self, sql_backfill):
        # A conferência que importa: se todos entraram na etapa "hoje", o trigger
        # venceu e a segunda instrução não fez efeito.
        assert "entraram_hoje_em_cliente_ativo" in sql_backfill

    def test_tem_plano_de_rollback(self, sql_backfill):
        assert "ROLLBACK" in sql_backfill.upper()


class TestNaoInvadeOTerritorioDaOutraTask:
    def test_a_task_f1_nao_escreve_no_scheduler(self):
        # Disciplina do plano: F1/F2/F3/F4 rodam disjuntos POR ARQUIVO. O handler
        # (`_process_joao_touch`) é do scheduler; este módulo só declara.
        assert "scheduler" not in MODULO.read_text(encoding="utf-8").lower()

    @pytest.mark.parametrize("proibido", ["get_supabase", "httpx", "requests", "async def"])
    def test_o_modulo_nao_faz_io(self, proibido):
        # Config-as-code, igual `cadence.py`: função pura, sem Supabase, sem rede.
        assert proibido not in MODULO.read_text(encoding="utf-8")
