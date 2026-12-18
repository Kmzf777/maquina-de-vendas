"""S17 (15/12/2026, H116): gatilho de envio da pesquisa de perda e dos dois NPS pós-venda.

Quem entra vem das funções do banco (`pesquisa_perda_publico`, `nps_publico`); aqui está o
resto: ligar/desligar por variável de ambiente, piloto de 50 com card, limite próprio por dia
(fora do teto de 100 das cadências, como a abertura na H113), janela do João, um template por
lead por dia, canal pelo template (perda pelo João, NPS pela Valéria) e o registro da pesquisa
aberta depois do envio. Nada aqui liga sozinho: sem a variável, nem o banco é lido.
"""
from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from app.follow_up import scheduler as sched
from app.follow_up.service import JANELA_PADRAO, Janela
from app.pesquisas import envio

AGORA = datetime(2026, 12, 15, 14, 0, tzinfo=timezone.utc)  # 11h em Brasília, terça


# ── ligar ───────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("valor,ligada", [
    ("on", True), ("ON", True), ("1", True), ("true", True),
    ("off", False), ("", False), ("0", False), (None, False),
])
def test_cada_pesquisa_liga_pela_sua_variavel(valor, ligada):
    env = {} if valor is None else {"PESQUISA_PERDA_ENVIO": valor}
    assert envio.ligada(envio.TIPO_PERDA, env) is ligada
    assert envio.ligada(envio.TIPO_NPS, env) is False  # a outra continua desligada


def test_tipos_e_limites():
    assert envio.JOB_TYPES == frozenset({"pesquisa_perda", "nps_pos_venda"})
    assert envio.ENV_LIGADA == {"pesquisa_perda": "PESQUISA_PERDA_ENVIO",
                                "nps_pos_venda": "NPS_POS_VENDA_ENVIO"}
    assert envio.LIMITE_POR_DIA["pesquisa_perda"] == 25
    assert envio.LIMITE_POR_DIA["nps_pos_venda"] == 20
    assert envio.PILOTO_PERDA == 50


# ── quem sai hoje ───────────────────────────────────────────────────────────
def _cand(i, deal=True):
    return {"lead_id": f"L{i}", "deal_id": f"D{i}" if deal else None, "vendedor_id": "V",
            "segmento": "atacado", "repasse_em": f"2026-11-{30 - i:02d}T12:00:00+00:00"}


def test_piloto_so_com_card_e_no_maximo_50_no_total():
    cands = [_cand(1, deal=False), _cand(2), _cand(3), _cand(4, deal=False), _cand(5)]
    escolhidos = envio.escolher_perda(cands, ja_enviadas=0, vaga=25)
    assert [c["lead_id"] for c in escolhidos] == ["L2", "L3", "L5"]  # ordem do banco, só com card
    # faltam 2 para fechar os 50 do piloto: não passa disso, mesmo com vaga no dia
    assert len(envio.escolher_perda([_cand(i) for i in range(10)], ja_enviadas=48, vaga=25)) == 2


def test_depois_do_piloto_entra_quem_nao_tem_card_e_vale_a_vaga_do_dia():
    cands = [_cand(i, deal=i % 2 == 0) for i in range(40)]
    escolhidos = envio.escolher_perda(cands, ja_enviadas=50, vaga=25)
    assert len(escolhidos) == 25 and any(c["deal_id"] is None for c in escolhidos)
    assert envio.escolher_perda(cands, ja_enviadas=60, vaga=0) == []


def test_ocasiao_da_perda():
    assert envio.ocasiao_da_perda(0) == "piloto" and envio.ocasiao_da_perda(49) == "piloto"
    assert envio.ocasiao_da_perda(50) == "lote"


def test_template_por_tipo_e_segmento():
    assert envio.template_do(envio.TIPO_PERDA, None) == "joao_pesquisa_perda"
    assert envio.template_do(envio.TIPO_NPS, "atacado") == "valeria_nps_atacado"
    assert envio.template_do(envio.TIPO_NPS, "private_label") == "valeria_nps_private_label"
    with pytest.raises(ValueError):
        envio.template_do(envio.TIPO_NPS, "consumo")


