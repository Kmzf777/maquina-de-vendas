"""Funil "João - Degustação": quem comprou o kit e ainda não fez pedido (S3a, 05/12/2026).

Decisões do Rafael (DECISOES.md da investigação do CRM): KIT, K1, K8, G1, E2, E17 e E21.

Uma função decide tudo, `apos_venda(sale_id)`, chamada depois de a venda e os itens estarem
gravados:

- ENTRADA. Venda válida COM kit (`sales.tipo = 'kit'`: um dos ids de `follow_up/kit.py`, mesmo com outro
  produto junto, E2) de lead sem pedido anterior que não seja kit. O MESMO card aberto do lead
  vai para "Kit enviado"; sem card, nasce ali. A venda NÃO fecha o card (G1).
- NÃO ENTRA. Quem já é cliente (tem pedido válido sem kit). Quem tem venda antiga sem tipo
  (manual sem item): não dá para saber se já era cliente, espera a conferência (cautela da K7).
- SEGUNDO KIT. Card já aberto na Degustação: nada muda, em nenhuma etapa.
- SAÍDA. Primeira venda válida SEM kit de quem tem card aberto na Degustação: o card fecha como
  Ganho, a venda aponta para ele e abre a Reposição do segmento, em "Cliente Ativo"
  (`reposicao.ensure_reposicao_deal`).

Segmento do card (E17), nesta ordem: `leads.segmento` (atacado ou private label); senão o funil
de onde o card veio; senão o ramo dos botões da conversa; senão "a definir" (`category` vazia).
Exportação e consumo não têm Reposição do João: entram como "a definir". Quando o segmento sai
do funil ou do ramo e o lead não tinha nenhum, ele também é gravado no lead (nunca por cima).

CONTRATO COM A CADÊNCIA (crm-s3b-cadencia): funil `PIPELINE_DEGUSTACAO`; o pós-kit roda na etapa
`ETAPA_KIT_ENVIADO`; sem resposta depois do último toque, a cadência move para
`ETAPA_EM_ATENCAO` (E21). O relógio é a data da venda do kit (`sales.sold_at` da venda
`tipo = 'kit'` válida mais recente do lead), não a entrada na etapa.

CONTRATO COM A TROCA DE SEGMENTO (crm-s5-leadbom, E17 e E25): antes de mover o card de funil,
chame `ao_trocar_segmento(lead_id, segmento)`. Devolveu True: o lead está na Degustação, o card
fica onde está e só o segmento do card mudou; não mova.

Nada aqui envia mensagem nem agenda follow-up. Fail-soft em tudo: a venda já está gravada
quando isto roda; card que não andou é log de erro, nunca exceção para quem chamou.

Banco antigo (migração 20261205_s3a ainda não aplicada): sem a etapa "Kit enviado" a resposta é
`funil_ausente` e nada é tocado.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Iterable, Mapping

from app.db.supabase import get_supabase
from app.leads.reposicao import PIPELINE_DEGUSTACAO
from app.leads.segmento import SEGMENTOS_B2B, normalizar_segmento

logger = logging.getLogger(__name__)

PIPELINE_JOAO_ATACADO = "9706a14a-3d9a-413b-bceb-26838fc2cc45"
PIPELINE_JOAO_PL = "24fb6ce8-6b7b-4612-970d-8debb8c041b7"
PIPELINE_VALERIA_ATACADO = "bda5a3c1-d12b-4df8-bf94-f0e1b9bb0bdb"
PIPELINE_VALERIA_PL = "4b70553e-a111-4679-8fa1-e79c12b3c17b"
PIPELINE_JOAO_REPOSICAO_ATACADO = "79e35e6b-01d1-482a-bdf0-64c733ff1ca4"
PIPELINE_JOAO_REPOSICAO_PL = "9c027143-72f6-42d6-861f-a494ba5bbb4f"

ETAPA_KIT_ENVIADO = "kit_enviado"
ETAPA_EM_CONVERSA = "respondeu"
ETAPA_PROPOSTA = "proposta_enviada"
ETAPA_EM_ATENCAO = "em_atencao"
ETAPA_GANHO = "fechado_ganho"
ETAPA_PERDIDO = "fechado_perdido"
# Ordem do quadro. É a mesma da migração (test_s3a_migracao.py confere).
ETAPAS: tuple[str, ...] = (ETAPA_KIT_ENVIADO, ETAPA_EM_CONVERSA, ETAPA_PROPOSTA,
                           ETAPA_EM_ATENCAO, ETAPA_GANHO, ETAPA_PERDIDO)
ETAPAS_FECHADAS = frozenset({
    "fechado_ganho", "fechado_perdido", "perdido", "encerrado", "recuperado", "descadastrado",
})

# Card que a entrada move, por prioridade: o do João vence o da Valéria (é nele que o vendedor
# trabalha). A Reposição vem por último: quem só comprou kit e está em "Cliente Ativo" tem o
# mesmo card levado para "Kit enviado" (E17). Funil fora desta lista (importação, Reativação,
# Blacklist, Arthur) nunca é tocado.
FUNIS_DE_ENTRADA: tuple[str, ...] = (
    PIPELINE_JOAO_ATACADO, PIPELINE_JOAO_PL,
    PIPELINE_VALERIA_ATACADO, PIPELINE_VALERIA_PL,
    PIPELINE_JOAO_REPOSICAO_ATACADO, PIPELINE_JOAO_REPOSICAO_PL,
)
SEGMENTO_DO_FUNIL: Mapping[str, str] = {
    PIPELINE_JOAO_ATACADO: "atacado",
    PIPELINE_VALERIA_ATACADO: "atacado",
    PIPELINE_JOAO_REPOSICAO_ATACADO: "atacado",
    PIPELINE_JOAO_PL: "private_label",
    PIPELINE_VALERIA_PL: "private_label",
    PIPELINE_JOAO_REPOSICAO_PL: "private_label",
}

TIPO_KIT = "kit"
TIPO_PEDIDO = "pedido"


# ── Decisão (pura) ───────────────────────────────────────────────────────────────────
def tipo_da_venda(itens: Iterable[Mapping[str, Any]] | None) -> str | None:
    """`kit` se algum item é um dos ids do kit degustação; `pedido` se há itens e nenhum é kit; sem item,
    None (não classificada). É o mesmo cálculo do gatilho `fn_lead_events_sale_items_kit`."""
    from app.follow_up.kit import venda_e_kit
    itens = list(itens or ())
    if not itens:
        return None
    return TIPO_KIT if venda_e_kit(itens) else TIPO_PEDIDO


def _b2b(valor: Any) -> str | None:
    seg = normalizar_segmento(valor if isinstance(valor, str) else None)
    return seg if seg in SEGMENTOS_B2B else None


def segmento_inferido(lead: Mapping[str, Any] | None, funil_de_origem: str | None,
                      ramo: str | None) -> str | None:
    """Segmento do card da Degustação (E17). None = "a definir"."""
    lead = lead or {}
    return (_b2b(lead.get("segmento")) or _b2b(lead.get("stage"))
            or SEGMENTO_DO_FUNIL.get(funil_de_origem or "")
            or _b2b(ramo))


def card_esta_aberto(card: Mapping[str, Any]) -> bool:
    return not card.get("closed_at") and card.get("etapa_key") not in ETAPAS_FECHADAS


def card_aberto_na_degustacao(cards: Iterable[Mapping[str, Any]]) -> Mapping[str, Any] | None:
    abertos = [c for c in cards
               if c.get("pipeline_id") == PIPELINE_DEGUSTACAO and card_esta_aberto(c)]
    abertos.sort(key=lambda c: str(c.get("created_at") or ""), reverse=True)
    return abertos[0] if abertos else None


def card_para_mover(cards: Iterable[Mapping[str, Any]]) -> Mapping[str, Any] | None:
    """O card aberto que a entrada leva para "Kit enviado": pela ordem de `FUNIS_DE_ENTRADA`,
    depois o mais novo."""
    candidatos = [c for c in cards
                  if c.get("pipeline_id") in FUNIS_DE_ENTRADA and card_esta_aberto(c)]
    if not candidatos:
        return None
    candidatos.sort(key=lambda c: str(c.get("created_at") or ""), reverse=True)
    candidatos.sort(key=lambda c: FUNIS_DE_ENTRADA.index(c["pipeline_id"]))
    return candidatos[0]


def historico_impede_entrada(venda_id: str, vendas: Iterable[Mapping[str, Any]]) -> str | None:
    """`ja_cliente` se o lead tem OUTRA venda válida de pedido; `venda_sem_tipo` se tem outra
    venda válida sem tipo; None se pode entrar. Kit anterior não impede."""
    outras = [v for v in vendas
              if v.get("id") != venda_id and v.get("status") != "cancelada"]
    if any(v.get("tipo") == TIPO_PEDIDO for v in outras):
        return "ja_cliente"
    if any(v.get("tipo") not in (TIPO_KIT, TIPO_PEDIDO) for v in outras):
        return "venda_sem_tipo"
    return None


def _valor(v: Any) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _agora() -> str:
    return datetime.now(timezone.utc).isoformat()


# ── Banco: funções de módulo, para os testes trocarem a persistência inteira ─────────
def _itens_por_venda(sale_ids: list[str]) -> dict[str, list[dict[str, Any]]]:
    if not sale_ids:
        return {}
    linhas = getattr(get_supabase().table("sale_items").select("sale_id, bling_product_id")
                     .in_("sale_id", sale_ids).limit(5000).execute(), "data", None) or []
    por_venda: dict[str, list[dict[str, Any]]] = {}
    for item in linhas:
        por_venda.setdefault(item["sale_id"], []).append(item)
    return por_venda


def _com_tipo(vendas: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Garante `tipo` em cada venda: o gravado em `sales.tipo`; sem ele (banco antigo ou venda
    anterior ao acerto), o calculado pelos itens; sem item, None."""
    faltam = [v["id"] for v in vendas if v.get("tipo") not in (TIPO_KIT, TIPO_PEDIDO)]
    itens = _itens_por_venda(faltam)
    return [v if v.get("tipo") in (TIPO_KIT, TIPO_PEDIDO)
            else {**v, "tipo": tipo_da_venda(itens.get(v["id"]))} for v in vendas]


