# backend/app/conversions/eligibility.py
"""Regras de elegibilidade — funções puras, sem I/O.

O "clique atribuído" de um evento é a entrada mais recente do lead, da mesma plataforma, que
aconteceu ANTES do evento e dentro da janela. `leads.ctwa_clid` é sobrescrito a cada clique
novo, então a fonte do histórico é a linha do tempo (`lead_events` tipo `entrada`).
"""
import hashlib
import os
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from app.leads import lead_bom

# Meta: janela de atribuição padrão por clique (7 dias) — e a CAPI recusa event_time > 7 dias.
# Google: clique importável até 90 dias.
WINDOW = {"meta": timedelta(days=7), "google": timedelta(days=90)}
# Compra na Meta (decisão 42 do Rafael, 30/11/2026): janela clique→compra de 90 dias. O limite de
# 7 dias da CAPI é entre `event_time` e o ENVIO (doc "Server Event Parameters"), não entre clique e
# evento: compra de hoje com clique de 20 dias atrás é aceita. O pedido de R$ 500+ leva 20 dias na
# mediana, e com 7 dias só 3 de 6 compras chegavam à Meta. Se a Meta ATRIBUI ao anúncio depois de
# 7 dias do clique não está na documentação oficial: por isso é configurável.
META_PURCHASE_WINDOW_DAYS = 90
CLICK_TYPES = {"meta": ("ctwa_clid",), "google": ("gclid", "gbraid", "wbraid")}
_PLATFORM_OF = {t: p for p, ts in CLICK_TYPES.items() for t in ts}

# Janela retroativa: idade máxima do EVENTO para entrar na fila e ser enviado. Padrão 90 (= a janela
# de clique do Google, decisão do Rafael em 14/10: é o que está configurado nas ações do Google Ads).
# As janelas das plataformas (WINDOW) continuam valendo por cima.
MAX_BACKFILL_DAYS = 90


def backfill_window(days: int | None = None) -> timedelta:
    """`days` explícito (CLI) ou `CONVERSIONS_BACKFILL_DAYS`; ausente/inválido → 90; limitado a 1..90."""
    if days is None:
        try:
            days = int((os.getenv("CONVERSIONS_BACKFILL_DAYS") or "").strip())
        except ValueError:
            days = MAX_BACKFILL_DAYS
    return timedelta(days=max(1, min(days, MAX_BACKFILL_DAYS)))


def dry_run_enabled() -> bool:
    return (os.getenv("CONVERSIONS_DRY_RUN") or "").strip().lower() in ("1", "true", "yes", "on")


def opportunity_enabled() -> bool:
    """`CONVERSIONS_OPPORTUNITY_ENABLED` (padrão DESLIGADA): se a varredura gera o estágio
    `opportunity` (`Oportunidade_Criada` no Google, `InitiateCheckout` na Meta).

    Decisão P1 do Rafael (04/12/2026). Com a F8 todo orçamento move o card para "Proposta Enviada"
    e o gatilho `trg_lead_events_deals_etapa` grava `etapa/proposta_enviada`, que é uma das duas
    fontes da oportunidade (`sweep.opportunity_from`). Sem esta chave o evento, parado desde
    11/09/2026, voltaria a sair a cada orçamento. A M1 reservou `Oportunidade_Criada` ao "lead bom"
    marcado pelo vendedor: até essa marcação existir, nenhuma oportunidade sai. O card continua
    andando; só o evento fica parado. Evento enviado não tem volta: por isso nasce desligada."""
    return (os.getenv("CONVERSIONS_OPPORTUNITY_ENABLED") or "").strip().lower() in ("1", "true", "yes", "on")


def age_bucket(age: timedelta) -> str:
    """Faixa de idade do evento no relatório de simulação."""
    if age <= timedelta(days=7):
        return "0-7d"
    if age <= timedelta(days=30):
        return "8-30d"
    return "31-90d"

# Repasses que NÃO são qualificação: o fallback de LLM fora do ar repassa todo mundo, o bot de
# Recuperação trabalha a base própria (não é tráfego pago) e escalonamento é reclamação.
_MOTIVOS_EXCLUIDOS = ("ia temporariamente indisponível", "bot de recuperação", "escalonamento")

SEGMENTOS = ("atacado", "private_label")


@dataclass(frozen=True)
class Click:
    platform: str
    click_id: str
    click_id_type: str
    click_at: datetime
    campaign_name: str | None


def parse_ts(v: Any) -> datetime | None:
    if not v:
        return None
    if isinstance(v, datetime):
        return v
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        return None


def _txt(v: Any) -> str:
    return v.strip() if isinstance(v, str) else ""