def test_horarios_espalhados_dentro_da_janela():
    # 11h de terça: dentro da janela; um a cada 2 minutos
    hs = envio.horarios(AGORA, 3, JANELA_PADRAO)
    assert [h.isoformat() for h in hs] == [
        "2026-12-15T14:00:00+00:00", "2026-12-15T14:02:00+00:00", "2026-12-15T14:04:00+00:00"]
    # 20h: fora da janela; vai para o início da próxima (9h de quarta = 12h UTC)
    noite = datetime(2026, 12, 15, 23, 0, tzinfo=timezone.utc)
    assert envio.horarios(noite, 1, JANELA_PADRAO)[0].isoformat() == "2026-12-16T12:00:00+00:00"


def test_job_montado_para_o_despacho_e_para_o_join_do_agendador():
    job = envio.montar_job(
        envio.TIPO_NPS, lead_id="L1", conversation_id="C1", channel_id="CH-V",
        phone_number_id="PNID-V", template="valeria_nps_atacado", fire_at=AGORA,
        deal_id=None, vendedor_id=None, segmento="atacado", ocasiao="pos_venda")
    assert job["job_type"] == "nps_pos_venda" and job["status"] == "pending"
    assert (job["lead_id"], job["conversation_id"], job["channel_id"]) == ("L1", "C1", "CH-V")
    assert job["sequence"] == 1 and job["fire_at"] == AGORA.isoformat()
    md = job["metadata"]
    assert md["template_name"] == "valeria_nps_atacado" and md["phone_number_id"] == "PNID-V"
    assert md["template_variables"] == {"__params_type__": "positional", "1": "{{primeiro_nome}}"}
    assert (md["pesquisa"], md["segmento"], md["ocasiao"]) == ("nps_pos_venda", "atacado", "pos_venda")


# ── agendar (I/O com banco falso) ───────────────────────────────────────────
class _Q:
    def __init__(self, sb, tabela):
        self.sb, self.tabela, self.op, self.payload, self.filtros = sb, tabela, "select", None, []

    def select(self, *_a, **_k):
        return self

    def insert(self, payload):
        self.op, self.payload = "insert", payload
        return self

    def __getattr__(self, nome):
        def f(*a, **_k):
            self.filtros.append((nome, *a))
            return self
        return f

    def execute(self):
        self.sb.ops.append((self.tabela, self.op, self.payload, tuple(self.filtros)))
        if self.op == "insert":
            return MagicMock(data=[{"id": "J"}])
        return MagicMock(data=self.sb.dados.get(self.tabela, []), count=self.sb.contagens.get(self.tabela))


class FakeSB:
    def __init__(self, dados=None, rpc=None, contagens=None):
        self.dados, self.rpcs, self.ops, self.chamadas_rpc = dados or {}, rpc or {}, [], []
        self.contagens = contagens or {}

    def table(self, nome):
        return _Q(self, nome)

    def rpc(self, nome, params=None):
        self.chamadas_rpc.append(nome)
        return MagicMock(execute=lambda: MagicMock(data=self.rpcs.get(nome, [])))

    def inseridos(self):
        return [o[2] for o in self.ops if o[0] == "follow_up_jobs" and o[1] == "insert"]


@pytest.fixture
def ambiente(monkeypatch):
    monkeypatch.setattr(envio, "_canal_do_template",
                        lambda sb, template: ("CH-J", "PNID-J") if template.startswith("joao_") else ("CH-V", "PNID-V"))
    monkeypatch.setattr(envio, "_conversa", lambda lead_id, channel_id: {"id": f"conv-{lead_id}"})
    monkeypatch.setattr(envio, "_janela", lambda: JANELA_PADRAO)
    monkeypatch.setattr(envio, "_contar", lambda sb, tipo, dia=None: 0)


def test_desligado_nao_le_o_banco(ambiente):
    sb = FakeSB()
    assert envio.agendar_pesquisas(AGORA, sb=sb, env={}, forcar=True) == {}
    assert sb.ops == [] and sb.chamadas_rpc == []


