"""Troca manual do segmento do lead (S5, 05/12/2026; decisões M4, A2/R4 e E25 do Rafael).

O vendedor e os administradores reclassificam o lead pelo que descobrem no atendimento. A troca
grava em `leads.segmento` (o mesmo campo que as views de `analytics`, o `/trafego` e a varredura
de conversões já leem), com `segmento_fonte = 'manual'`, quem e quando. Depois disso o gatilho
`trg_leads_segmento_manual` (migração `20261205_s5_lead_bom_segmento.sql`) não deixa a Valéria,
os botões nem o repasse sobrescreverem: o manual é soberano.

Brinde não é segmento (A2/R4): conta como private label.

O card acompanha (E25, pergunta 5 B), um por um:
- fechado ou em etapa final (Ganho/Perdido): não mexe;
- "João - Degustação": não sai do funil; só `deals.category` muda (contrato com a S3a:
  atacado/private label gravados, consumo/exportação = vazio, "a definir");
- "João - Atacado" / "João - Private Label": vai para o funil do João do segmento novo, na
  MESMA etapa (as chaves das etapas são iguais nos dois funis);
- "João - Reposição …": vai para a Reposição do segmento novo, na mesma etapa;
- segmento sem funil do João (consumo, exportação), funil fora da regra (Valéria, Arthur,
  Blacklist…) ou destino que já tem card aberto do lead: o card fica.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from app.db.supabase import get_supabase
from app.leads.lead_bom import Indisponivel, LeadNaoEncontrado, _estado, _ler, registrar_evento
from app.leads.segmento import normalizar_segmento

logger = logging.getLogger(__name__)

EVENTO = "segmento"
FUNIL_JOAO = {"atacado": "João - Atacado", "private_label": "João - Private Label"}
FUNIL_REPOSICAO = {"atacado": "João - Reposição Atacado", "private_label": "João - Reposição Private Label"}
FUNIL_DEGUSTACAO = "João - Degustação"
ETAPAS_FINAIS = ("fechado_ganho", "fechado_perdido")

__all__ = ["Indisponivel", "LeadNaoEncontrado", "SegmentoInvalido", "validar", "planejar_cards", "trocar"]


class SegmentoInvalido(ValueError):
    pass


def validar(valor: Any) -> str:
    seg = normalizar_segmento(valor) if isinstance(valor, str) else None
    if seg:
        return seg
    if isinstance(valor, str) and valor.strip().lower().startswith("brinde"):
        raise SegmentoInvalido("Brinde não é segmento: conta como Private Label. Escolha Private Label.")
    raise SegmentoInvalido("Segmento inválido. Use atacado, private_label, consumo ou exportacao.")


def _final(card: dict[str, Any]) -> bool:
    return bool(card.get("closed_at")) or card.get("stage_key") in ETAPAS_FINAIS


def planejar_cards(segmento: str, cards: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """O que fazer com cada card (puro). `cards`: `{id, pipeline_name, stage_key, closed_at}`, do
    mais antigo para o mais novo. Devolve, na mesma ordem, `{deal_id, acao, destino, etapa, motivo}`
    com `acao` = mover | categoria | manter."""
    ocupados = {c.get("pipeline_name") for c in cards if not _final(c)}
    plano: list[dict[str, Any]] = []

    def passo(card, acao, motivo, destino=None):
        plano.append({"deal_id": card["id"], "acao": acao, "destino": destino,
                      "etapa": card.get("stage_key"), "motivo": motivo})

    for c in cards:
        funil = c.get("pipeline_name")
        if _final(c):
            passo(c, "manter", "etapa_final")
        elif funil == FUNIL_DEGUSTACAO:
            passo(c, "categoria", "degustacao")
        elif funil in FUNIL_JOAO.values() or funil in FUNIL_REPOSICAO.values():
            mapa = FUNIL_JOAO if funil in FUNIL_JOAO.values() else FUNIL_REPOSICAO
            destino = mapa.get(segmento)
            if not destino:
                passo(c, "manter", "sem_funil_do_joao")
            elif destino == funil:
                passo(c, "manter", "ja_no_funil")
            elif destino in ocupados:
                passo(c, "manter", "ja_tem_card_no_destino")
            else:
                ocupados.add(destino)
                passo(c, "mover", "segmento", destino)
        else:
            passo(c, "manter", "funil_fora_da_regra")
    return plano


def _cards_abertos(sb, lead_id: str) -> list[dict[str, Any]]:
    deals = (sb.table("deals").select("id, pipeline_id, stage_id, category, closed_at, created_at")
             .eq("lead_id", lead_id).is_("closed_at", "null").order("created_at").execute().data or [])
    if not deals:
        return []
    nomes = {p["id"]: p.get("name") for p in (sb.table("pipelines").select("id, name").execute().data or [])}
    etapas = {s["id"]: s.get("key") for s in (
        sb.table("pipeline_stages").select("id, key")
        .in_("id", [d["stage_id"] for d in deals if d.get("stage_id")]).execute().data or [])}
    return [{**d, "pipeline_name": nomes.get(d.get("pipeline_id")), "stage_key": etapas.get(d.get("stage_id"))}
            for d in deals]


def _etapa_no_destino(sb, pipeline_id: str, chave: str | None) -> str | None:
    """A etapa de mesma chave no funil de destino; sem ela, a primeira etapa aberta."""
    etapas = (sb.table("pipeline_stages").select("id, key, order_index, is_protected")
              .eq("pipeline_id", pipeline_id).execute().data or [])
    for e in etapas:
        if chave and e.get("key") == chave:
            return e["id"]
    abertas = sorted((e for e in etapas if not e.get("is_protected")), key=lambda e: e.get("order_index") or 0)
    return abertas[0]["id"] if abertas else None


def _aplicar(sb, segmento: str, passo: dict[str, Any], agora: datetime) -> bool:
    if passo["acao"] == "categoria":
        # Mesmo contrato de `app.leads.degustacao.ao_trocar_segmento` (S3a): na Degustação só
        # atacado e private label ficam no card; consumo e exportação viram vazio ("a definir").
        categoria = segmento if segmento in FUNIL_JOAO else None
        sb.table("deals").update({"category": categoria, "updated_at": agora.isoformat()}).eq("id", passo["deal_id"]).execute()
        return True
    if passo["acao"] != "mover":
        return True
    destino = sb.table("pipelines").select("id").eq("name", passo["destino"]).limit(1).execute().data
    if not destino:
        logger.warning("[SEGMENTO] funil de destino '%s' não existe (card %s)", passo["destino"], passo["deal_id"])
        return False
    etapa = _etapa_no_destino(sb, destino[0]["id"], passo.get("etapa"))
    if not etapa:
        return False
    sb.table("deals").update({"pipeline_id": destino[0]["id"], "stage_id": etapa, "category": segmento,
                              "updated_at": agora.isoformat()}).eq("id", passo["deal_id"]).execute()
    return True


def _acompanhar_cards(sb, lead_id: str, segmento: str, agora: datetime) -> list[dict[str, Any]]:
    """Aplica o plano. Fail-soft: card que não moveu aparece com `feito = False`; a troca fica."""
    try:
        plano = planejar_cards(segmento, _cards_abertos(sb, lead_id))
    except Exception as exc:
        logger.error("[SEGMENTO] não li os cards do lead %s: %s", lead_id, exc, exc_info=True)
        return []
    for passo in plano:
        try:
            passo["feito"] = _aplicar(sb, segmento, passo, agora)
        except Exception as exc:
            logger.error("[SEGMENTO] card %s do lead %s não acompanhou: %s", passo["deal_id"], lead_id, exc)
            passo["feito"] = False
    return plano


def trocar(lead_id: str, segmento: Any, por: str | None, agora: datetime | None = None,
           sb=None) -> dict[str, Any]:
    """Grava o segmento como MANUAL, registra o histórico e faz o card acompanhar. Repetir o mesmo
    segmento já manual não faz nada; confirmar um segmento automático o torna manual."""
    novo = validar(segmento)
    sb = sb or get_supabase()
    agora = agora or datetime.now(timezone.utc)
    lead = _ler(sb, lead_id)
    anterior = lead.get("segmento")
    if anterior == novo and lead.get("segmento_fonte") == "manual":
        return {**_estado(lead), "mudou": False, "cards": []}
    campos = {"segmento": novo, "segmento_fonte": "manual", "segmento_por": por, "segmento_em": agora.isoformat()}
    try:
        sb.table("leads").update(campos).eq("id", lead_id).execute()
    except Exception as exc:
        logger.warning("[SEGMENTO] gravação no lead %s falhou: %s", lead_id, exc)
        raise Indisponivel(str(exc)) from exc
    cards = _acompanhar_cards(sb, lead_id, novo, agora)
    registrar_evento(sb, lead_id, EVENTO, de=anterior, para=novo,
                     metadata={"por": por, "fonte": "manual", "cards": cards}, quando=agora)
    logger.info("[SEGMENTO] lead %s: %s -> %s (manual, por %s; %d card(s))", lead_id, anterior, novo, por, len(cards))
    return {**_estado({**lead, **campos}), "mudou": True, "cards": cards}