def clicks_from_entradas(entradas: list[dict[str, Any]]) -> list[Click]:
    """Uma entrada pode ter mais de um ID (raro); cada ID vira um Click."""
    out: list[Click] = []
    for e in entradas:
        at = parse_ts(e.get("occurred_at"))
        meta = e.get("metadata") or {}
        if at is None:
            continue
        # Nome da campanha: o resolvido pelo anúncio Meta (`campanha_nome`); sem ele (Google, ou
        # anúncio Meta ainda não sincronizado), o `utm_campaign` cru da entrada.
        campanha = _txt(meta.get("campanha_nome")) or _txt(meta.get("utm_campaign")) or None
        for ctype, platform in _PLATFORM_OF.items():
            cid = (meta.get(ctype) or "").strip()
            if cid:
                out.append(Click(platform, cid, ctype, at, campanha))
    return out


def clicks_from_lead_fallback(lead: dict[str, Any], known: list[Click]) -> list[Click]:
    """Lead com ID de clique que nunca virou entrada (4 de 699 no Google em 08/10/2026):
    usa `created_at` como hora do clique."""
    known_ids = {c.click_id for c in known}
    at = parse_ts(lead.get("created_at"))
    if at is None:
        return []
    out = []
    for ctype, platform in _PLATFORM_OF.items():
        cid = (lead.get(ctype) or "").strip()
        if cid and cid not in known_ids:
            out.append(Click(platform, cid, ctype, at, None))
    return out


def click_window(platform: str, stage: str | None = None) -> timedelta:
    """Janela clique→evento. Só a compra na Meta sai do padrão
    (`CONVERSIONS_META_PURCHASE_WINDOW_DAYS`: padrão 90, limitado a 7..90; inválido → 90) e, pela
    E25, o "lead bom" (`CONVERSIONS_META_LEAD_BOM_WINDOW_DAYS`, padrão 90)."""
    if platform == "meta" and stage == "lead_bom":
        return lead_bom.janela_meta()
    if platform == "meta" and stage == "purchase":
        try:
            dias = int((os.getenv("CONVERSIONS_META_PURCHASE_WINDOW_DAYS") or "").strip())
        except ValueError:
            dias = META_PURCHASE_WINDOW_DAYS
        return timedelta(days=max(WINDOW["meta"].days, min(dias, MAX_BACKFILL_DAYS)))
    return WINDOW[platform]


def attributed_click(clicks: list[Click], platform: str, event_at: datetime,
                     stage: str | None = None) -> Click | None:
    window = click_window(platform, stage)
    cands = [c for c in clicks
             if c.platform == platform and c.click_at <= event_at and event_at - c.click_at <= window]
    return max(cands, key=lambda c: c.click_at) if cands else None


def segment_for(lead_stage: str | None) -> str:
    return lead_stage if lead_stage in SEGMENTOS else "geral"


def qualified_handoff_ok(handoff: dict[str, Any] | None) -> bool:
    if not handoff or not parse_ts(handoff.get("at")):
        return False
    motivo = (handoff.get("motivo") or "").strip().lower()
    return not motivo.startswith(_MOTIVOS_EXCLUIDOS)


# ── Segmento real e "qualificado" (decisões 22 e 42 do Rafael, 30/11/2026) ──────────────────

# Rótulo do botão que o lead tocou → segmento. Reserva enquanto o repasse dos botões não grava
# `leads.segmento` (correção da frente F2): desde 01/10/2026 o fluxo de botões deixava o segmento
# nulo e 280 de 284 eventos saíram como "geral". Menu N0 do `valeria_registry` e os botões das
# landing pages.
ROTULO_SEGMENTO = {
    "Pro meu negócio": "atacado",
    "Quero revender café e tenho CNPJ": "atacado",
    "Com a minha marca": "private_label",
    "Quero criar minha marca e tenho CNPJ": "private_label",
    "Já tenho minha marca e tenho CNPJ": "private_label",
    "Pra consumo próprio": "consumo",
    "Pra exportação": "exportacao",
}
_SEGMENTOS_REAIS = ("atacado", "private_label", "consumo", "exportacao")

REGRA_REPASSE = "repasse"
REGRA_DECISAO22 = "decisao22"

def qualified_rule() -> str:
    """`CONVERSIONS_QUALIFIED_RULE`: `repasse` (padrão, o comportamento de antes: todo repasse é
    "qualificado") ou `decisao22` (só repasse com `metadata.handoff.qualificado_regra = true`). A
    chave existe porque esse campo é gravado pelo fluxo de botões novo (frente F2): ligar `decisao22`
    antes de ele estar em produção zeraria o evento de lead nas duas plataformas. Vale para Meta e
    Google (decisão N57)."""
    v = (os.getenv("CONVERSIONS_QUALIFIED_RULE") or "").strip().lower()
    return REGRA_DECISAO22 if v == REGRA_DECISAO22 else REGRA_REPASSE