def test_perda_ligada_agenda_o_piloto_com_card(ambiente):
    sb = FakeSB(rpc={"pesquisa_perda_publico": [_cand(1), _cand(2, deal=False), _cand(3)]})
    r = envio.agendar_pesquisas(AGORA, sb=sb, env={"PESQUISA_PERDA_ENVIO": "on"}, forcar=True)
    assert r == {"pesquisa_perda": 2}
    assert sb.chamadas_rpc == ["pesquisa_perda_publico"]  # NPS desligado: nem lido
    jobs = sb.inseridos()
    assert [j["lead_id"] for j in jobs] == ["L1", "L3"]
    assert all(j["metadata"]["ocasiao"] == "piloto" for j in jobs)
    assert jobs[0]["channel_id"] == "CH-J" and jobs[0]["metadata"]["deal_id"] == "D1"


def test_limite_do_dia_ja_gasto_nao_agenda(ambiente, monkeypatch):
    monkeypatch.setattr(envio, "_contar", lambda sb, tipo, dia=None: 25 if dia else 80)
    sb = FakeSB(rpc={"pesquisa_perda_publico": [_cand(1)]})
    assert envio.agendar_pesquisas(AGORA, sb=sb, env={"PESQUISA_PERDA_ENVIO": "on"}, forcar=True) == {
        "pesquisa_perda": 0}
    assert sb.inseridos() == []


# 17/12/2026: ligada às 16h57 de 16/12 (fora da janela), a 1ª rodada pôs 25 para 17/12; a das
# 00h03 de 17/12 contou só os jobs CRIADOS em 17/12 (zero) e pôs mais 25 para o mesmo dia. Saíram 50.
# A vaga é do dia em que o job SAI (fire_at), no relógio de São Paulo.
def test_vaga_conta_o_dia_em_que_o_job_sai_nao_o_dia_em_que_foi_criado(ambiente, monkeypatch):
    dias = []

    def contar(sb, tipo, dia=None):
        dias.append(dia)
        return 25

    monkeypatch.setattr(envio, "_contar", contar)
    tarde = datetime(2026, 12, 16, 19, 57, tzinfo=timezone.utc)  # 16h57: janela fechada, sai amanhã
    sb = FakeSB(rpc={"pesquisa_perda_publico": [_cand(1)]})
    assert envio.agendar_pesquisas(tarde, sb=sb, env={"PESQUISA_PERDA_ENVIO": "on"}, forcar=True) == {
        "pesquisa_perda": 0}
    assert sb.inseridos() == []
    dia = next(d for d in dias if d is not None)
    assert dia.astimezone(envio._SP).date().isoformat() == "2026-12-17"


def test_vaga_conta_hoje_quando_a_janela_ainda_esta_aberta(ambiente, monkeypatch):
    dias = []
    monkeypatch.setattr(envio, "_contar", lambda sb, tipo, dia=None: dias.append(dia) or 0)
    sb = FakeSB(rpc={"pesquisa_perda_publico": [_cand(1)]})
    envio.agendar_pesquisas(AGORA, sb=sb, env={"PESQUISA_PERDA_ENVIO": "on"}, forcar=True)  # 11h
    dia = next(d for d in dias if d is not None)
    assert dia.astimezone(envio._SP).date().isoformat() == "2026-12-15"


def test_contar_filtra_fire_at_do_dia_inteiro_de_sao_paulo():
    sb = FakeSB(contagens={"follow_up_jobs": 7})
    n = envio._contar(sb, "pesquisa_perda", dia=datetime(2026, 12, 17, 13, 0, tzinfo=timezone.utc))
    assert n == 7
    filtros = sb.ops[-1][3]
    assert ("gte", "fire_at", "2026-12-17T03:00:00+00:00") in filtros
    assert ("lt", "fire_at", "2026-12-18T03:00:00+00:00") in filtros
    assert ("neq", "status", "cancelled") in filtros
    assert not any(f[1] == "created_at" for f in filtros if len(f) > 1)


