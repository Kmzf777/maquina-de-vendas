"""Varredura do "Em atenção" pelo lado do ALERTA ao João (S16b; H79, resposta 11 A e 12).

Cliente com alerta de ciclo ABERTO há 30 dias (sem pedido, sem orçamento depois de o alerta abrir
e sem "Falei com ele", "Adiar" ou "Perdido") parou de comprar:
  · com card de Reposição em "Cliente Ativo" ou "Já chamado": o card vai para "Em atenção";
  · sem card de Reposição: nasce um aviso pedindo ao João que escolha onde o card fica.
Nos dois casos nasce o aviso do pop-up. Card em "Proposta Enviada" ou já em "Em atenção" não se
mexe. Nenhuma mensagem sai para o cliente.

Desligada por padrão: só age com `EM_ATENCAO_ALERTA=on`. Desligada, só conta (log).
O lado da RÉGUA automática é da S3b (`follow_up/*`), que chama `avisos.registrar_aviso_em_atencao`.
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any, Iterable
from zoneinfo import ZoneInfo

from app.em_atencao.avisos import registrar_aviso_em_atencao
from app.utils.ciclo_recompra import avaliar_cliente

logger = logging.getLogger(__name__)

DIAS_ABERTO_PARA_EM_ATENCAO = 30
ETAPAS_QUE_MOVEM = ("novo", "chamado_reposicao")  # "Cliente Ativo" e "Já chamado"
ETAPA_EM_ATENCAO = "em_atencao"
FUNIS_REPOSICAO = ("João - Reposição Atacado", "João - Reposição Private Label")
_SP = ZoneInfo("America/Sao_Paulo")


@dataclass(frozen=True)
class Acao:
    tipo: str  # "mover" | "escolher_card"
    lead_id: str
    deal_id: str | None
    pipeline_id: str | None
    etapa_destino: str | None
    episodio: str
    contexto: dict = field(default_factory=dict, compare=False)


def ligado() -> bool:
    return os.getenv("EM_ATENCAO_ALERTA", "").strip().lower() in {"on", "1", "true", "sim"}


def planejar_alerta(
    itens: Iterable[dict],
    cards: dict[str, tuple[str, str, str]],
    orcamentos: dict[str, str],
    etapas_em_atencao: dict[str, str],
    hoje: date,
) -> list[Acao]:
    """Quem vai para "Em atenção" hoje. PURA.

    `itens`: saída de `avaliar_cliente`. `cards`: {lead_id: (deal_id, pipeline_id, etapa_key)} do
    card de Reposição aberto. `orcamentos`: {lead_id: dia do último orçamento}. `etapas_em_atencao`:
    {pipeline_id: id da etapa "Em atenção"}.
    """
    acoes: list[Acao] = []
    for item in itens:
        if item["estado"] != "aberto":
            continue
        avisa = date.fromisoformat(item["avisa_em"])
        if (hoje - avisa).days < DIAS_ABERTO_PARA_EM_ATENCAO:
            continue
        orc = orcamentos.get(item["lead_id"])
        if orc and orc >= item["avisa_em"]:
            continue
        contexto = {"valor_12m": item["valor_12m"], "dias_sem_pedido": item["dias_sem_pedido"],
                    "ciclo_dias": item["ciclo_dias"]}
        card = cards.get(item["lead_id"])
        if card is None:
            acoes.append(Acao("escolher_card", item["lead_id"], None, None, None, item["ultimo_pedido"], contexto))
            continue
        deal_id, pipeline_id, etapa = card
        destino = etapas_em_atencao.get(pipeline_id)
        if etapa not in ETAPAS_QUE_MOVEM or not destino:
            continue
        acoes.append(Acao("mover", item["lead_id"], deal_id, pipeline_id, destino, item["ultimo_pedido"], contexto))
    return acoes


def executar(sb: Any, acoes: list[Acao], *, ligado: bool) -> dict[str, int]:
    """Aplica o plano. Desligado, só conta (nada no banco)."""
    feitos = {"mover": 0, "escolher_card": 0, "simulado": 0}
    if not ligado:
        feitos["simulado"] = len(acoes)
        return feitos
    agora = datetime.now(_SP).isoformat()
    for a in acoes:
        if a.tipo == "mover":
            # Só move se o card AINDA está em "Cliente Ativo" / "Já chamado": não desfaz o João.
            r = (sb.table("deals")
                 .update({"stage_id": a.etapa_destino, "stage": ETAPA_EM_ATENCAO, "updated_at": agora})
                 .eq("id", a.deal_id)
                 .in_("stage", list(ETAPAS_QUE_MOVEM))
                 .execute())
            if not getattr(r, "data", None):
                continue
            registrar_aviso_em_atencao(sb, a.lead_id, a.deal_id, "alerta", episodio=a.episodio, contexto=a.contexto)
            feitos["mover"] += 1
        elif a.tipo == "escolher_card":
            registrar_aviso_em_atencao(sb, a.lead_id, None, "alerta", episodio=a.episodio,
                                       precisa_card=True, contexto=a.contexto)
            feitos["escolher_card"] += 1
    return feitos


def _ler_tudo(consulta_fn) -> list[dict]:
    linhas: list[dict] = []
    inicio = 0
    while True:
        lote = consulta_fn().range(inicio, inicio + 999).execute().data or []
        linhas.extend(lote)
        if len(lote) < 1000:
            return linhas
        inicio += 1000


def varrer_alerta(sb: Any, agora: datetime | None = None) -> dict[str, int]:
    """Lê os fatos, planeja e aplica (se ligado). Chamado pelo worker."""
    hoje = (agora or datetime.now(_SP)).astimezone(_SP).date()
    fatos = sb.rpc("alerta_de_ciclo_fatos").execute().data or []
    itens = [i for i in (avaliar_cliente(l, hoje) for l in fatos) if i]
    candidatos = [i["lead_id"] for i in itens if i["estado"] == "aberto"
                  and (hoje - date.fromisoformat(i["avisa_em"])).days >= DIAS_ABERTO_PARA_EM_ATENCAO]
    if not candidatos:
        return {"mover": 0, "escolher_card": 0, "simulado": 0}

    funis = sb.table("pipelines").select("id, name").in_("name", list(FUNIS_REPOSICAO)).execute().data or []
    ids_funis = [f["id"] for f in funis]
    etapas = sb.table("pipeline_stages").select("id, pipeline_id, key").in_("pipeline_id", ids_funis).execute().data or []
    por_id = {e["id"]: e for e in etapas}
    em_atencao = {e["pipeline_id"]: e["id"] for e in etapas if e.get("key") == ETAPA_EM_ATENCAO}

    cards: dict[str, tuple[str, str, str]] = {}
    for d in _ler_tudo(lambda: sb.table("deals").select("id, lead_id, pipeline_id, stage_id, updated_at")
                       .in_("lead_id", candidatos).in_("pipeline_id", ids_funis).order("id")):
        etapa = (por_id.get(d.get("stage_id")) or {}).get("key") or ""
        if etapa in ("fechado_ganho", "fechado_perdido"):
            continue
        atual = cards.get(d["lead_id"])
        # Dois cards abertos: vale o mexido por último.
        if atual is None or str(d.get("updated_at") or "") > atual[3]:
            cards[d["lead_id"]] = (d["id"], d["pipeline_id"], etapa, str(d.get("updated_at") or ""))
    cards3 = {k: v[:3] for k, v in cards.items()}

    orcamentos: dict[str, str] = {}
    for q in _ler_tudo(lambda: sb.table("quotes").select("lead_id, created_at").in_("lead_id", candidatos).order("lead_id")):
        dia = str(q.get("created_at") or "")[:10]
        if dia > orcamentos.get(q["lead_id"], ""):
            orcamentos[q["lead_id"]] = dia

    acoes = planejar_alerta(itens, cards3, orcamentos, em_atencao, hoje)
    feitos = executar(sb, acoes, ligado=ligado())
    logger.info("[EM_ATENCAO] alerta: %d candidatos, plano %d, feito %s", len(candidatos), len(acoes), feitos)
    return feitos