def _seg(v: Any) -> str | None:
    v = _txt(v).lower()
    return v if v in _SEGMENTOS_REAIS else None


def segmento_clicado(conteudos: list[str]) -> str | None:
    """Segmento do PRIMEIRO botão de segmento tocado (`conteudos` em ordem cronológica)."""
    for c in conteudos:
        seg = ROTULO_SEGMENTO.get(_txt(c))
        if seg:
            return seg
    return None


def segmento_real(segmento_lead: str | None, lead: dict[str, Any], ramo: str | None = None,
                  clicado: str | None = None) -> str | None:
    """Segmento do lead para o sinal: o canônico (`leads.segmento`/`stage`); sem ele, o do
    repasse, o ramo do fluxo de botões (`flow_state.ramo`) e, por fim, o botão tocado. Devolve
    atacado | private_label | consumo | exportacao | None."""
    md = lead.get("metadata") or {}
    handoff = md.get("handoff") if isinstance(md.get("handoff"), dict) else {}
    return _seg(segmento_lead) or _seg(handoff.get("segmento")) or _seg(ramo) or _seg(clicado)


def qualificado_pela_regra(handoff: dict[str, Any] | None) -> bool:
    """Repasse de lead QUALIFICADO pela decisão 22 (tipo de negócio, intenção de pedir R$ 500+, viu
    preço e mínimo e disse que serve, deu prazo; CNPJ/MEI só na revenda de atacado: private label e
    brinde não exigem, decisões 9 e N23).

    Quem avalia a regra é o fluxo de botões (`button_flow/valeria_resumo.qualifica`, F2), que grava
    o resultado no carimbo `leads.metadata.handoff.qualificado_regra` e no evento `repasse` (o
    painel da F8 lê o evento). Aqui é só leitura: vale `True` explícito. Repasse da IA e repasse
    antigo não têm o campo → não qualificado. "Pediu humano" sem fechar a regra vem `False`."""
    return isinstance(handoff, dict) and handoff.get("qualificado_regra") is True


def qualified_event_at(lead: dict[str, Any], segmento: str | None, rule: str | None = None) -> datetime | None:
    """Hora do evento `qualified`, ou None se o lead não gera esse evento.

    - `repasse` (padrão): a regra de produção (`qualified_handoff_ok`), na hora do repasse, para
      QUALQUER segmento, consumo incluído. Decisão D4 do Rafael (04/12/2026): o evento de lead sai
      exatamente como hoje; o corte do consumo que a F6 trazia foi removido (P2). O contrato está
      em `tests/test_contrato_sinal_2026_12_05.py`;
    - `decisao22` (chave aposentada pela D4 + M1; não ligar): além disso, o repasse precisa ter
      `qualificado_regra = true` e o segmento ser atacado ou private label."""
    handoff = (lead.get("metadata") or {}).get("handoff")
    if not qualified_handoff_ok(handoff):
        return None
    if (rule or qualified_rule()) == REGRA_DECISAO22:
        if segmento not in SEGMENTOS or not qualificado_pela_regra(handoff):
            return None
    return parse_ts(handoff.get("at"))


def stage_allowed(stage: str, ja_era_cliente: bool | None) -> bool:
    """Quem já era cliente só gera venda: lead/qualificado dele ensinariam o algoritmo a
    buscar a base atual. NULL = o sistema não sabe → trata como novo.

    O "lead bom" também sai para quem já era cliente (E25 do Rafael, 05/12/2026): é o vendedor
    dizendo que aquele contato vale a pena, cliente antigo ou não."""
    return stage in ("purchase", "lead_bom") or ja_era_cliente is not True


def build_dedupe_key(platform: str, stage: str, click_id: str, sale_id: str | None,
                     lead_id: str | None = None) -> str:
    if stage == "purchase":
        return f"{platform}:purchase:{sale_id}"
    if stage == "lead_bom":
        # Uma vez por lead e por plataforma (M1): clique novo ou remarcação não geram outro.
        return f"{platform}:lead_bom:{lead_id}"
    return f"{platform}:{stage}:{click_id}"


def build_event_id(stage: str, lead_id: str, click_id: str, sale_id: str | None) -> str:
    """Mesmo ID nas duas plataformas (event_id na Meta, transactionId no Google)."""
    if stage == "purchase":
        return f"purchase:{sale_id}"
    h = hashlib.sha256(click_id.encode()).hexdigest()[:12]
    return f"{stage}:{lead_id}:{h}"