def test_nps_ligado_agenda_pela_valeria_com_template_do_segmento(ambiente):
    sb = FakeSB(rpc={"nps_publico": [
        {"lead_id": "A", "segmento": "atacado", "ocasiao": "pos_venda", "vendedor": "joao@x"},
        {"lead_id": "P", "segmento": "private_label", "ocasiao": "pos_venda", "vendedor": None}]})
    r = envio.agendar_pesquisas(AGORA, sb=sb, env={"NPS_POS_VENDA_ENVIO": "on"}, forcar=True)
    assert r == {"nps_pos_venda": 2}
    jobs = sb.inseridos()
    assert [j["metadata"]["template_name"] for j in jobs] == ["valeria_nps_atacado", "valeria_nps_private_label"]
    assert all(j["channel_id"] == "CH-V" and j["metadata"]["phone_number_id"] == "PNID-V" for j in jobs)


def test_sem_canal_do_template_nao_agenda(ambiente, monkeypatch):
    monkeypatch.setattr(envio, "_canal_do_template", lambda sb, template: (None, None))
    sb = FakeSB(rpc={"pesquisa_perda_publico": [_cand(1)]})
    assert envio.agendar_pesquisas(AGORA, sb=sb, env={"PESQUISA_PERDA_ENVIO": "on"}, forcar=True) == {
        "pesquisa_perda": 0}


def test_agenda_no_maximo_a_cada_10_minutos(ambiente):
    envio._ultima_agenda = None
    sb = FakeSB(rpc={"pesquisa_perda_publico": []})
    env = {"PESQUISA_PERDA_ENVIO": "on"}
    envio.agendar_pesquisas(AGORA, sb=sb, env=env)
    envio.agendar_pesquisas(AGORA.replace(minute=5), sb=sb, env=env)
    assert sb.chamadas_rpc == ["pesquisa_perda_publico"]
    envio._ultima_agenda = None


# ── envio (um job) ──────────────────────────────────────────────────────────
def _job(tipo="pesquisa_perda", **md):
    meta = {"template_name": "joao_pesquisa_perda", "phone_number_id": "PNID-J", "pesquisa": tipo,
            "deal_id": "D1", "vendedor_id": "V", "segmento": None, "ocasiao": "piloto",
            "template_variables": {"__params_type__": "positional", "1": "{{primeiro_nome}}"}}
    meta.update(md)
    return {"id": "J1", "job_type": tipo, "lead_id": "L1", "metadata": meta,
            "leads": {"id": "L1", "phone": "5534999990000", "name": "Ana Souza"}}


async def _processar(job, *, ja_hoje=False, meta=None, canal={"id": "CH-J", "provider_config": {}}):
    meta = meta or MagicMock(send_template=AsyncMock(return_value={"messages": [{"id": "wamid.1"}]}))
    with patch.object(envio, "_template_hoje", return_value=ja_hoje), \
         patch.object(envio, "_canal_por_numero", return_value=canal), \
         patch.object(envio, "MetaCloudClient", return_value=meta), \
         patch.object(envio, "_adiar_para_amanha") as adiar, \
         patch.object(envio, "_persistir") as persistir, \
         patch.object(envio, "_finalizar") as finalizar, \
         patch.object(envio, "_cancelar") as cancelar, \
         patch.object(envio.gravacao, "abrir", return_value="P1") as abrir:
        await envio.processar_pesquisa(job, AGORA)
    return dict(meta=meta, adiar=adiar, persistir=persistir, finalizar=finalizar, cancelar=cancelar,
                abrir=abrir)


async def test_envia_o_template_e_abre_a_pesquisa():
    r = await _processar(_job())
    r["meta"].send_template.assert_awaited_once()
    args, kwargs = r["meta"].send_template.call_args
    assert args[1] == "joao_pesquisa_perda" and kwargs["language_code"] == "pt_BR"
    r["finalizar"].assert_called_once()
    r["abrir"].assert_called_once()
    _, kw = r["abrir"].call_args
    assert (kw["template"], kw["ocasiao"], kw["deal_id"]) == ("joao_pesquisa_perda", "piloto", "D1")
    r["cancelar"].assert_not_called()


