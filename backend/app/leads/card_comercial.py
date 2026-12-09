"""Etapa do card movida por FATO, não por memória (frente F8, decisões 44 e 45 de 30/11/2026).

Medido em 30/11/2026: desde 06/10 nenhum card dos funis do João foi para "Proposta Enviada"
nem "Fechado Ganho". No mesmo período ele fez 145 orçamentos e houve 319 vendas. O painel
lê a coluna do Kanban, então mostrava "Ganho = 0".

Este módulo decide QUAL card do lead um fato comercial move:

- venda válida (Bling ou CRM)  → `fechar_card_por_venda`: o card aberto de prospecção vai
  para "Fechado Ganho" com o valor da venda, e a venda passa a apontar para ele
  (`sales.deal_id`, o que a D7 exige para contar na conversão do funil). Sem card, cria um
  já fechado no funil do João do segmento do lead.
- orçamento criado             → `card_para_orcamento`: devolve o card a vincular (e cria um
  em "Proposta Enviada" quando o lead não tem nenhum nos funis do João).

Funis por UUID, nunca por nome: nome de funil é editável na tela e já extraviou cards
duas vezes (ver `app/leads/reposicao.py`).

NADA aqui envia mensagem nem agenda follow-up. A cadência de proposta do João está pausada
(decisão 1) e a matrícula só existe com `followup_joao_cadencia.ativa = true`.

Fail-soft em tudo: a venda e o orçamento já estão gravados quando isto roda; um card que
não andou é log de erro, nunca exceção para quem chamou.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from app.db.supabase import get_supabase

logger = logging.getLogger(__name__)

PIPELINE_JOAO_ATACADO = "9706a14a-3d9a-413b-bceb-26838fc2cc45"
PIPELINE_JOAO_PL = "24fb6ce8-6b7b-4612-970d-8debb8c041b7"
PIPELINE_JOAO_REPOSICAO_ATACADO = "79e35e6b-01d1-482a-bdf0-64c733ff1ca4"
PIPELINE_JOAO_REPOSICAO_PL = "9c027143-72f6-42d6-861f-a494ba5bbb4f"
PIPELINE_VALERIA_ATACADO = "bda5a3c1-d12b-4df8-bf94-f0e1b9bb0bdb"
PIPELINE_VALERIA_PL = "4b70553e-a111-4679-8fa1-e79c12b3c17b"
PIPELINE_DEGUSTACAO = "28512569-84d4-4319-ac3d-d4eef6843027"   # o mesmo de leads/reposicao.py
PIPELINE_JOAO_RECUPERACAO = "fa94029b-d524-4550-919e-67233dfe3a94"   # funil legado, não arquivado

# Ordem = prioridade. O card do João vence o da Valéria: é nele que o vendedor trabalha.
FUNIS_PROSPECCAO: tuple[str, ...] = (
    PIPELINE_JOAO_ATACADO, PIPELINE_JOAO_PL,
    PIPELINE_VALERIA_ATACADO, PIPELINE_VALERIA_PL,
)
# Orçamento também é feito para cliente de recompra: o card de Reposição conta.
# S3a (K1): quem está na Degustação recebe o orçamento no card da Degustação (vai para
# "Proposta enviada" ali); sem isto nasceria um segundo card em João - Atacado.
FUNIS_ORCAMENTO: tuple[str, ...] = (
    PIPELINE_DEGUSTACAO,
    PIPELINE_JOAO_ATACADO, PIPELINE_JOAO_PL,
    PIPELINE_JOAO_REPOSICAO_ATACADO, PIPELINE_JOAO_REPOSICAO_PL,
    # H95 (09/12/2026): sem ele, quem só tinha card na Recuperação ganhava um card novo em
    # "Proposta Enviada" a cada orçamento (2 casos em 07/12). Por último na prioridade.
    PIPELINE_JOAO_RECUPERACAO,
)
FUNIL_DO_SEGMENTO: dict[str, str] = {
    "atacado": PIPELINE_JOAO_ATACADO,
    "private_label": PIPELINE_JOAO_PL,
}

ETAPA_GANHO = "fechado_ganho"
ETAPA_PROPOSTA = "proposta_enviada"
ETAPAS_FECHADAS = frozenset({
    "fechado_ganho", "fechado_perdido", "perdido", "encerrado", "recuperado", "descadastrado",
})


# ── Banco: funções de módulo, para os testes trocarem a persistência inteira ─────────
def _cards_do_lead(lead_id: str) -> list[dict[str, Any]]:
    """Todos os cards do lead, com a `key` da etapa atual em `etapa_key`."""
    sb = get_supabase()
    cards = getattr(sb.table("deals")
                    .select("id, pipeline_id, stage_id, value, closed_at, created_at")
                    .eq("lead_id", lead_id).limit(200).execute(), "data", None) or []
    ids = sorted({c["stage_id"] for c in cards if c.get("stage_id")})
    chaves: dict[str, str] = {}
    if ids:
        etapas = getattr(sb.table("pipeline_stages").select("id, key")
                         .in_("id", ids).execute(), "data", None) or []
        chaves = {e["id"]: e.get("key") for e in etapas}
    return [{**c, "etapa_key": chaves.get(c.get("stage_id"))} for c in cards]


def _etapa_id(pipeline_id: str, key: str) -> str | None:
    res = getattr(get_supabase().table("pipeline_stages").select("id")
                  .eq("pipeline_id", pipeline_id).eq("key", key)
                  .limit(1).execute(), "data", None) or []
    return res[0]["id"] if res else None


def _atualizar_card(deal_id: str, campos: dict[str, Any]) -> None:
    get_supabase().table("deals").update(campos).eq("id", deal_id).execute()


def _card(deal_id: str) -> dict[str, Any] | None:
    res = getattr(get_supabase().table("deals").select("id, closed_at")
                  .eq("id", deal_id).limit(1).execute(), "data", None) or []
    return res[0] if res else None


def _venda(sale_id: str) -> dict[str, Any] | None:
    res = getattr(get_supabase().table("sales")
                  .select("id, lead_id, deal_id, value, status, sold_at")
                  .eq("id", sale_id).limit(1).execute(), "data", None) or []
    return res[0] if res else None


def _vincular_venda(sale_id: str, deal_id: str) -> None:
    get_supabase().table("sales").update({"deal_id": deal_id}).eq("id", sale_id).execute()


def _lead(lead_id: str) -> dict[str, Any] | None:
    from app.leads.service import get_lead
    return get_lead(lead_id)


def _criar_card(lead_id: str, titulo: str, pipeline_id: str, etapa_key: str,
                segmento: str | None) -> dict[str, Any]:
    from app.leads.service import create_deal
    return create_deal(lead_id, titulo, segmento, pipeline_id=pipeline_id, stage_key=etapa_key)


# ── Decisão (pura) ───────────────────────────────────────────────────────────────────
def card_esta_aberto(card: dict[str, Any]) -> bool:
    return not card.get("closed_at") and card.get("etapa_key") not in ETAPAS_FECHADAS


def escolher_card_aberto(cards: list[dict[str, Any]],
                         funis: tuple[str, ...]) -> dict[str, Any] | None:
    """O card aberto do lead num dos `funis`: primeiro pela ordem dos funis, depois o
    mais novo. Card de funil fora da lista (importação, Reativação, Blacklist) nunca é
    escolhido: mover um desses esconderia do João o card que ele procura."""
    candidatos = [c for c in cards if c.get("pipeline_id") in funis and card_esta_aberto(c)]
    if not candidatos:
        return None
    candidatos.sort(key=lambda c: str(c.get("created_at") or ""), reverse=True)
    candidatos.sort(key=lambda c: funis.index(c["pipeline_id"]))
    return candidatos[0]


def funil_do_segmento(segmento: str | None) -> str | None:
    return FUNIL_DO_SEGMENTO.get((segmento or "").strip().lower())


def _valor(v: Any) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _agora() -> str:
    return datetime.now(timezone.utc).isoformat()


# ── Decisão 44: venda fecha o card ───────────────────────────────────────────────────
def fechar_card_por_venda(sale_id: str | None) -> dict[str, Any]:
    """Venda válida → card de prospecção em "Fechado Ganho". Devolve `{"acao", "deal_id"}`.

    acao: `fechado` (card aberto movido), `criado` (lead sem card: nasce fechado),
    `ja_vinculada` (a venda já tem card: o CRM cuidou), `cancelada`, `sem_segmento`
    (lead sem card e sem segmento B2B: não dá para saber o funil; nada é criado) ou `erro`.

    Idempotente: a segunda chamada para a mesma venda cai em `ja_vinculada`.
    """
    nada = {"acao": "erro", "deal_id": None}
    if not sale_id:
        return nada
    try:
        venda = _venda(sale_id)
        if not venda or not venda.get("lead_id"):
            return nada
        if venda.get("status") == "cancelada":
            return {"acao": "cancelada", "deal_id": None}
        if venda.get("deal_id"):
            return {"acao": "ja_vinculada", "deal_id": venda["deal_id"]}

        lead_id = venda["lead_id"]
        valor = _valor(venda.get("value"))
        quando = venda.get("sold_at") or _agora()
        card = escolher_card_aberto(_cards_do_lead(lead_id), FUNIS_PROSPECCAO)

        if card:
            etapa = _etapa_id(card["pipeline_id"], ETAPA_GANHO)
            if not etapa:
                logger.warning("[CARD] funil %s sem etapa %s; card %s fica onde está",
                               card["pipeline_id"], ETAPA_GANHO, card["id"])
                return nada
            _atualizar_card(card["id"], {"stage_id": etapa, "value": valor,
                                         "closed_at": quando, "updated_at": _agora()})
            _vincular_venda(sale_id, card["id"])
            logger.info("[CARD] venda %s fechou o card %s como Ganho (R$ %.2f)",
                        sale_id, card["id"], valor)
            return {"acao": "fechado", "deal_id": card["id"]}

        from app.leads.service import segmento_do_lead
        lead = _lead(lead_id) or {}
        segmento = segmento_do_lead(lead)
        funil = funil_do_segmento(segmento)
        if not funil:
            logger.info("[CARD] venda %s: lead %s sem card e sem segmento B2B; nada criado",
                        sale_id, lead_id)
            return {"acao": "sem_segmento", "deal_id": None}
        nome = lead.get("name") or lead.get("phone") or "Cliente"
        novo = _criar_card(lead_id, f"{nome} - Venda", funil, ETAPA_GANHO, segmento)
        _atualizar_card(novo["id"], {"value": valor, "closed_at": quando,
                                     "updated_at": _agora()})
        _vincular_venda(sale_id, novo["id"])
        logger.info("[CARD] venda %s: card %s criado já em Ganho (lead %s)",
                    sale_id, novo["id"], lead_id)
        return {"acao": "criado", "deal_id": novo["id"]}
    except Exception:  # noqa: BLE001 — a venda já está gravada
        logger.exception("[CARD] venda %s gravada, mas o card não foi fechado", sale_id)
        return nada


# ── Decisão 45: orçamento vincula o card ─────────────────────────────────────────────
def card_para_orcamento(lead_id: str | None, deal_id: str | None = None, *,
                        criar: bool = True) -> str | None:
    """O card que o orçamento deve vincular. `deal_id` informado pela tela manda.

    Sem ele: o card aberto do lead nos funis do João (prospecção antes de Reposição).
    Sem nenhum: cria um em "Proposta Enviada" no funil do João do segmento do lead.
    Lead sem segmento B2B e sem card → card em "João - Atacado" (decisão N8 do Rafael,
    30/11/2026): orçamento do João é B2B por definição, e em out–nov 63 de 124 leads com
    orçamento não tinham segmento. Se for private label, o João arrasta.

    `criar=False` (H37, 07/12/2026: orçamento só de kit): vincula o card aberto, se houver,
    mas não cria nenhum.
    """
    if deal_id:
        return deal_id
    if not lead_id:
        return None
    try:
        card = escolher_card_aberto(_cards_do_lead(lead_id), FUNIS_ORCAMENTO)
        if card:
            return card["id"]
        if not criar:
            return None
        from app.leads.service import segmento_do_lead
        lead = _lead(lead_id) or {}
        segmento = segmento_do_lead(lead)
        funil = funil_do_segmento(segmento)
        if not funil:
            # N8: sem segmento B2B o destino é "João - Atacado". A categoria do card não
            # herda 'consumo' nem outro segmento: fica vazia, o funil é que diz onde ele está.
            logger.info("[CARD] orçamento do lead %s: sem segmento B2B; card em João - Atacado",
                        lead_id)
            funil, segmento = PIPELINE_JOAO_ATACADO, None
        nome = lead.get("name") or lead.get("phone") or "Cliente"
        novo = _criar_card(lead_id, f"{nome} - Orçamento", funil, ETAPA_PROPOSTA, segmento)
        return novo.get("id")
    except Exception:  # noqa: BLE001 — o orçamento já existe no ERP
        logger.exception("[CARD] orçamento do lead %s: card não resolvido", lead_id)
        return None


def gravar_valor_do_orcamento(deal_id: str | None, total: Any) -> bool:
    """Valor do card = total do orçamento mais recente. Card já fechado não muda."""
    if not deal_id:
        return False
    try:
        card = _card(deal_id)
        if not card or card.get("closed_at"):
            return False
        _atualizar_card(deal_id, {"value": _valor(total), "updated_at": _agora()})
        return True
    except Exception:  # noqa: BLE001
        logger.exception("[CARD] valor do orçamento não gravado no card %s", deal_id)
        return False
