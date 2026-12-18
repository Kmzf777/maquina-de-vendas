"""Recesso de fim de ano do João (H120–H122, 18/12/2026).

H120: o João atende até 23/12, entra em recesso em 24/12 e volta a trabalhar em 04/01.
H121: no recesso, pausar todas as mensagens automáticas do número dele (6 cadências,
pós-kit, pesquisa de perda; régua e retomada também) e voltar em 04/01.
H122: o aviso de recesso vai só na abertura automática do repasse, num template NOVO.

Janela: [24/12/2026 00:00, 04/01/2027 00:00) em Brasília, no código (sem depender de
ninguém mexer na noite de 23/12). Dentro dela:
  - a varredura não matricula ninguém;
  - toque `joao_*` (inclusive o de mover) e pesquisa (perda, NPS) são ADIADOS para a volta
    (04/01, início da janela do João), nunca cancelados e sem gastar teto;
  - o agendamento das pesquisas não cria jobs;
  - a abertura do repasse sai com o template de recesso; sem o template aprovado na Meta,
    ela espera a volta (não promete contato).
"""
import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch
from zoneinfo import ZoneInfo

from app.follow_up import recesso as R
from app.follow_up import service as svc

SP = ZoneInfo("America/Sao_Paulo")
ANTES = datetime(2026, 12, 23, 23, 59, tzinfo=SP)
INICIO = datetime(2026, 12, 24, 0, 0, tzinfo=SP)
NO_MEIO = datetime(2026, 12, 29, 11, 0, tzinfo=SP)
ULTIMO_MINUTO = datetime(2027, 1, 3, 23, 59, tzinfo=SP)
VOLTA = datetime(2027, 1, 4, 0, 0, tzinfo=SP)


# ── a janela ─────────────────────────────────────────────────────────────────────

def test_as_datas_sao_as_da_h120():
    assert R.RECESSO_INICIO == INICIO
    assert R.RECESSO_FIM == VOLTA


def test_janela_fechada_no_inicio_e_aberta_no_fim():
    assert not R.em_recesso(ANTES)
    assert R.em_recesso(INICIO)
    assert R.em_recesso(NO_MEIO)
    assert R.em_recesso(ULTIMO_MINUTO)
    assert not R.em_recesso(VOLTA)
    assert R.em_recesso(NO_MEIO.astimezone(timezone.utc))


def test_volta_e_o_inicio_da_janela_do_joao_em_04_01():
    alvo = datetime(2027, 1, 4, 9, 0, tzinfo=SP)
    with patch("app.follow_up.recesso._clamp_janela_joao", return_value=alvo) as clamp:
        assert R.volta_do_recesso() == alvo
    assert clamp.call_args.args[0] == VOLTA


def test_adiar_para_a_volta_so_mexe_no_horario():
    sb = MagicMock()
    alvo = datetime(2027, 1, 4, 9, 0, tzinfo=SP)
    with patch("app.follow_up.recesso.volta_do_recesso", return_value=alvo):
        R.adiar_para_a_volta({"id": "job-1"}, sb)
    upd = sb.table.return_value.update
    assert upd.call_args.args[0] == {"fire_at": alvo.isoformat()}
    assert upd.return_value.eq.call_args.args == ("id", "job-1")


def test_template_de_recesso_pronto_so_quando_aprovado():
    def sb_com(status):
        sb = MagicMock()
        q = sb.table.return_value.select.return_value.eq.return_value.limit.return_value
        q.execute.return_value = MagicMock(data=[{"status": status}] if status else [])
        return sb
    assert R.template_de_recesso_pronto(sb_com("approved"))
    assert R.template_de_recesso_pronto(sb_com("APPROVED"))
    assert not R.template_de_recesso_pronto(sb_com("pending"))
    assert not R.template_de_recesso_pronto(sb_com(None))
    broken = MagicMock()
    broken.table.side_effect = RuntimeError("db")
    assert not R.template_de_recesso_pronto(broken)


# ── a varredura ──────────────────────────────────────────────────────────────────

def test_no_recesso_a_varredura_nao_matricula_nem_le_as_chaves():
    with (
        patch("app.follow_up.service.carregar_overrides_joao") as overrides,
        patch("app.follow_up.service._varrer_cadencia_joao") as varrer,
    ):
        assert svc.agendar_cadencias_joao(NO_MEIO.astimezone(timezone.utc)) == 0
    overrides.assert_not_called()
    varrer.assert_not_called()


# ── no laço de envio ─────────────────────────────────────────────────────────────

