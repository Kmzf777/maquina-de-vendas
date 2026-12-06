"""Consertos de plano nos acertos retroativos (S2, 05/12/2026; validação de 04/12, anexo E).

1. `cards` por DATA FIXA. Com `--dias 30` a janela andava com o tempo: a decisão 11 (30/11)
   cobria os repasses desde 31/10, e em 04/12 38 leads de 31/10 a 04/11 já ficariam sem card.
2. Simulação GUARDADA: `--saida` grava, por lead, o que seria escrito e o valor de antes. Sem
   isso o acerto de segmento e responsável não tinha como ser desfeito.
3. Venda com kit degustação não fecha card no acerto acumulado (decisões G1 e E2).
4. Os scripts rodam FORA da imagem: `backend/.dockerignore` exclui `scripts/`, então "dentro do
   contêiner da API" não funcionava. `scripts/f8/acerto.sh` copia a pasta e executa.
5. O lote "Em atenção → Perdido" guarda o `stage` de cada card e o desfazer devolve esse valor
   (antes gravava `stage='novo'`; o original é `em_atencao` em 631 de 634 cards).
"""
import json
import os
import re
import shlex
import subprocess
from pathlib import Path

import pytest

from scripts import crm_f2_conserto_repasse_botoes as conserto
from scripts import f8_fechar_cards_de_quem_comprou as fechar
from tests.diferencial_conversas.arnes import _Banco, _semear

RAIZ = Path(__file__).resolve().parents[2]
F8 = RAIZ / "scripts" / "f8"
JOAO_ATACADO = "9706a14a-3d9a-413b-bceb-26838fc2cc45"
MARCADOR = "[encaminhar_humano] Lead encaminhado ao vendedor João (bot de botões da ValerIA: lead pediu atendimento do vendedor)"


def _banco_com_repasses(*datas):
    """Um lead por data de repasse, cada um com conversa de ramo atacado e sem card."""
    banco = _Banco()
    _semear(banco)
    t = banco.tabelas
    for n, data in enumerate(datas, start=1):
        lead, conv = f"lead-{n}", f"conv-{n}"
        t["leads"].append({"id": lead, "phone": f"55349999{n:05d}", "name": f"Lead {n}", "segmento": None,
                           "assigned_to": None, "opt_out": False, "metadata": {}, "stage": "pending"})
        t["conversations"].append({"id": conv, "lead_id": lead, "flow_state": {"flow": "valeria_botoes_v1",
                                                                                "ramo": "atacado", "node": "T_HANDOFF"}})
        t["messages"].append({"id": f"m-{n}", "lead_id": lead, "conversation_id": conv, "role": "system",
                              "content": MARCADOR, "created_at": data})
    return banco


@pytest.fixture(autouse=True)
def _chave_do_card_devolvida(monkeypatch):
    # `cmd_cards` e `cmd_presos` ligam `VALERIA_REPASSE_CRIA_CARD` no processo (é um script de uma
    # rodada só). Na suíte isso vazaria para os testes seguintes: o monkeypatch devolve o valor.
    monkeypatch.setenv("VALERIA_REPASSE_CRIA_CARD", os.environ.get("VALERIA_REPASSE_CRIA_CARD", "off"))


@pytest.fixture
def sem_card(monkeypatch):
    monkeypatch.setattr(conserto, "_funil_do_card", lambda _sb, _lead_id: None)


# ── 1. cards por data fixa ───────────────────────────────────────────────────────────

def test_o_corte_padrao_dos_cards_e_a_data_da_decisao():
    assert conserto.DESDE_CARDS == "2026-10-31"


def test_cards_usa_data_fixa_e_nao_depende_de_hoje(sem_card):
    banco = _banco_com_repasses("2026-10-30T23:00:00+00:00",    # 30/10 20h em Brasília: fora
                                "2026-10-31T03:00:00+00:00",    # 31/10 00h em Brasília: entra
                                "2026-11-20T12:00:00+00:00")
    conta = conserto.cmd_cards(banco, aplicar=False, desde="2026-10-31")
    assert conta["cria card em 'João - Atacado'"] == 2
    assert sum(n for chave, n in conta.items() if "antes de 31/10/2026" in chave) == 1