def _venda(sale_id: str) -> dict[str, Any] | None:
    # `select("*")` de propósito: no banco sem a migração a coluna `tipo` não existe, e pedir
    # a coluna pelo nome faria a consulta inteira falhar.
    res = getattr(get_supabase().table("sales").select("*")
                  .eq("id", sale_id).limit(1).execute(), "data", None) or []
    return _com_tipo(res)[0] if res else None


def _vendas_do_lead(lead_id: str) -> list[dict[str, Any]]:
    res = getattr(get_supabase().table("sales").select("*")
                  .eq("lead_id", lead_id).limit(500).execute(), "data", None) or []
    return _com_tipo(res)


def _cards_do_lead(lead_id: str) -> list[dict[str, Any]]:
    """Todos os cards do lead, com a `key` da etapa atual em `etapa_key`."""
    sb = get_supabase()
    cards = getattr(sb.table("deals")
                    .select("id, pipeline_id, stage_id, category, value, closed_at, created_at")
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


def _lead(lead_id: str) -> dict[str, Any] | None:
    from app.leads.service import get_lead
    return get_lead(lead_id)


def _ramo_dos_botoes(lead_id: str) -> str | None:
    """Ramo clicado no fluxo de botões (`conversations.flow_state->>'ramo'`), da conversa mais
    recente que tiver um. É o mesmo dado que `fn_lead_b2b` usa quando o segmento está vazio."""
    res = getattr(get_supabase().table("conversations").select("flow_state, created_at")
                  .eq("lead_id", lead_id).limit(50).execute(), "data", None) or []
    res.sort(key=lambda c: str(c.get("created_at") or ""), reverse=True)
    for conversa in res:
        estado = conversa.get("flow_state")
        ramo = estado.get("ramo") if isinstance(estado, dict) else None
        if ramo:
            return str(ramo)
    return None


def _gravar_segmento_do_lead(lead_id: str, segmento: str) -> None:
    """Só preenche segmento VAZIO (`.is_("segmento", "null")`): nunca passa por cima do que o
    lead já tem, muito menos do que o João marcou à mão."""
    (get_supabase().table("leads").update({"segmento": segmento})
     .eq("id", lead_id).is_("segmento", "null").execute())


def _vincular_venda(sale_id: str, deal_id: str) -> None:
    get_supabase().table("sales").update({"deal_id": deal_id}).eq("id", sale_id).execute()


def _criar_card(lead_id: str, titulo: str, segmento: str | None) -> dict[str, Any]:
    from app.leads.service import create_deal
    return create_deal(lead_id, titulo, segmento,
                       pipeline_id=PIPELINE_DEGUSTACAO, stage_key=ETAPA_KIT_ENVIADO)


def _abrir_reposicao(lead_id: str, deal_id: str) -> None:
    from app.leads import reposicao
    reposicao.ensure_reposicao_deal(lead_id, deal_id=deal_id)


# ── Entrada e saída ──────────────────────────────────────────────────────────────────
def _resultado(acao: str, deal_id: str | None = None) -> dict[str, Any]:
    return {"acao": acao, "deal_id": deal_id}


def _entrar(venda: Mapping[str, Any], cards: list[dict[str, Any]],
            etapa_kit: str) -> dict[str, Any]:
    lead_id = venda["lead_id"]
    na_degustacao = card_aberto_na_degustacao(cards)
    if na_degustacao:
        logger.info("[DEGUSTACAO] venda %s: lead %s já tem o card %s na Degustação; nada muda",
                    venda["id"], lead_id, na_degustacao["id"])
        return _resultado("ja_na_degustacao", na_degustacao["id"])

    impede = historico_impede_entrada(venda["id"], _vendas_do_lead(lead_id))
    if impede:
        logger.info("[DEGUSTACAO] venda %s: lead %s não entra (%s)", venda["id"], lead_id, impede)
        return _resultado(impede)

    lead = _lead(lead_id) or {}
    card = card_para_mover(cards)
    segmento = segmento_inferido(lead, (card or {}).get("pipeline_id"), None)
    if not segmento:
        segmento = segmento_inferido(lead, None, _ramo_dos_botoes(lead_id))
    if segmento and not (lead.get("segmento") or "").strip():
        _gravar_segmento_do_lead(lead_id, segmento)

    if card:
        agora = _agora()
        _atualizar_card(card["id"], {
            "pipeline_id": PIPELINE_DEGUSTACAO, "stage_id": etapa_kit,
            "category": segmento, "entered_stage_at": agora, "updated_at": agora})
        logger.info("[DEGUSTACAO] venda %s: card %s movido para Kit enviado (segmento %s)",
                    venda["id"], card["id"], segmento or "a definir")
        return _resultado("entrou_movido", card["id"])

    nome = lead.get("name") or lead.get("phone") or "Cliente"
    novo = _criar_card(lead_id, f"{nome} - Degustação", segmento)
    logger.info("[DEGUSTACAO] venda %s: card %s criado em Kit enviado (segmento %s)",
                venda["id"], novo.get("id"), segmento or "a definir")
    return _resultado("entrou_criado", novo.get("id"))


def _sair(venda: Mapping[str, Any], cards: list[dict[str, Any]]) -> dict[str, Any]:
    card = card_aberto_na_degustacao(cards)
    if not card:
        return _resultado("nada")
    etapa_ganho = _etapa_id(PIPELINE_DEGUSTACAO, ETAPA_GANHO)
    if not etapa_ganho:
        logger.warning("[DEGUSTACAO] funil sem etapa %s; card %s fica onde está",
                       ETAPA_GANHO, card["id"])
        return _resultado("erro")
    _atualizar_card(card["id"], {
        "stage_id": etapa_ganho, "value": _valor(venda.get("value")),
        "closed_at": venda.get("sold_at") or _agora(), "updated_at": _agora()})
    _vincular_venda(venda["id"], card["id"])
    _abrir_reposicao(venda["lead_id"], card["id"])
    logger.info("[DEGUSTACAO] venda %s: card %s fechado como Ganho; Reposição aberta",
                venda["id"], card["id"])
    return _resultado("saiu", card["id"])


def apos_venda(sale_id: str | None) -> dict[str, Any]:
    """Decide entrada e saída da Degustação para uma venda já gravada. Devolve `{"acao", "deal_id"}`.

    acao: `entrou_movido`, `entrou_criado`, `ja_na_degustacao`, `ja_cliente`, `venda_sem_tipo`,
    `saiu`, `nada` (não é assunto da Degustação: quem chamou segue o fluxo de sempre),
    `cancelada`, `funil_ausente` ou `erro`.

    Idempotente: a segunda chamada para o mesmo kit cai em `ja_na_degustacao`; para o mesmo
    pedido, em `nada` (o card já está fechado). Nunca levanta.
    """
    if not sale_id:
        return _resultado("erro")
    try:
        venda = _venda(sale_id)
        if not venda or not venda.get("lead_id"):
            return _resultado("erro")
        if venda.get("status") == "cancelada":
            return _resultado("cancelada")
        tipo = venda.get("tipo")
        if tipo not in (TIPO_KIT, TIPO_PEDIDO):
            return _resultado("nada")
        etapa_kit = _etapa_id(PIPELINE_DEGUSTACAO, ETAPA_KIT_ENVIADO)
        if not etapa_kit:
            return _resultado("funil_ausente")
        cards = _cards_do_lead(venda["lead_id"])
        if tipo == TIPO_KIT:
            return _entrar(venda, cards, etapa_kit)
        return _sair(venda, cards)
    except Exception:  # noqa: BLE001 — a venda já está gravada
        logger.exception("[DEGUSTACAO] venda %s gravada, mas o card não foi resolvido", sale_id)
        return _resultado("erro")


def ao_trocar_segmento(lead_id: str | None, segmento: str | None) -> bool:
    """O segmento do lead foi trocado à mão (E17, E25). True = o lead tem card aberto na
    Degustação: o card FICA na Degustação e só o segmento dele muda (exportação e consumo viram
    "a definir"); quem chamou não deve mover o card de funil. False = não é da Degustação."""
    if not lead_id:
        return False
    try:
        card = card_aberto_na_degustacao(_cards_do_lead(lead_id))
        if not card:
            return False
        _atualizar_card(card["id"], {"category": _b2b(segmento), "updated_at": _agora()})
        return True
    except Exception:  # noqa: BLE001
        logger.exception("[DEGUSTACAO] troca de segmento do lead %s: card não atualizado", lead_id)
        return False