def _tick(job, *, recesso, template_pronto=True):
    from app.follow_up import scheduler as sch
    job = {"status": "pending", "conversation_id": "c1", "leads": {}, "channels": {},
           "conversations": {}, "sequence": 1, "lead_id": "lead-1", **job}
    agora = (NO_MEIO if recesso else ANTES).astimezone(timezone.utc)

    async def rodar():
        with (
            patch("app.follow_up.scheduler._recover_stale_followup_jobs"),
            patch("app.follow_up.scheduler.tick_cobrancas_se_pendente"),
            patch("app.follow_up.scheduler.get_due_followups", return_value=[job]),
            patch("app.follow_up.scheduler._claim_followup_job", return_value=True),
            patch("app.follow_up.scheduler.get_supabase"),
            patch("app.follow_up.scheduler.template_de_recesso_pronto", return_value=template_pronto),
            patch("app.follow_up.scheduler.adiar_para_a_volta") as adiar,
            patch("app.follow_up.scheduler._devolver_job_a_pending") as devolver,
            patch("app.follow_up.scheduler.esperar_pelo_vendedor", return_value=False) as esperar,
            patch("app.follow_up.scheduler.pagamento_meta_bloqueado", return_value=False),
            patch("app.follow_up.scheduler._orcamento_joao_do_tick", return_value=10) as orcamento,
            patch("app.follow_up.scheduler._process_joao_touch") as toque,
            patch("app.follow_up.scheduler._process_handoff_rescue", new_callable=AsyncMock) as abertura,
            patch("app.pesquisas.envio.agendar_pesquisas") as agendar_pesq,
            patch("app.pesquisas.envio.processar_pesquisa", new_callable=AsyncMock) as pesquisa,
        ):
            await sch.process_due_followups(agora)
        return dict(adiar=adiar, devolver=devolver, esperar=esperar, orcamento=orcamento,
                    toque=toque, abertura=abertura, agendar_pesq=agendar_pesq, pesquisa=pesquisa)

    return asyncio.run(rodar())


TOQUE = {"id": "t1", "job_type": "joao_em_conversa", "metadata": {"template_name": "joao_conversa_1"}}
MOVER = {"id": "m1", "job_type": "joao_novo", "metadata": {"acao": "mover_etapa"}}
PESQUISA = {"id": "p1", "job_type": "pesquisa_perda", "metadata": {}}
ABERTURA = {"id": "a1", "job_type": "handoff_rescue",
            "metadata": {"abertura": "nova", "template_name": "joao_abertura_atacado", "lead_phone": "55"}}
RESGATE_ANTIGO = {"id": "r1", "job_type": "handoff_rescue", "metadata": {"lead_phone": "55"}}


def test_no_recesso_o_toque_e_adiado_sem_esperar_nem_gastar_teto():
    m = _tick(TOQUE, recesso=True)
    m["toque"].assert_not_called()
    m["esperar"].assert_not_called()
    m["orcamento"].assert_not_called()
    assert m["adiar"].call_args.args[0]["id"] == "t1"
    assert m["devolver"].call_args.args[0] == "t1"


def test_no_recesso_o_job_de_mover_tambem_espera():
    m = _tick(MOVER, recesso=True)
    m["toque"].assert_not_called()
    assert m["adiar"].call_args.args[0]["id"] == "m1"


def test_fora_do_recesso_o_toque_segue_normal():
    m = _tick(TOQUE, recesso=False)
    m["toque"].assert_called_once()
    m["adiar"].assert_not_called()


def test_no_recesso_a_pesquisa_e_adiada_e_nada_novo_e_agendado():
    m = _tick(PESQUISA, recesso=True)
    m["pesquisa"].assert_not_called()
    m["agendar_pesq"].assert_not_called()
    assert m["adiar"].call_args.args[0]["id"] == "p1"


def test_fora_do_recesso_a_pesquisa_segue_normal():
    m = _tick(PESQUISA, recesso=False)
    m["agendar_pesq"].assert_called_once()
    m["pesquisa"].assert_awaited_once()


def test_no_recesso_a_abertura_sai_com_o_template_de_recesso():
    m = _tick(ABERTURA, recesso=True)
    m["adiar"].assert_not_called()
    enviado = m["abertura"].await_args.args[0]
    assert enviado["metadata"]["template_name"] == R.TEMPLATE_RECESSO
    assert enviado["metadata"]["abertura"] == R.ABERTURA_RECESSO
    assert enviado["id"] == "a1"


def test_no_recesso_o_resgate_antigo_tambem_vira_aviso_de_recesso():
    """O resgate antigo diz que o João chama em breve: no recesso, nunca."""
    m = _tick(RESGATE_ANTIGO, recesso=True)
    enviado = m["abertura"].await_args.args[0]
    assert enviado["metadata"]["template_name"] == R.TEMPLATE_RECESSO
    assert enviado["metadata"]["abertura"] == R.ABERTURA_RECESSO
    # o resgate antigo sai em `en`; o aviso de recesso é pt_BR
    assert enviado["metadata"]["language_code"] == "pt_BR"


def test_no_recesso_sem_template_aprovado_a_abertura_espera_a_volta():
    m = _tick(ABERTURA, recesso=True, template_pronto=False)
    m["abertura"].assert_not_called()
    assert m["adiar"].call_args.args[0]["id"] == "a1"


def test_fora_do_recesso_a_abertura_segue_com_o_template_de_sempre():
    m = _tick(ABERTURA, recesso=False)
    enviado = m["abertura"].await_args.args[0]
    assert enviado["metadata"]["template_name"] == "joao_abertura_atacado"