def test_cards_com_outra_data_muda_o_corte(sem_card):
    banco = _banco_com_repasses("2026-10-31T03:00:00+00:00", "2026-11-20T12:00:00+00:00")
    conta = conserto.cmd_cards(banco, aplicar=False, desde="2026-11-15")
    assert conta["cria card em 'João - Atacado'"] == 1


def test_a_linha_de_comando_nao_aceita_mais_dias_e_aceita_desde(monkeypatch, sem_card, capsys):
    banco = _banco_com_repasses("2026-11-20T12:00:00+00:00")
    monkeypatch.setattr(conserto, "_sb", lambda: banco)
    with pytest.raises(SystemExit):
        conserto.main(["cards", "--dias", "30"])
    capsys.readouterr()
    assert conserto.main(["cards", "--desde", "2026-10-31"]) == 0
    assert "SIMULAÇÃO" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        conserto.main(["cards", "--desde", "31/10/2026"])


# ── 2. simulação guardada ────────────────────────────────────────────────────────────

def test_segmento_grava_a_simulacao_com_o_valor_de_antes(monkeypatch, tmp_path):
    banco = _banco_com_repasses("2026-11-20T12:00:00+00:00", "2026-11-21T12:00:00+00:00")
    banco.tabelas["leads"][1]["segmento"] = "private_label"      # só falta o responsável
    monkeypatch.setattr(conserto, "_sb", lambda: banco)
    monkeypatch.setattr(conserto, "_responsavel_do_segmento", lambda _segmento: "VENDEDOR-1")
    saida = tmp_path / "segmento.jsonl"
    assert conserto.main(["segmento", "--saida", str(saida)]) == 0
    linhas = [json.loads(l) for l in saida.read_text(encoding="utf-8").splitlines()]
    assert {l["lead_id"]: (l["antes"], l["grava"]) for l in linhas} == {
        "lead-1": ({"segmento": None, "assigned_to": None}, {"segmento": "atacado", "assigned_to": "VENDEDOR-1"}),
        "lead-2": ({"assigned_to": None}, {"assigned_to": "VENDEDOR-1"}),
    }
    assert all(l["comando"] == "segmento" and l["aplicado"] is False for l in linhas)
    # simulação: nada foi gravado no banco
    assert [l["segmento"] for l in banco.tabelas["leads"]] == [None, "private_label"]


def test_cards_grava_a_simulacao(monkeypatch, sem_card, tmp_path):
    banco = _banco_com_repasses("2026-11-20T12:00:00+00:00")
    monkeypatch.setattr(conserto, "_sb", lambda: banco)
    saida = tmp_path / "cards.jsonl"
    conserto.main(["cards", "--saida", str(saida)])
    linhas = [json.loads(l) for l in saida.read_text(encoding="utf-8").splitlines()]
    assert [(l["lead_id"], l["acao"], l["aplicado"]) for l in linhas] == [
        ("lead-1", "cria card em 'João - Atacado'", False)]


# ── 3. venda só de kit não fecha card no acumulado ───────────────────────────────────

def _banco_de_vendas(itens_por_venda):
    banco = _Banco()
    _semear(banco)
    t = banco.tabelas
    novo = next(e["id"] for e in t["pipeline_stages"] if e["pipeline_id"] == JOAO_ATACADO and e["key"] == "novo")
    t["sales"], t["sale_items"] = [], []
    for n, itens in enumerate(itens_por_venda, start=1):
        t["deals"].append({"id": f"D{n}", "lead_id": f"L{n}", "pipeline_id": JOAO_ATACADO, "stage_id": novo,
                           "closed_at": None, "created_at": "2026-11-01T00:00:00+00:00"})
        t["sales"].append({"id": f"S{n}", "lead_id": f"L{n}", "deal_id": None, "value": 100 * n,
                           "status": "registrada", "sold_at": "2026-11-10T12:00:00+00:00"})
        t["sale_items"] += [{"id": f"I{n}{i}", "sale_id": f"S{n}", "bling_product_id": pid, "descricao": "x"}
                            for i, pid in enumerate(itens)]
    return banco