async def test_nps_abre_com_o_segmento():
    r = await _processar(_job("nps_pos_venda", template_name="valeria_nps_atacado",
                              phone_number_id="PNID-V", segmento="atacado", ocasiao="pos_venda",
                              deal_id=None))
    args, kw = r["abrir"].call_args
    assert args[1] == "nps" and kw["segmento"] == "atacado"


async def test_um_template_por_lead_por_dia_adia_para_amanha():
    r = await _processar(_job(), ja_hoje=True)
    r["meta"].send_template.assert_not_awaited()
    r["adiar"].assert_called_once()
    r["abrir"].assert_not_called()


async def test_canal_nao_achado_cancela():
    r = await _processar(_job(), canal=None)
    r["cancelar"].assert_called_once()
    assert r["cancelar"].call_args.args[1] == "canal_nao_encontrado"


async def test_erro_permanente_da_meta_cancela_e_nao_abre():
    resp = httpx.Response(400, request=httpx.Request("POST", "https://graph.facebook.com"))
    meta = MagicMock(send_template=AsyncMock(side_effect=httpx.HTTPStatusError("x", request=resp.request, response=resp)))
    r = await _processar(_job(), meta=meta)
    assert r["cancelar"].call_args.args[1] == "meta_permanent_error_400"
    r["abrir"].assert_not_called()
    r["finalizar"].assert_not_called()


async def test_erro_transitorio_nao_marca_nada():
    resp = httpx.Response(503, request=httpx.Request("POST", "https://graph.facebook.com"))
    meta = MagicMock(send_template=AsyncMock(side_effect=httpx.HTTPStatusError("x", request=resp.request, response=resp)))
    r = await _processar(_job(), meta=meta)
    r["cancelar"].assert_not_called()
    r["finalizar"].assert_not_called()


async def test_sem_telefone_cancela():
    job = _job()
    job["leads"]["phone"] = ""
    r = await _processar(job)
    assert r["cancelar"].call_args.args[1] == "missing_lead_phone"


# ── agendador da S3b: despacho, isenção e trava de pagamento ────────────────
def test_pesquisa_nao_morre_por_ia_desligada_mas_morre_por_opt_out():
    for tipo in envio.JOB_TYPES:
        assert sched._stop_reason_applies("ai_disabled", tipo) is False
        assert sched._stop_reason_applies("fluxo_de_botoes", tipo) is False
        assert sched._stop_reason_applies("opt_out", tipo) is True
        assert sched._stop_reason_applies("blacklisted", tipo) is True


def _rodar_tick(job, *, pagamento=False):
    with patch.object(sched, "get_due_followups", return_value=[job]), \
         patch.object(sched, "_recover_stale_followup_jobs", return_value=0), \
         patch.object(sched, "tick_cobrancas_se_pendente", return_value=None), \
         patch.object(sched, "_claim_followup_job", return_value=True), \
         patch.object(sched, "_fetch_lead_for_backstop", return_value=None), \
         patch.object(sched, "pagamento_meta_bloqueado", return_value=pagamento), \
         patch.object(sched, "adiar_por_pagamento") as adiar_pg, \
         patch.object(sched, "_devolver_job_a_pending") as devolve, \
         patch.object(sched, "get_supabase", return_value=MagicMock()), \
         patch.object(envio, "agendar_pesquisas") as agendar, \
         patch.object(envio, "processar_pesquisa", new=AsyncMock()) as processar, \
         patch.object(sched, "_process_joao_touch", new=AsyncMock()) as joao:
        import asyncio
        asyncio.run(sched.process_due_followups(AGORA))
    return dict(adiar_pg=adiar_pg, devolve=devolve, agendar=agendar, processar=processar, joao=joao)


def test_tick_chama_o_gatilho_e_despacha_a_pesquisa():
    r = _rodar_tick(_job())
    r["agendar"].assert_called_once()
    r["processar"].assert_awaited_once()
    r["joao"].assert_not_awaited()


def test_pagamento_bloqueado_adia_a_pesquisa():
    r = _rodar_tick(_job("nps_pos_venda"), pagamento=True)
    r["processar"].assert_not_awaited()
    r["adiar_pg"].assert_called_once()
    r["devolve"].assert_called_once_with("J1")
