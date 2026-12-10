"""Gravação das pesquisas (S17, 07/12/2026): `pesquisa_respostas`, motivo no card, nota no lead.

A linha ABERTA (`status = 'enviada'`) é o estado da pesquisa: a resposta que chega depois de
um envio é casada com ela (`pesquisa_aberta`), e `no_atual` diz em que pergunta o lead está.
Isso dispensa o estado da conversa (`flow`), que é do fluxo de botões da Valéria.

NADA AQUI ENVIA MENSAGEM. Quem envia (jobs da cadência do João) e quem chama estas funções no
inbound ainda não existem: ligar é outra decisão do Rafael. Tudo é fail-soft: erro de banco
devolve False / None / 0 e fica no log, nunca derruba o processamento da mensagem.

Tabela: `supabase/migrations/20261207_s17_pesquisas.sql`.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from app.button_flow import pesquisa_perda as pp
from app.pesquisas import nps

logger = logging.getLogger(__name__)

TABELA = "pesquisa_respostas"
TIPOS: tuple[str, ...] = ("perda", "nps", "nps_kit")
STATUS: tuple[str, ...] = ("enviada", "respondida", "sem_resposta", "saiu")
OCASIOES: tuple[str, ...] = ("piloto", "lote", "perdido", "pos_venda", "semestral", "pos_kit")
# Por qual número a pesquisa sai: perda e kit pelo João; NPS pós-venda pela Valéria (H59).
CANAL_POR_TIPO: dict[str, str] = {"perda": "joao", "nps": nps.CANAL, "nps_kit": "joao"}

NO_NOTA = "aguardando_nota"
NO_COMENTARIO = "aguardando_comentario"
NO_FIM = pp.NO_ENCERRADO
NO_INICIAL: dict[str, str] = {"perda": pp.NO_INICIO, "nps": NO_NOTA, "nps_kit": NO_FIM}

DIAS_PARA_RESPONDER = 7
MAX_COMENTARIO = 1000

_TZ_BR = timezone(timedelta(hours=-3))


def _sb(sb):
    if sb is not None:
        return sb
    from app.db.supabase import get_supabase
    return get_supabase()


def _agora(agora: datetime | None) -> datetime:
    return agora or datetime.now(timezone.utc)


def _nota_no_lead(sb, lead_id: str, texto: str) -> None:
    sb.table("lead_notes").insert({"lead_id": lead_id, "content": texto}).execute()


# ── Envio (o registro; o envio em si é de quem liga) ────────────────────────
def abrir(lead_id: str, tipo: str, *, template: str, ocasiao: str, deal_id: str | None = None,
          vendedor_id: str | None = None, segmento: str | None = None,
          agora: datetime | None = None, sb=None) -> str | None:
    """Registra uma pesquisa enviada. Devolve o id da linha, ou None.

    NPS exige o segmento (atacado ou private label): são dois NPS, com contas separadas.
    """
    if tipo not in TIPOS or ocasiao not in OCASIOES:
        logger.error("pesquisas.abrir: tipo %r / ocasião %r fora do vocabulário", tipo, ocasiao)
        return None
    if tipo == "nps" and segmento not in nps.SEGMENTOS:
        logger.error("pesquisas.abrir: NPS sem segmento válido (%r), lead %s", segmento, lead_id)
        return None
    if tipo == "nps" and template != nps.TEMPLATE_POR_SEGMENTO[segmento]:
        # H65: NPS só sai pelo número da Valéria, com o template do segmento.
        logger.error("pesquisas.abrir: NPS %s com template %r, lead %s", segmento, template, lead_id)
        return None
    agora = _agora(agora)
    try:
        res = _sb(sb).table(TABELA).insert({
            "lead_id": lead_id, "deal_id": deal_id, "vendedor_id": vendedor_id, "tipo": tipo,
            "ocasiao": ocasiao, "template": template, "status": "enviada",
            "segmento": segmento, "canal": CANAL_POR_TIPO[tipo],
            "no_atual": NO_INICIAL[tipo], "enviada_em": agora.isoformat(),
        }).execute()
        return (res.data or [{}])[0].get("id")
    except Exception as exc:
        logger.error("pesquisas.abrir: lead %s tipo %s: %s", lead_id, tipo, exc)
        return None


def pesquisa_aberta(lead_id: str, *, agora: datetime | None = None, sb=None) -> dict | None:
    """A pesquisa que este lead ainda pode responder (enviada há até 7 dias), ou None."""
    limite = _agora(agora) - timedelta(days=DIAS_PARA_RESPONDER)
    try:
        linhas = (_sb(sb).table(TABELA).select("*").eq("lead_id", lead_id).eq("status", "enviada")
                  .gte("enviada_em", limite.isoformat()).order("enviada_em", desc=True)
                  .limit(1).execute().data) or []
        return linhas[0] if linhas else None
    except Exception as exc:
        logger.error("pesquisas.pesquisa_aberta: lead %s: %s", lead_id, exc)
        return None


# ── Perda ───────────────────────────────────────────────────────────────────
def _escolha(decisao: pp.Decisao) -> str:
    if decisao.saiu:
        return "parar"
    if decisao.quer_voltar and decisao.codigo is None:
        return "quero_comprar"
    return "nao_vou_comprar"


def gravar_perda(pesquisa: dict, decisao: pp.Decisao, *, agora: datetime | None = None,
                 sb=None) -> bool:
    """Grava um passo da pesquisa de perda. False = nada gravado (texto livre ou erro)."""
    if decisao.ao_humano:
        return False
    agora = _agora(agora)
    lead_id = pesquisa["lead_id"]
    update: dict[str, Any] = {"no_atual": decisao.proximo_no, "updated_at": agora.isoformat()}
    if pesquisa.get("respondida_em") is None:
        update["respondida_em"] = agora.isoformat()
    if pesquisa.get("escolha") is None:
        update["escolha"] = _escolha(decisao)
    if decisao.codigo is not None:
        update["motivo_code"] = decisao.codigo
    if decisao.concorrente:
        update["concorrente"] = decisao.concorrente
    if decisao.observacao:
        update["observacao"] = decisao.observacao
    if decisao.quer_voltar:
        update["quer_voltar"] = True
    chamar_em = None
    if decisao.recontato_dias:
        chamar_em = agora.astimezone(_TZ_BR).date() + timedelta(days=decisao.recontato_dias)
        update["chamar_em"] = chamar_em.isoformat()
    if decisao.saiu:
        update["status"] = "saiu"
    elif decisao.proximo_no == pp.NO_ENCERRADO:
        update["status"] = "respondida"
    try:
        sb = _sb(sb)
        sb.table(TABELA).update(update).eq("id", pesquisa["id"]).execute()
        # Motivo no card só quando há motivo: observação sozinha não sobrescreve o texto
        # que o João escreveu em `deals.lost_reason`.
        if decisao.codigo is not None:
            pp.aplicar(lead_id, decisao, deal_id=pesquisa.get("deal_id"), sb=sb)
        if decisao.quer_voltar:
            _nota_no_lead(sb, lead_id, "[pesquisa de perda] quer voltar a falar com o João")
        if chamar_em is not None:
            _nota_no_lead(sb, lead_id,
                          f"[pesquisa de perda] pediu para o João chamar em {chamar_em:%d/%m/%Y}")
        return True
    except Exception as exc:
        logger.error("pesquisas.gravar_perda: pesquisa %s: %s", pesquisa.get("id"), exc)
        return False


# ── NPS ─────────────────────────────────────────────────────────────────────
def gravar_nota(pesquisa: dict, nota: int, *, agora: datetime | None = None, sb=None) -> bool:
    """Grava a nota. De 0 a 8 a pesquisa fica esperando o comentário (a próxima mensagem)."""
    try:
        faixa = nps.faixa(nota)
    except ValueError:
        return False
    agora = _agora(agora)
    espera = nps.espera_comentario(nota)
    update: dict[str, Any] = {
        "nota": nota, "faixa": faixa, "respondida_em": agora.isoformat(),
        "no_atual": NO_COMENTARIO if espera else NO_FIM, "updated_at": agora.isoformat(),
    }
    if not espera:
        update["status"] = "respondida"
    try:
        sb = _sb(sb)
        sb.table(TABELA).update(update).eq("id", pesquisa["id"]).execute()
        _nota_no_lead(sb, pesquisa["lead_id"], f"[NPS] nota {nota} ({faixa})")
        return True
    except Exception as exc:
        logger.error("pesquisas.gravar_nota: pesquisa %s: %s", pesquisa.get("id"), exc)
        return False


def gravar_comentario(pesquisa: dict, texto: str | None, *, agora: datetime | None = None,
                      sb=None) -> bool:
    """O que o cliente escreveu depois da nota. Fecha a pesquisa."""
    comentario = " ".join((texto or "").split())[:MAX_COMENTARIO]
    if not comentario:
        return False
    agora = _agora(agora)
    try:
        sb = _sb(sb)
        sb.table(TABELA).update({
            "comentario": comentario, "status": "respondida", "no_atual": NO_FIM,
            "updated_at": agora.isoformat(),
        }).eq("id", pesquisa["id"]).execute()
        _nota_no_lead(sb, pesquisa["lead_id"], f"[NPS] comentário: {comentario}")
        return True
    except Exception as exc:
        logger.error("pesquisas.gravar_comentario: pesquisa %s: %s", pesquisa.get("id"), exc)
        return False


# ── Kit ─────────────────────────────────────────────────────────────────────
def gravar_kit(lead_id: str, rotulo: str | None, *, deal_id: str | None = None,
               vendedor_id: str | None = None, agora: datetime | None = None, sb=None) -> bool:
    """Clique do `joao_kit_serviu` → linha `nps_kit` já respondida."""
    faixa = nps.faixa_do_kit(rotulo)
    if faixa is None:
        return False
    agora = _agora(agora)
    try:
        sb = _sb(sb)
        sb.table(TABELA).insert({
            "lead_id": lead_id, "deal_id": deal_id, "vendedor_id": vendedor_id, "tipo": "nps_kit",
            "ocasiao": "pos_kit", "template": nps.TEMPLATE_KIT, "status": "respondida",
            "canal": CANAL_POR_TIPO["nps_kit"],
            "no_atual": NO_FIM, "enviada_em": agora.isoformat(), "respondida_em": agora.isoformat(),
            "escolha": faixa, "faixa": faixa,
        }).execute()
        _nota_no_lead(sb, lead_id, f"[kit] {rotulo.strip()}")
        return True
    except Exception as exc:
        logger.error("pesquisas.gravar_kit: lead %s: %s", lead_id, exc)
        return False


# ── 7 dias sem resposta ─────────────────────────────────────────────────────
def fechar_vencidas(*, agora: datetime | None = None, sb=None, dias: int = DIAS_PARA_RESPONDER) -> int:
    """Fecha as pesquisas abertas há mais de `dias`. Devolve quantas fechou.

    Quem respondeu em parte (clicou e parou no meio) fica "respondida"; quem nunca respondeu,
    "sem_resposta". Na perda sem resposta, o card ganha o motivo `sem_resposta`, só se ainda
    não tiver motivo (o do João vale mais).
    """
    limite = _agora(agora) - timedelta(days=dias)
    fechadas = 0
    try:
        sb = _sb(sb)
        linhas = (sb.table(TABELA).select("id, lead_id, deal_id, tipo, respondida_em")
                  .eq("status", "enviada").lt("enviada_em", limite.isoformat())
                  .execute().data) or []
        for linha in linhas:
            respondeu = linha.get("respondida_em") is not None
            sb.table(TABELA).update({
                "status": "respondida" if respondeu else "sem_resposta", "no_atual": NO_FIM,
                "updated_at": _agora(agora).isoformat(),
            }).eq("id", linha["id"]).execute()
            fechadas += 1
            if linha.get("tipo") == "perda" and not respondeu and linha.get("deal_id"):
                sb.table("deals").update({"lost_reason_code": "sem_resposta"}).eq(
                    "id", linha["deal_id"]).is_("lost_reason_code", "null").execute()
    except Exception as exc:
        logger.error("pesquisas.fechar_vencidas: %s (fechadas até o erro: %s)", exc, fechadas)
    return fechadas