def test_acerto_acumulado_pula_toda_venda_que_tenha_kit(monkeypatch):
    banco = _banco_de_vendas([[123], [16637692216], [16637692216, 123], [16536419853], []])
    monkeypatch.setattr(fechar, "get_supabase", lambda: banco)
    assert sorted(c["sale_id"] for c in fechar.candidatos()) == ["S1", "S4", "S5"]


def test_com_kit_e_pedido_o_card_fecha_pelo_pedido(monkeypatch):
    banco = _banco_de_vendas([[16637692216]])
    banco.tabelas["sales"].append({"id": "S-PEDIDO", "lead_id": "L1", "deal_id": None, "value": 900,
                                   "status": "registrada", "sold_at": "2026-11-05T12:00:00+00:00"})
    banco.tabelas["sale_items"].append({"id": "IP", "sale_id": "S-PEDIDO", "bling_product_id": 123, "descricao": "x"})
    monkeypatch.setattr(fechar, "get_supabase", lambda: banco)
    assert [(c["sale_id"], c["valor"]) for c in fechar.candidatos()] == [("S-PEDIDO", 900.0)]


# ── 4. rodar fora da imagem ──────────────────────────────────────────────────────────

def test_a_imagem_continua_sem_a_pasta_de_scripts():
    assert "scripts/" in (RAIZ / "backend" / ".dockerignore").read_text(encoding="utf-8").splitlines()


def test_existe_o_executor_que_leva_os_scripts_ao_conteiner():
    texto = (F8 / "acerto.sh").read_text(encoding="utf-8")
    assert "docker cp" in texto and "backend/scripts" in texto
    assert "PYTHONPATH" in texto and "python -m scripts." in texto
    assert "set -euo pipefail" in texto
    # a saída de toda rodada fica guardada, e o padrão é simulação
    assert "tee" in texto and "--aplicar" in texto


@pytest.mark.parametrize("arquivo", ["crm_f2_conserto_repasse_botoes.py", "f8_fechar_cards_de_quem_comprou.py",
                                     "f8_alertas_auto_resolver.py"])
def test_os_scripts_nao_mandam_mais_rodar_dentro_do_conteiner_sem_copiar(arquivo):
    texto = (RAIZ / "backend" / "scripts" / arquivo).read_text(encoding="utf-8")
    assert "scripts/f8/acerto.sh" in texto
    assert "dentro do container da API" not in texto


# ── 5. lote "Em atenção": o desfazer devolve o stage certo ───────────────────────────

LOTE = F8 / "arquivar_em_atencao.sql"
DESFAZER = F8 / "desfazer_arquivar_em_atencao.sql"


def _sem_comentarios(sql: str) -> str:
    return "\n".join(l for l in sql.splitlines() if not l.lstrip().startswith("--"))


def test_o_lote_guarda_o_estado_de_cada_card_antes_de_arquivar():
    sql = _sem_comentarios(LOTE.read_text(encoding="utf-8"))
    guarda, arquiva = sql.index("INSERT INTO public.f8_lote_em_atencao"), sql.index("UPDATE deals")
    assert guarda < arquiva, "o estado tem de ser guardado ANTES do UPDATE"
    for coluna in ("deal_id", "stage_id", "stage", "entered_stage_at"):
        assert re.search(rf"\b{coluna}\b", sql[guarda:arquiva]), coluna
    assert "ENABLE ROW LEVEL SECURITY" in sql and "REVOKE ALL" in sql
    assert sql.rstrip().endswith("ROLLBACK;"), "o lote continua terminando em simulação"


def test_o_desfazer_devolve_o_stage_guardado_e_nao_um_valor_fixo():
    assert "stage = 'novo'" not in LOTE.read_text(encoding="utf-8")
    sql = _sem_comentarios(DESFAZER.read_text(encoding="utf-8"))
    assert "stage = b.stage" in sql and "stage_id = b.stage_id" in sql
    assert "entered_stage_at = b.entered_stage_at" in sql
    assert "'novo'" not in sql
    assert sql.rstrip().endswith("ROLLBACK;")


def test_o_lote_avisa_que_so_roda_com_a_cadencia_nova():
    cabecalho = LOTE.read_text(encoding="utf-8")[:2500]
    assert "N9" in cabecalho and "cadência nova" in cabecalho


PSQL = os.environ.get("F8_PSQL", "")


@pytest.mark.skipif(not PSQL, reason="sem F8_PSQL (Postgres descartável)")
def test_no_postgres_o_card_volta_com_o_stage_e_a_data_originais():
    lead, card = "f8f8f8f8-0000-0000-0000-00000000e001", "f8f8f8f8-0000-0000-0000-00000000e0d1"

    def corpo(arquivo: Path) -> str:      # o miolo do script, sem o BEGIN/ROLLBACK dele
        return "\n".join(l for l in arquivo.read_text(encoding="utf-8").splitlines()
                         if l.strip().upper() not in ("BEGIN;", "ROLLBACK;", "COMMIT;"))
    sql = f"""
begin;
insert into public.leads (id, phone, name, created_at) values ('{lead}', '5599700099001', 'Teste S2', '2019-06-10 08:00-03');
insert into public.messages (lead_id, role, sent_by, content, created_at) values ('{lead}', 'assistant', 'seller', 'oi', '2019-06-11 08:00-03');
insert into public.deals (id, lead_id, title, pipeline_id, stage_id, stage, entered_stage_at)
  select '{card}', '{lead}', 'Teste S2', '{JOAO_ATACADO}', s.id, 'respondeu', '2019-07-01 10:00-03'
    from public.pipeline_stages s where s.pipeline_id = '{JOAO_ATACADO}' and s.key = 'em_atencao';
update public.deals set entered_stage_at = '2019-07-01 10:00-03' where id = '{card}';
{corpo(LOTE)}
select 'ARQUIVADO|' || s.key || '|' || d.stage || '|' || (d.closed_at is not null)
  from public.deals d join public.pipeline_stages s on s.id = d.stage_id where d.id = '{card}';
{corpo(DESFAZER)}
select 'DESFEITO|' || s.key || '|' || d.stage || '|' || (d.closed_at is null) || '|' || (d.lost_reason_code is null)
       || '|' || to_char(d.entered_stage_at at time zone 'America/Sao_Paulo', 'YYYY-MM-DD HH24:MI')
  from public.deals d join public.pipeline_stages s on s.id = d.stage_id where d.id = '{card}';
rollback;
"""
    r = subprocess.run(shlex.split(PSQL) + ["-X", "-q", "-A", "-t", "-v", "ON_ERROR_STOP=1"],
                       input=sql, text=True, capture_output=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr
    assert "ARQUIVADO|fechado_perdido|perdido|true" in r.stdout
    assert "DESFEITO|em_atencao|respondeu|true|true|2019-07-01 10:00" in r.stdout


# ── 6. o acerto acumulado lê em páginas (achado em produção, 06/12/2026) ─────────────
#
# A API do banco (PostgREST) devolve no máximo 1.000 linhas por consulta, peça o que pedir
# (`PGRST_DB_MAX_ROWS=1000` em produção). O script lia os cards abertos numa consulta só, com
# `.limit(5000)`: com 2.365 cards abertos, enxergou menos da metade e a simulação achou 4 cards
# em vez de 28. O dublê abaixo aplica o mesmo teto.

TETO = 1000


class _BancoComTeto(_Banco):
    def table(self, nome):
        consulta = super().table(nome)
        executar = consulta.execute

        def com_teto():
            resposta = executar()
            if consulta.acao == "select" and isinstance(getattr(resposta, "data", None), list):
                resposta.data = resposta.data[:TETO]
            return resposta
        consulta.execute = com_teto
        return consulta


def _banco_grande(n_cards, compradores, itens_por_venda=None):
    """`n_cards` leads com card aberto em João - Atacado; `compradores` = índices que têm venda."""
    banco = _BancoComTeto()
    _semear(banco)
    t = banco.tabelas
    novo = next(e["id"] for e in t["pipeline_stages"] if e["pipeline_id"] == JOAO_ATACADO and e["key"] == "novo")
    t["deals"] = [{"id": f"D{i:05d}", "lead_id": f"L{i:05d}", "pipeline_id": JOAO_ATACADO, "stage_id": novo,
                   "closed_at": None, "created_at": "2026-11-01T00:00:00+00:00"} for i in range(n_cards)]
    t["sales"] = [{"id": f"S{i:05d}", "lead_id": f"L{i:05d}", "deal_id": None, "value": 500.0,
                   "status": "registrada", "sold_at": "2026-11-10T12:00:00+00:00"} for i in compradores]
    itens_por_venda = itens_por_venda or {}
    t["sale_items"] = [{"id": f"I{i:05d}-{n}", "sale_id": f"S{i:05d}", "bling_product_id": pid, "descricao": "x"}
                       for i in compradores for n, pid in enumerate(itens_por_venda.get(i, [123]))]
    return banco


def test_o_duble_tem_o_teto_de_mil_linhas():
    banco = _banco_grande(1500, [])
    assert len(banco.table("deals").select("id").limit(5000).execute().data) == TETO


def test_acerto_acumulado_enxerga_cards_alem_das_mil_linhas(monkeypatch):
    compradores = [5, 999, 1000, 1001, 1499, 2364]
    banco = _banco_grande(2365, compradores)
    monkeypatch.setattr(fechar, "get_supabase", lambda: banco)
    achados = sorted(c["sale_id"] for c in fechar.candidatos())
    assert achados == [f"S{i:05d}" for i in compradores]


def test_acerto_acumulado_le_todos_os_itens_antes_de_decidir_se_e_kit(monkeypatch):
    # 60 vendas de 20 itens cada (1.200 linhas de itens no mesmo bloco de leads). A última tem o
    # kit no último item: com o teto, o item de kit ficava de fora e a venda fechava card.
    compradores = list(range(60))
    itens = {i: [123] * 20 for i in compradores}
    itens[59] = [123] * 19 + [16637692216]
    banco = _banco_grande(60, compradores, itens)
    monkeypatch.setattr(fechar, "get_supabase", lambda: banco)
    achados = {c["sale_id"] for c in fechar.candidatos()}
    assert "S00059" not in achados and len(achados) == 59


# ── 7. deixar vendas de fora do acerto acumulado, por decisão (06/12/2026) ───────────
#
# Na conferência à mão do acerto 4, 4 das 28 vendas pediam olho humano: 3 de kit que os quatro
# ids não reconhecem (2 lançadas à mão sem item, 1 "personalizado") e 1 venda de R$ 0,00.

def test_acerto_acumulado_deixa_de_fora_as_vendas_indicadas(monkeypatch, capsys):
    banco = _banco_de_vendas([[123], [123], [123]])
    monkeypatch.setattr(fechar, "get_supabase", lambda: banco)
    monkeypatch.setattr(fechar.sys, "argv", ["x", "--exceto", "S2, S3"])
    fechar.main()
    saida = capsys.readouterr().out
    assert "cards a fechar como Ganho: 1;" in saida and '"sale_id": "S1"' in saida
    assert "deixadas de fora por --exceto: 2" in saida
    assert '"sale_id": "S2"' not in saida


def test_exceto_com_venda_que_nao_esta_na_lista_para_tudo(monkeypatch, capsys):
    banco = _banco_de_vendas([[123]])
    monkeypatch.setattr(fechar, "get_supabase", lambda: banco)
    fechados = []
    monkeypatch.setattr(fechar.cc, "fechar_card_por_venda", lambda sale_id: fechados.append(sale_id) or {})
    monkeypatch.setattr(fechar.sys, "argv", ["x", "--aplicar", "--exceto", "NAO-EXISTE"])
    with pytest.raises(SystemExit):
        fechar.main()
    assert fechados == [], "id errado em --exceto não pode deixar o lote rodar inteiro"
