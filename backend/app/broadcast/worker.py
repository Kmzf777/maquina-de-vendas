import asyncio
import logging
import os
import random
import re
from datetime import datetime, timezone, timedelta
from typing import NamedTuple

import httpx

from app.config import get_settings
from app.db.supabase import get_supabase, db_call
from app.broadcast import trava_48h
from app.db.paginacao import paginar
from app.whatsapp.registry import get_provider
from app.channels.service import get_channel_by_id
from app.broadcast.service import (
    get_pending_broadcast_leads,
    mark_broadcast_lead_sent,
    mark_broadcast_lead_failed,
    increment_broadcast_sent,
    increment_broadcast_failed,
    save_broadcast_lead_wamid,
    requeue_broadcast_lead,
)
from app.conversations.service import get_or_create_conversation, update_conversation, save_message
from app.templates.intent import dispatch_metadata, classify_template_intent, COLD_REACTIVATION
from app.templates.preflight import (
    indices_quick_reply,
    resolver_trilha_por_rotulos,
    rotulos_quick_reply,
)
from app.button_flow import flows
from app.leads.service import (
    update_lead, record_dispatch_note, is_lead_blacklisted, resolve_send_target,
    lead_is_customer, lead_recently_engaged, apply_optout_side_effects,
    append_lead_observation,
)
from app.follow_up.scheduler import process_due_followups, check_meta_channel_health

_ENV_TAG = "dev" if get_settings().is_dev_env else "production"
_META_API_BASE = "https://graph.facebook.com/v21.0"
_BILLING_ERROR_CODE = 131042

# ── 131049: cap de marketing POR USUÁRIO (não é falha nossa, nem permanente) ──
# A Meta limita quantos templates de MARKETING um usuário recebe por dia somando
# TODAS as marcas — o limite é dinâmico, não publicado, e o Brasil não está na lista
# de exclusão (só EEA/UK/Japão/Coreia). Se o lead já recebeu marketing de outra
# empresa hoje, o nosso é segurado mesmo estando dentro da nossa cota.
# A doc manda esperar >=24h antes de reenviar: retentar antes disso pode render
# MAIS 24h de suspensão. Por isso este código nunca vira `failed` (queimaria o lead
# e o dedup de 14 dias impediria a 2ª onda) nem retenta na hora: vira um estado
# próprio, `marketing_capped`, com `retry_after` no futuro.
_MARKETING_CAP_ERROR_CODE = 131049
MARKETING_CAPPED_STATUS = "marketing_capped"
_MARKETING_CAP_DEFER_HOURS = int(os.environ.get("BROADCAST_MARKETING_CAP_DEFER_HOURS", "24"))
# Trecho do title que a Meta manda no webhook de status para o 131049 ("This message
# was not delivered to maintain healthy ecosystem engagement"). O caminho assíncrono
# é o provável: a Meta ACEITA o send (HTTP 200 + wamid) e só reporta a retenção
# depois — exatamente como no 131042. Casar por este trecho + pelo código literal é
# estreito o bastante para nunca adotar um 131026 ("Message undeliverable").
_MARKETING_CAP_MESSAGE_HINTS = ("ecosystem", str(_MARKETING_CAP_ERROR_CODE))

# agent_profiles.kind do agente determinístico de botões (migration 20260820).
_KIND_BUTTON_FLOW = "button_flow"

# Classe de erro de TEMPLATE (wartime T3, defesa em profundidade do pre-flight):
# template inexistente/locale errado (132001, e o 404 cru que a Meta devolve p/
# tradução ausente), params errados (132000), formato inválido (132005/132007/132012).
# Um broadcast com template quebrado falha IGUAL para todos os leads — sem circuit
# breaker, queimaria a lista inteira lead a lead.
_TEMPLATE_ERROR_CODES = frozenset({132000, 132001, 132005, 132007, 132012})
# Nº de erros de template CONSECUTIVOS que pausa o broadcast. 3 tolera flukes
# isolados sem deixar a lista queimar.
_TEMPLATE_ERROR_PAUSE_THRESHOLD = 3
# Contador in-memory por broadcast_id, vivo só neste processo do worker: restart
# zera (aceitável — o broadcast pausado não volta sozinho e o dano por ciclo de
# vida do processo fica limitado a 3 leads).
_template_error_streaks: dict[str, int] = {}


# B7 (7b143561): etapas terminais. Disparo nunca tira um card dessas etapas.
TERMINAL_STAGE_KEYS = ("fechado_ganho", "fechado_perdido", "perdido", "encerrado")


def _mover_deals_do_disparo(sb, lead: dict, pipeline_id: str, stage_id: str) -> bool:
    """Move para a etapa-alvo só os deals ABERTOS do lead no funil. "Aberto" é decidido SÓ
    pela etapa (key fora de TERMINAL_STAGE_KEYS) — closed_at é ignorado, pois deals reabertos
    pelo kanban guardam closed_at antigo. Sem deal aberto → cria um card novo na etapa-alvo
    (o ganho/perdido fica intacto), exceto se o lead já tem deal nesse funil na própria
    etapa-alvo (mesmo terminal). Devolve True se algo mudou ou foi criado (é quando se grava
    deal_moved_at)."""
    deals = (
        sb.table("deals")
        .select("id, stage_id")
        .eq("lead_id", lead["id"])
        .eq("pipeline_id", pipeline_id)
        .execute()
    ).data or []
    stage_ids = sorted({d["stage_id"] for d in deals if d.get("stage_id")})
    keys: dict = {}
    if stage_ids:
        rows = sb.table("pipeline_stages").select("id,key").in_("id", stage_ids).execute().data or []
        keys = {r["id"]: r.get("key") for r in rows}
    abertos = [d for d in deals if keys.get(d.get("stage_id")) not in TERMINAL_STAGE_KEYS]
    if not abertos:
        if any(d.get("stage_id") == stage_id for d in deals):
            return False
        title = (lead.get("name") or lead.get("phone") or "Lead") + " - Oportunidade"
        sb.table("deals").insert({
            "lead_id": lead["id"],
            "title": title,
            "stage": "novo",
            "pipeline_id": pipeline_id,
            "stage_id": stage_id,
        }).execute()
        logger.info(
            "[BROADCAST] Created deal for lead %s in pipeline %s stage %s (open_deals=0, total=%d)",
            lead["id"], pipeline_id, stage_id, len(deals),
        )
        return True
    a_mover = [d["id"] for d in abertos if d.get("stage_id") != stage_id]
    if not a_mover:
        return False
    sb.table("deals").update({
        "stage_id": stage_id,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }).in_("id", a_mover).execute()
    logger.info(
        "[BROADCAST] Moved deals for lead %s to pipeline %s stage %s (deals_updated=%d, skipped_terminal=%d)",
        lead["id"], pipeline_id, stage_id, len(a_mover), len(deals) - len(abertos),
    )
    return True


def _is_template_error(status_code: int | None, meta_err: dict) -> bool:
    """True se o erro Meta é da classe 'template quebrado' (falha igual p/ todo lead)."""
    code = meta_err.get("code")
    try:
        code = int(code)
    except (TypeError, ValueError):
        code = None
    if code in _TEMPLATE_ERROR_CODES:
        return True
    # 404 de template: locale inexistente devolve HTTP 404 sem código estável
    # (incidente automacao_valeria_to_joao pt_BR→404). Casa por status + menção
    # a template na mensagem para não engolir 404 de endpoint/recurso genérico.
    if status_code == 404 and "template" in str(meta_err.get("message", "")).lower():
        return True
    return False


def _is_marketing_cap_error(meta_err: dict) -> bool:
    """True se a Meta segurou a mensagem pelo cap de marketing do USUÁRIO (131049)."""
    code = meta_err.get("code")
    try:
        code = int(code)
    except (TypeError, ValueError):
        code = None
    if code == _MARKETING_CAP_ERROR_CODE:
        return True
    return _looks_like_marketing_cap(meta_err.get("message") or meta_err.get("title") or "")


def _looks_like_marketing_cap(error_message: str | None) -> bool:
    """True se o texto da falha é a retenção por cap de marketing.

    Existe porque o 131049 chega majoritariamente pelo webhook de status, e lá o que
    sobra em broadcast_leads.error_message é o `title` da Meta — o código numérico se
    perde (meta_router grava `title` e só cai no code quando não há title).
    """
    texto = (error_message or "").lower()
    return any(hint in texto for hint in _MARKETING_CAP_MESSAGE_HINTS)

# A cadência/orquestração dos ticks vive em app/worker/main.py (uma task
# asyncio isolada por domínio, acordada por eventos com fallback) — este módulo
# expõe apenas as funções de domínio. Histórico de dimensionamento de egress:
# o tick era 5s e estourava a cota Free do Supabase; hoje cada domínio tem
# intervalo próprio definido em TASK_SPECS.

# Lotes de lead_ids por query no reconcile (limite prático de URL do PostgREST
# com UUIDs em `in.(...)`).
_RECONCILE_ID_CHUNK = 100

# Confirmação de entrega assíncrona. A Meta aceita o send (HTTP 200 + wamid,
# message_status="accepted") e só confirma a entrega física depois, via webhook de
# status. Uma mensagem que fica em "accepted" além deste limite provavelmente nunca
# recebeu callback — o canal está "silencioso" (sem webhook de status assinado para o
# phone_number_id). O corte é folgado: callbacks reais chegam em segundos.
DELIVERY_CONFIRMATION_TIMEOUT_MINUTES = 30
# Janela de varredura (piso) — evita reprocessar histórico antigo a cada tick.
_DELIVERY_LIMBO_LOOKBACK_HOURS = 24
# Teto de linhas por tick (defesa de Egress; paridade com reconcile_broadcast_replies).
_DELIVERY_LIMBO_LIMIT = 200
# A partir de quantas mensagens não confirmadas no MESMO canal, num tick, disparamos
# o alerta de "canal silencioso" (webhook de status quebrado).
_SILENT_CHANNEL_ALERT_THRESHOLD = 3

logger = logging.getLogger(__name__)


async def _preflight_channel_check(channel: dict) -> bool:
    """Live GET to Meta API before each broadcast batch.

    Returns True (proceed) if the channel responds OK.
    Returns False if the channel has an auth error.
    On network error or non-auth failure returns True optimistically — billing
    issues are caught in real-time during the per-lead send and handled there.

    Side effect: auto-resolves open billing alerts when Meta API responds OK,
    so the user doesn't have to wait for the hourly health check after fixing payment.
    """
    config = channel.get("provider_config") or {}
    phone_number_id = config.get("phone_number_id", "")
    access_token = config.get("access_token", "")
    if not phone_number_id or not access_token:
        return True

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(
                f"{_META_API_BASE}/{phone_number_id}",
                params={"fields": "id,quality_rating"},
                headers={"Authorization": f"Bearer {access_token}"},
            )

        if resp.is_success:
            # Channel reachable — auto-resolve stale billing alerts so retries are unblocked
            try:
                sb = get_supabase()
                sb.table("system_alerts").update({
                    "resolved": True,
                    "resolved_at": datetime.now(timezone.utc).isoformat(),
                }).eq("type", "billing_payment_issue").eq("resolved", False).execute()
            except Exception:
                pass
            return True

        error = resp.json().get("error", {})
        logger.critical(
            "[BROADCAST] Pre-flight Meta check failed code=%s: %s",
            error.get("code"), error.get("message"),
        )
        # Token expired/invalid — fire alert so admin notices
        if error.get("code") in (190, 102):
            try:
                from app.alerts.service import create_system_alert
                create_system_alert(
                    "token_expired",
                    f"Token Meta expirado — canal {channel.get('name')}",
                    error.get("message", "Token inválido"),
                    severity="critical",
                    metadata={"channel_id": channel.get("id")},
                )
            except Exception:
                pass
        return False

    except Exception as exc:
        logger.warning("[BROADCAST] Pre-flight: falha ao contactar Meta (prosseguindo): %s", exc)
        return True  # network error — proceed optimistically

def _lead_first_name(lead: dict) -> str:
    """Primeiro nome real do lead, ou "você" se for handle/username/vazio.

    Evita "Falo com Brunor_barista neste número?" — handle vira "Falo com você...".
    """
    from app.leads.service import sanitize_display_name
    clean = sanitize_display_name(lead.get("name"))
    return clean.split()[0] if clean else "você"


def _lead_full_name(lead: dict) -> str:
    from app.leads.service import sanitize_display_name
    return sanitize_display_name(lead.get("name")) or "você"


# Dynamic variable tokens that get resolved from the lead record at send time.
_LEAD_FIELD_TOKENS = {
    # New tokens (used by smart broadcast modal)
    "{{primeiro_nome}}": _lead_first_name,
    "{{nome_completo}}": _lead_full_name,
    "{{telefone}}":      lambda lead: lead.get("phone") or "",
    "{{empresa}}":       lambda lead: lead.get("company") or lead.get("nome_fantasia") or "",
    # Legacy tokens kept for backward compatibility
    "{{first_name}}":    _lead_first_name,
    "{{lead_name}}":     _lead_full_name,
    "{{phone}}":         lambda lead: lead.get("phone") or "",
}


def _resolve_value(value: str, lead: dict) -> str:
    for token, resolver in _LEAD_FIELD_TOKENS.items():
        if value == token:
            return resolver(lead)
    return value


def _apply_variables(text: str, template_variables: dict, lead: dict) -> str:
    params_type = template_variables.get("__params_type__", "named")
    body_vars = {
        k: v for k, v in template_variables.items()
        if not str(k).startswith("__") and k != "components"
    }
    if params_type == "positional":
        ordered = sorted(
            body_vars.items(),
            key=lambda x: int(str(x[0]).lstrip("0") or "0") if str(x[0]).isdigit() else 999,
        )
        for i, (_, v) in enumerate(ordered, start=1):
            text = text.replace(f"{{{{{i}}}}}", _resolve_value(str(v), lead))
    else:
        for k, v in body_vars.items():
            text = text.replace(f"{{{{{k}}}}}", _resolve_value(str(v), lead))
    return text


async def _render_template_body(template_name: str, template_variables: dict, lead: dict, channel: dict | None = None) -> str:
    """Render template BODY text. Tries local DB first, falls back to Meta API and auto-syncs."""
    # 1. Try local message_templates table
    try:
        sb = get_supabase()
        result = sb.table("message_templates").select("components").eq("name", template_name).limit(1).execute()
        if result.data:
            components = result.data[0].get("components", [])
            body = next((c for c in components if c.get("type") == "BODY"), None)
            if body:
                return _apply_variables(body.get("text", ""), template_variables, lead)
    except Exception as e:
        logger.warning(f"[BROADCAST] Local template lookup failed for {template_name}: {e}")

    # 2. Fallback: fetch from Meta API and auto-sync into local DB
    if channel:
        try:
            config = channel.get("provider_config", {})
            waba_id = config.get("waba_id") or os.environ.get("META_WABA_ID", "")
            access_token = config.get("access_token") or os.environ.get("META_ACCESS_TOKEN", "")
            if waba_id and access_token:
                async with httpx.AsyncClient(timeout=10.0) as client:
                    resp = await client.get(
                        f"https://graph.facebook.com/v21.0/{waba_id}/message_templates",
                        params={"name": template_name},
                        headers={"Authorization": f"Bearer {access_token}"},
                    )
                    data = resp.json().get("data", [])
                    if data:
                        components = data[0].get("components", [])
                        body = next((c for c in components if c.get("type") == "BODY"), None)
                        if body:
                            rendered = _apply_variables(body.get("text", ""), template_variables, lead)
                            try:
                                sb = get_supabase()
                                sb.table("message_templates").insert({
                                    "channel_id": channel["id"],
                                    "name": template_name,
                                    "language": data[0].get("language", "pt_BR"),
                                    "requested_category": data[0].get("category", "UTILITY"),
                                    "category": data[0].get("category", "UTILITY"),
                                    "components": components,
                                    "meta_template_id": data[0].get("id"),
                                    "status": "approved",
                                }).execute()
                                logger.info(f"[BROADCAST] Auto-synced template {template_name} to local DB")
                            except Exception as sync_err:
                                logger.warning(f"[BROADCAST] Auto-sync failed for {template_name}: {sync_err}")
                            return rendered
        except Exception as e:
            logger.warning(f"[BROADCAST] Meta API template lookup failed for {template_name}: {e}")

    return f"[Template: {template_name}]"


# ── Payload custom por botão (fluxo de botões) ───────────────────────────────
# Até 09/09/2026 este repo NUNCA enviou `sub_type` (grep por sub_type em backend/app
# devolvia zero). Sem payload custom, o webhook do quick reply devolve o PRÓPRIO
# RÓTULO como `button.payload`, e o casamento do clique vira comparação de string —
# frágil a acento, a rótulo editado e a dois templates com o mesmo texto.
# A Meta deixa definir o payload em TEMPO DE ENVIO, um componente por botão,
# endereçado por `index` (0-based, na ordem aprovada do template).
_PAYLOAD_SEP = "|"


def montar_payload_botao(botao_id: str, trilha: str, toque: int) -> str:
    """Payload custom de um botão: `<flow>|<botao_id>|<trilha>|t<toque>`.

    Carrega o que o clique sozinho não conta: a VERSÃO do fluxo (um estado gravado
    por outra versão é devolvido ao humano, ver engine._estado_valido), a TRILHA (o
    mesmo id `repor` chega rotulado "Preciso repor" na trilha B e "Retomar o pedido"
    na A) e o TOQUE (D0 vs. o lembrete D+4, que é um template de nome diferente por
    causa do dedup de 14 dias).
    """
    return _PAYLOAD_SEP.join((flows.FLOW_ID, botao_id, trilha, f"t{toque}"))


def _build_button_flow_components(
    trilha: str, toque: int, indices: tuple[int, ...] | None = None,
) -> list[dict]:
    """Um componente de payload por botão da trilha, na ORDEM dos rótulos aprovados.

    `index` vai como STRING porque é a forma dos exemplos da própria Meta; o campo é
    posicional e um deslocamento aqui trocaria o efeito de dois botões entre si —
    "Parar mensagens" respondendo como "Preciso repor" seria o pior desfecho possível.

    `indices` é a posição REAL de cada botão no array BUTTONS do template aprovado
    (preflight.indices_quick_reply). Até 09/09/2026 o índice era a posição no array
    `flows.BOTOES_POR_TRILHA` — igual só enquanto o template tem exclusivamente
    QUICK_REPLY. Com um botão URL/PHONE no meio (a Meta permite), os rótulos ainda
    casam a trilha mas as posições andam, e o payload de `optout` vai parar no botão
    "Ainda tenho estoque". Sem `indices` (chamada legada/teste unitário) mantém a
    numeração sequencial, que é o caso correto do template só-QUICK_REPLY.
    """
    botoes = flows.BOTOES_POR_TRILHA[trilha]
    posicoes = tuple(indices) if indices is not None else tuple(range(len(botoes)))
    if len(posicoes) != len(botoes):
        # zip() truncaria em silêncio e o disparo sairia com payload em parte dos
        # botões — pior que nenhum. O resolvedor já barra isso; aqui é o cinto.
        logger.warning(
            "[BUTTON FLOW] %d índice(s) para %d botão(ões) da trilha '%s' — payload NÃO emitido",
            len(posicoes), len(botoes), trilha,
        )
        return []
    return [
        {
            "type": "button",
            "sub_type": "quick_reply",
            "index": str(posicao),
            "parameters": [
                {"type": "payload", "payload": montar_payload_botao(botao.id, trilha, toque)},
            ],
        }
        for posicao, botao in zip(posicoes, botoes)
    ]


def _build_template_components(
    template_variables: dict,
    lead: dict,
    *,
    button_flow_trilha: str | None = None,
    button_flow_toque: int = 1,
    button_flow_indices: tuple[int, ...] | None = None,
) -> list | None:
    """Build Meta template components from stored variable mappings.

    Supports:
    - Named params: {param_name: token_or_text, ...}
    - Positional params: {"1": token, "2": token, ...} with __params_type__="positional"
    - Media headers: __header_type__ = IMAGE|VIDEO|DOCUMENT, __header_url__ = url
    - Fluxo de botões: `button_flow_trilha` preenchida ⇒ um componente de payload
      custom por botão (só para broadcasts de perfil kind='button_flow');
      `button_flow_indices` carrega a posição real de cada botão no template aprovado.
    Reserved keys starting with __ control behaviour and are excluded from body params.
    Old broadcasts without __params_type__ default to named (backward compat).
    """
    template_variables = template_variables or {}
    if not template_variables and not button_flow_trilha:
        return None

    params_type = template_variables.get("__params_type__", "named")
    header_type = template_variables.get("__header_type__")
    header_url = template_variables.get("__header_url__")

    # Exclude reserved keys and legacy "components" key from body variables
    body_vars = {
        k: v for k, v in template_variables.items()
        if not str(k).startswith("__") and k != "components"
    }

    components: list = []

    # Header component — media types only (TEXT header has no parameters)
    if header_type in ("IMAGE", "VIDEO", "DOCUMENT") and header_url:
        media_key = header_type.lower()
        components.append({
            "type": "header",
            "parameters": [{"type": media_key, media_key: {"link": header_url}}],
        })

    # Body component
    if params_type == "positional":
        # Sort by numeric key (1, 2, 3…); non-numeric keys sort last
        ordered = sorted(
            body_vars.items(),
            key=lambda x: int(str(x[0]).lstrip("0") or "0") if str(x[0]).isdigit() else 999,
        )
        parameters = [
            {"type": "text", "text": _resolve_value(str(v), lead)}
            for _, v in ordered
        ]
    else:
        # Named params (default — also handles legacy broadcasts)
        parameters = [
            {
                "type": "text",
                "parameter_name": k,
                "text": _resolve_value(str(v), lead),
            }
            for k, v in body_vars.items()
        ]

    if parameters:
        components.append({"type": "body", "parameters": parameters})

    # Payload custom só para o fluxo de botões. Nos demais disparos o componente não
    # é emitido — e o casamento por rótulo normalizado do motor segue valendo, que é
    # o que mantém vivos os templates já disparados (nenhum deles tem payload).
    if button_flow_trilha in flows.BOTOES_POR_TRILHA:
        components.extend(_build_button_flow_components(
            button_flow_trilha, button_flow_toque, button_flow_indices,
        ))

    return components if components else None


def _build_conv_updates(broadcast: dict) -> dict:
    """Builds conversation-level updates for a broadcast dispatch.

    Only status and agent_profile_id — ai_enabled lives on the lead now.
    """
    conv_updates: dict = {"status": "template_sent"}
    if broadcast.get("agent_profile_id"):
        conv_updates["agent_profile_id"] = broadcast["agent_profile_id"]
    return conv_updates


def _pipeline_name_to_segment(pipeline_name: str | None) -> str | None:
    """Mapeia o nome do pipeline-alvo do broadcast → segmento outbound da Valéria.

    Reusa o padrão de substring de _resolve_lp_pipeline. Casa nomes como
    'Valeria - Atacado', 'João - Private Label', 'Arthur - Exportação'. Pipelines sem
    segmento claro (ex.: 'Importação Leads Frios', 'Recuperação') → None.
    """
    n = (pipeline_name or "").lower()
    if "atacado" in n:
        return "atacado"
    if "private label" in n or "marca propria" in n or "marca própria" in n:
        return "private_label"
    if "exporta" in n:           # exportação / exportacao
        return "exportacao"
    if "consumo" in n:
        return "consumo"
    return None


def _build_lead_updates(
    broadcast: dict,
    channel: dict | None,
    lead: dict,
    campaign_segment: str | None = None,
) -> dict:
    """Monta o update do lead no disparo: ai_enabled (+ human_control) e, quando a campanha
    tem segmento-alvo, persiste metadata.campaign_segment (mergeando o metadata existente).

    O segmento é gravado mesmo em canal humano — serve de inteligência futura para a Valéria
    quando/se a IA reassumir. Sem segmento, NÃO toca o metadata (evita sobrescrever).
    """
    ai_enabled = _broadcast_ai_enabled(broadcast, channel=channel)
    updates: dict = {"ai_enabled": ai_enabled}
    if ai_enabled:
        updates["human_control"] = False
    if campaign_segment:
        meta = dict(lead.get("metadata") or {})
        meta["campaign_segment"] = campaign_segment
        updates["metadata"] = meta
    return updates


def _broadcast_ai_enabled(broadcast: dict, channel: dict | None = None) -> bool:
    """Returns the ai_enabled value to set on the lead for this broadcast.

    Invariant: human channel → always False; ai channel with agent → True.
    """
    if channel and channel.get("mode", "ai") == "human":
        return False
    return bool(broadcast.get("agent_profile_id"))


def _blacklist_guardrail(lead: dict) -> str | None:
    """CAMADA 2 — guardrail rígido no momento do envio.

    Re-checa a blacklist FRESCA (opt-out / pipeline Blacklist) no milissegundo antes do
    disparo, pegando o lead que deu opt-out ENTRE a criação da campanha e o envio (a Camada 1
    filtra na criação, mas a janela pode ser de horas). Retorna o motivo do skip (string) se o
    lead estiver na blacklist; None se está liberado. Delegação pura a is_lead_blacklisted —
    unit-testável sem rodar o loop de envio.
    """
    if is_lead_blacklisted(lead.get("id")):
        return "blacklist: opt-out ou pipeline Blacklist"
    return None


def _parse_ts(value: str) -> datetime:
    """Timestamp do Supabase → datetime aware (sufixo `Z` ou `+00:00`)."""
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def reconcile_broadcast_replies() -> None:
    """Catch-up job: fills first_replied_at for leads that replied but webhook failed.

    Scans broadcast_leads sent in the last 48h (minus the last 2min to avoid
    racing with the webhook). Limit 200 leads per tick.

    As respostas são buscadas em LOTE (uma query de `messages` por chunk de
    lead_ids) e o corte por janela individual (sent_at → sent_at+48h) é feito
    em Python. O padrão anterior — 1 query por lead pendente, a cada tick —
    era o maior consumidor isolado de Egress do banco (5,8M chamadas/trimestre
    no pg_stat_statements de produção).
    """
    sb = get_supabase()
    now = datetime.now(timezone.utc)
    window_start = (now - timedelta(hours=48)).isoformat()
    window_end = (now - timedelta(minutes=2)).isoformat()

    pending = (
        sb.table("broadcast_leads")
        .select("id, lead_id, sent_at")
        .in_("status", ["sent", "delivered"])
        .is_("first_replied_at", "null")
        .gte("sent_at", window_start)
        .lte("sent_at", window_end)
        .limit(200)
        .execute()
    )
    if not pending.data:
        return

    # Piso/teto globais do lote: menor sent_at e maior sent_at+48h entre os
    # pendentes. O refinamento por lead acontece em Python, abaixo.
    sent_dts = {bl["id"]: _parse_ts(bl["sent_at"]) for bl in pending.data}
    batch_floor = min(sent_dts.values()).isoformat()
    batch_ceil = (max(sent_dts.values()) + timedelta(hours=48)).isoformat()

    # Mensagens de user desses leads, ordenadas asc — a PRIMEIRA resposta na
    # janela é o valor gravado. Lidas em páginas (`paginar`), com `id` de
    # desempate: um pedido só era cortado em 1.000 linhas pelo PostgREST e, num
    # lote de leads que conversam muito, a resposta de quem respondeu por último
    # não voltava (S14, 07/12/2026).
    lead_ids = sorted({bl["lead_id"] for bl in pending.data})
    replies_by_lead: dict[str, list[str]] = {}
    for i in range(0, len(lead_ids), _RECONCILE_ID_CHUNK):
        chunk = lead_ids[i : i + _RECONCILE_ID_CHUNK]
        try:
            rows = paginar(
                lambda: sb.table("messages")
                .select("lead_id, created_at")
                .in_("lead_id", chunk)
                .eq("role", "user")
                .gt("created_at", batch_floor)
                .lte("created_at", batch_ceil)
                .order("created_at")
                .order("id")
            )
        except Exception as e:
            logger.warning("[BROADCAST] reconcile: falha no lote de replies: %s", e)
            continue
        for row in rows:
            replies_by_lead.setdefault(row["lead_id"], []).append(row["created_at"])

    reconciled = 0
    for bl in pending.data:
        try:
            sent_at_dt = sent_dts[bl["id"]]
            reply_window_end = sent_at_dt + timedelta(hours=48)
            for created_at in replies_by_lead.get(bl["lead_id"], []):
                created_dt = _parse_ts(created_at)
                if sent_at_dt < created_dt <= reply_window_end:
                    sb.table("broadcast_leads").update({
                        "first_replied_at": created_at,
                    }).eq("id", bl["id"]).execute()
                    reconciled += 1
                    break
        except Exception as e:
            logger.warning("[BROADCAST] reconcile error for bl=%s: %s", bl.get("id"), e)

    if reconciled:
        logger.info(
            "[BROADCAST] reconcile_broadcast_replies: %d leads atualizados",
            reconciled,
        )


def reconcile_delivery_timeouts() -> None:
    """Varre mensagens presas em "accepted" (aceitas pela Meta, sem callback de entrega).

    A Meta responde ao send com HTTP 200 + wamid e message_status="accepted" — só um
    aviso de que a mensagem entrou na fila. A confirmação de entrega vem depois, num
    webhook de status que promove delivery_status accepted→sent→delivered→read (ou
    failed). Quando esse webhook NUNCA chega — porque o phone_number_id não tem a
    assinatura de status ativa (canal "silencioso") — a mensagem ficaria eternamente
    como "accepted", mascarando uma não-entrega como se fosse sucesso.

    Esta rotina fecha o limbo: mensagens em "accepted" há mais de
    DELIVERY_CONFIRMATION_TIMEOUT_MINUTES (e dentro da janela de lookback) são marcadas
    como "undelivered" (entrega não confirmada). Se um mesmo canal acumula várias, um
    alerta de canal silencioso é criado (dedup 1/h) para a gestão religar o webhook.

    Não toca broadcast_leads nem os contadores do broadcast: o estado de fila
    (sent/delivered/failed) e a idempotência de reenvio continuam intactos. A verdade
    visível ao operador vive em messages.delivery_status + no alerta.
    """
    sb = get_supabase()
    now = datetime.now(timezone.utc)
    timeout_ceil = (now - timedelta(minutes=DELIVERY_CONFIRMATION_TIMEOUT_MINUTES)).isoformat()
    window_floor = (now - timedelta(hours=_DELIVERY_LIMBO_LOOKBACK_HOURS)).isoformat()

    try:
        stuck = (
            sb.table("messages")
            .select("id, wamid, conversation_id, created_at")
            .eq("delivery_status", "accepted")
            .filter("wamid", "not.is", "null")
            .gte("created_at", window_floor)
            .lt("created_at", timeout_ceil)
            .limit(_DELIVERY_LIMBO_LIMIT)
            .execute()
            .data
            or []
        )
    except Exception as e:
        logger.warning("[DELIVERY] reconcile_delivery_timeouts: falha ao buscar limbo: %s", e)
        return

    if not stuck:
        return

    msg_ids = [m["id"] for m in stuck]
    try:
        sb.table("messages").update({"delivery_status": "undelivered"}).in_("id", msg_ids).execute()
    except Exception as e:
        logger.warning("[DELIVERY] reconcile_delivery_timeouts: falha ao marcar undelivered: %s", e)
        return

    logger.warning(
        "[DELIVERY] %d mensagem(ns) sem confirmação de entrega após %dmin → undelivered",
        len(msg_ids), DELIVERY_CONFIRMATION_TIMEOUT_MINUTES,
    )

    # Atribui cada mensagem ao seu canal (via conversation) para detectar canal silencioso.
    conv_ids = sorted({m["conversation_id"] for m in stuck if m.get("conversation_id")})
    if not conv_ids:
        return
    channel_by_conv: dict[str, str] = {}
    for i in range(0, len(conv_ids), _RECONCILE_ID_CHUNK):
        chunk = conv_ids[i : i + _RECONCILE_ID_CHUNK]
        try:
            rows = (
                sb.table("conversations")
                .select("id, channel_id")
                .in_("id", chunk)
                .execute()
                .data
                or []
            )
        except Exception as e:
            logger.warning("[DELIVERY] reconcile: falha ao mapear conversa→canal: %s", e)
            continue
        for r in rows:
            if r.get("channel_id"):
                channel_by_conv[r["id"]] = r["channel_id"]

    per_channel: dict[str, int] = {}
    for m in stuck:
        ch = channel_by_conv.get(m.get("conversation_id"))
        if ch:
            per_channel[ch] = per_channel.get(ch, 0) + 1

    for channel_id, count in per_channel.items():
        if count >= _SILENT_CHANNEL_ALERT_THRESHOLD:
            _alert_silent_channel(sb, channel_id, count)


def _alert_silent_channel(sb, channel_id: str, count: int) -> None:
    """Cria alerta de canal silencioso (webhook de status ausente). Dedup: 1/h por canal."""
    try:
        cutoff = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
        existing = (
            sb.table("system_alerts")
            .select("id")
            .eq("type", "channel_delivery_silent")
            .eq("resolved", False)
            .gte("created_at", cutoff)
            .contains("metadata", {"channel_id": channel_id})
            .limit(1)
            .execute()
        )
        if existing.data:
            return
    except Exception as e:
        logger.warning("[DELIVERY] falha ao checar alerta de canal silencioso: %s", e)

    channel_name = channel_id
    try:
        ch = get_channel_by_id(channel_id)
        if ch:
            channel_name = ch.get("name") or channel_id
    except Exception:
        pass

    try:
        from app.alerts.service import create_system_alert
        create_system_alert(
            "channel_delivery_silent",
            f"Canal sem confirmação de entrega — {channel_name}",
            (
                f"{count} mensagem(ns) enviadas pelo canal '{channel_name}' foram aceitas pela "
                f"Meta mas nunca receberam webhook de status (entrega não confirmada). "
                f"Provável assinatura de webhook de status inativa para este phone_number_id. "
                f"Rode backend/scripts/resubscribe_webhook_phone.py e verifique o override de "
                f"webhook no Meta App Dashboard."
            ),
            severity="critical",
            metadata={"channel_id": channel_id, "stuck_count": count},
        )
        logger.critical("[DELIVERY][SILENT] Canal %s silencioso — %d mensagens não confirmadas", channel_name, count)
    except Exception as e:
        logger.warning("[DELIVERY] falha ao criar alerta de canal silencioso: %s", e)


def _toggle_br_ninth_digit(number: str | None) -> str | None:
    """Alterna a presença do 9º dígito de um móvel BR em E.164 (sem '+').

    13 díg. com 9  → remove o 9 (12 díg.);  12 díg. sem 9 → injeta o 9 (13 díg.).
    Retorna None se não for um móvel BR reconhecível (não há forma alternativa a tentar).
    """
    if not number:
        return None
    d = re.sub(r"\D", "", number)
    if len(d) == 13 and d.startswith("55") and d[4] == "9":
        return d[:4] + d[5:]
    if len(d) == 12 and d.startswith("55"):
        return d[:4] + "9" + d[4:]
    return None


_BL_RETRY_SELECT = (
    "id, broadcast_id, lead_id, wamid, "
    "leads!inner(id, phone, wa_id), "
    "broadcasts!inner(channel_id, template_name, template_language_code, template_variables, "
    "agent_profile_id)"
)

# Título que a Meta envia no webhook de status para o erro 131026 (registration do
# destino difere do formato enviado) — o único tipo de falha explícita retentável.
_META_UNDELIVERABLE_TITLE = "Message undeliverable"


async def retry_undelivered_cold_sends() -> None:
    """Dupla tentativa ESTRUTURADA: uma única retentativa alternando o 9º dígito.

    Quando reconcile_delivery_timeouts vira uma mensagem de disparo de 'accepted' para
    'undelivered' (a Meta aceitou mas nunca confirmou entrega), este job reenvia UMA vez
    para a forma alternada do número — cobrindo o caso em que a registration real do
    destino difere do formato que tentamos. O mesmo vale quando a Meta reporta a falha
    EXPLICITAMENTE pelo webhook de status (131026 "Message undeliverable") — é o mesmo
    cenário de registration, só que confessado em vez de silencioso. Trava dupla contra
    duplicação: só age quando `delivered_at IS NULL` e claima atomicamente
    `delivery_retried` (false→true), de modo que jamais há mais de uma retentativa nem
    reenvio a quem já recebeu.
    """
    sb = get_supabase()
    floor = (datetime.now(timezone.utc) - timedelta(hours=_DELIVERY_LIMBO_LOOKBACK_HOURS)).isoformat()

    try:
        undelivered = (
            sb.table("messages")
            .select("wamid")
            .eq("delivery_status", "undelivered")
            .filter("wamid", "not.is", "null")
            .gte("created_at", floor)
            .limit(100)
            .execute()
            .data
            or []
        )
    except Exception as e:
        logger.warning("[DELIVERY][RETRY] falha ao buscar undelivered: %s", e)
        undelivered = []
    wamids = sorted({m["wamid"] for m in undelivered if m.get("wamid")})

    for i in range(0, len(wamids), _RECONCILE_ID_CHUNK):
        chunk = wamids[i : i + _RECONCILE_ID_CHUNK]
        try:
            bls = (
                sb.table("broadcast_leads")
                .select(_BL_RETRY_SELECT)
                .in_("wamid", chunk)
                .eq("delivery_retried", False)
                .is_("delivered_at", "null")
                .execute()
                .data
                or []
            )
        except Exception as e:
            logger.warning("[DELIVERY][RETRY] falha ao buscar broadcast_leads: %s", e)
            continue

        for bl in bls:
            await _retry_single_undelivered(sb, bl)

    # Falha explícita 131026: o webhook de status grava messages.delivery_status='failed'
    # (nunca 'undelivered'), então esses leads não aparecem na varredura acima. O claim
    # atômico em _retry_single_undelivered mantém a garantia de retentativa única mesmo
    # se um wamid cruzar os dois caminhos.
    try:
        failed_bls = (
            sb.table("broadcast_leads")
            .select(_BL_RETRY_SELECT)
            .eq("status", "failed")
            .eq("error_message", _META_UNDELIVERABLE_TITLE)
            .eq("delivery_retried", False)
            .is_("delivered_at", "null")
            .gte("sent_at", floor)
            .limit(100)
            .execute()
            .data
            or []
        )
    except Exception as e:
        logger.warning("[DELIVERY][RETRY] falha ao buscar failed-undeliverable (131026): %s", e)
        failed_bls = []

    for bl in failed_bls:
        await _retry_single_undelivered(sb, bl)


async def _retry_single_undelivered(sb, bl: dict) -> None:
    lead = bl.get("leads") or {}
    broadcast = bl.get("broadcasts") or {}

    alt_target = _toggle_br_ninth_digit(lead.get("phone"))
    if not alt_target:
        return

    # Claim atômico: false→true guardado por delivered_at IS NULL. Se não afetar linha,
    # outro tick já retentou ou a entrega foi confirmada nesse meio-tempo — aborta.
    claim = (
        sb.table("broadcast_leads")
        .update({"delivery_retried": True})
        .eq("id", bl["id"])
        .eq("delivery_retried", False)
        .is_("delivered_at", "null")
        .execute()
    )
    if not claim.data:
        return

    # BLOQUEIO — o mesmo guardrail da Camada 2 (`_blacklist_guardrail`, 400 linhas acima),
    # que este caminho não tinha. A retentativa do 9º dígito reenvia o template HORAS ou
    # DIAS depois do disparo original — exatamente a janela em que o opt-out acontece — e
    # sem esta checagem o template voltava para quem já tinha pedido para sair.
    # Posição deliberada: DEPOIS do claim atômico (delivery_retried já virou true), então
    # marcar e sair aqui encerra a retentativa de vez; nenhum tick futuro a ressuscita.
    block_reason = _blacklist_guardrail(lead)
    if block_reason:
        logger.warning(
            "[DELIVERY][RETRY][BLACKLIST] lead %s (%s) na blacklist — retentativa ABORTADA (%s)",
            lead.get("id"), lead.get("phone"), block_reason,
        )
        mark_broadcast_lead_failed(bl["id"], block_reason)
        return

    channel_id = broadcast.get("channel_id")
    channel = get_channel_by_id(channel_id) if channel_id else None
    if not channel:
        logger.warning("[DELIVERY][RETRY] canal %s ausente — retry abortado p/ bl %s", channel_id, bl["id"])
        return

    try:
        provider = get_provider(channel)
        # A retentativa do 9º dígito é o MESMO disparo em outro endereço: sem o payload
        # custom aqui, um lead alcançado só na segunda forma do número voltaria a casar
        # por rótulo, e o clique dele valeria menos que o dos demais.
        plano_retry = None
        if _broadcast_agent_kind(sb, broadcast.get("agent_profile_id")) == _KIND_BUTTON_FLOW:
            plano_retry = _resolve_plano_de_botoes(sb, broadcast)
        components = _build_template_components(
            broadcast.get("template_variables") or {}, lead,
            button_flow_trilha=plano_retry.trilha if plano_retry else None,
            button_flow_toque=_toque_do_disparo(broadcast),
            button_flow_indices=plano_retry.indices if plano_retry else None,
        )
        logger.warning(
            "[DELIVERY][RETRY] reenviando '%s' p/ forma alternada %s (bl=%s, lead=%s)",
            broadcast.get("template_name"), alt_target, bl["id"], lead.get("id"),
        )
        send_response = await provider.send_template(
            to=alt_target,
            template_name=broadcast["template_name"],
            components=components,
            language_code=broadcast.get("template_language_code", "pt_BR"),
        )
        new_wamid = (send_response.get("messages") or [{}])[0].get("id")
        if new_wamid:
            # Reaponta o broadcast_lead para o novo wamid: o callback de entrega desta
            # tentativa passa a mapear aqui (delivered_at ainda NULL → contável).
            sb.table("broadcast_leads").update({"wamid": new_wamid}).eq("id", bl["id"]).execute()
        # Registra a retentativa na conversa (fail-soft) para visibilidade no CRM.
        try:
            conversation = get_or_create_conversation(lead["id"], channel_id)
            if conversation:
                rendered = await _render_template_body(
                    broadcast["template_name"], broadcast.get("template_variables") or {}, lead, channel
                )
                save_message(
                    conversation["id"], lead["id"], "assistant", rendered,
                    sent_by="broadcast", wamid=new_wamid,
                    metadata=dispatch_metadata(broadcast["template_name"], None),
                )
        except Exception as msg_err:
            logger.warning("[DELIVERY][RETRY] falha ao registrar msg da retentativa (bl %s): %s", bl["id"], msg_err)
    except Exception as e:
        logger.warning("[DELIVERY][RETRY] reenvio falhou p/ bl %s (%s): %s", bl["id"], alt_target, e)


_WRONG_NUMBER_DEADLINE_HOURS = 72
_WRONG_NUMBER_SCAN_LIMIT = 200


def _parse_iso_ts(value) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except Exception:
        return None


def process_wrong_number_deadends(now: datetime | None = None) -> int:
    """Higiene da ponta morta de número errado (Onda 2, caso Magda 08/07).

    A tool `registrar_numero_errado` marca `metadata.wrong_number_at` quando quem
    responde nega ser a pessoa do cadastro sem se identificar. Este job varre os
    marcados: quem mandou mensagem DEPOIS do marcador volta ao fluxo (marcador
    limpo — a conversa seguiu); quem ficou 72h mudo vira opt-out com nota analítica
    (número de dono trocado/engano nunca mais recebe disparo). Fail-soft: retorna o
    nº de opt-outs aplicados; qualquer erro → 0 sem derrubar o tick.
    """
    now = now or datetime.now(timezone.utc)
    try:
        sb = get_supabase()
        res = (
            sb.table("leads")
            .select("id, phone, opt_out, metadata, last_customer_message_at")
            .filter("metadata->>wrong_number_at", "not.is", "null")
            .eq("opt_out", False)
            .limit(_WRONG_NUMBER_SCAN_LIMIT)
            .execute()
        )
        rows = res.data if isinstance(res.data, list) else []
    except Exception as exc:
        logger.warning("[WRONG NUMBER] varredura falhou: %s", exc)
        return 0

    cleaned = 0
    opted_out = 0
    for row in rows:
        lead_id = row.get("id")
        meta = dict(row.get("metadata") or {})
        marked_at = _parse_iso_ts(meta.get("wrong_number_at"))
        if not lead_id or marked_at is None:
            continue
        last_reply = _parse_iso_ts(row.get("last_customer_message_at"))
        try:
            if last_reply and last_reply > marked_at:
                # Alguém respondeu depois do marcador — a conversa seguiu (pode ser o
                # novo dono do número engajando). Limpa o marcador e devolve ao fluxo.
                meta.pop("wrong_number_at", None)
                meta.pop("wrong_number_context", None)
                update_lead(lead_id, metadata=meta)
                cleaned += 1
                logger.info("[WRONG NUMBER] lead %s respondeu após o marcador — marcador limpo", lead_id)
                continue
            if now - marked_at < timedelta(hours=_WRONG_NUMBER_DEADLINE_HOURS):
                continue  # ainda dentro da janela de resposta
            # "Vira opt-out" é a MARCA, e ela vem primeiro — o mesmo par de
            # `campaigns/worker.py::_gravar_optout` e `registrar_optout`. Até 05/10/2026
            # esta linha não existia e a de baixo chamava o helper só com `lead_id`
            # (TypeError a cada tick desde 09/07): nenhum número errado virou opt-out.
            # E sem a marca o lead nunca sairia desta varredura (`.eq("opt_out", False)`),
            # ganhando uma observação nova por tick. Se a marca falhar, o `except` abaixo
            # pula os efeitos e a nota, e a próxima varredura tenta de novo.
            update_lead(lead_id, ai_enabled=False, opt_out=True)
            apply_optout_side_effects(lead_id, row.get("phone") or "", reason="numero_errado")
            _ctx = meta.get("wrong_number_context") or ""
            append_lead_observation(
                lead_id,
                f"📵 [NÚMERO ERRADO] ponta morta: marcado em {meta.get('wrong_number_at')} "
                f"({_ctx}) e {_WRONG_NUMBER_DEADLINE_HOURS}h sem resposta — opt-out automático de higiene",
            )
            opted_out += 1
            logger.info("[WRONG NUMBER] lead %s virou opt-out por ponta morta (72h mudo)", lead_id)
        except Exception as exc:
            logger.error("[WRONG NUMBER] falha ao processar lead %s: %s", lead_id, exc)
    return opted_out


async def process_broadcasts():
    """Find running broadcasts and send pending templates."""
    broadcasts = (await db_call(
        lambda: get_supabase().table("broadcasts")
        .select("*")
        .eq("status", "running")
        .eq("env_tag", _ENV_TAG)
        .execute(),
        label="broadcasts.scan",
    )).data

    logger.info(f"[DEBUG-BROADCAST] tick — env_tag={_ENV_TAG} running_broadcasts={len(broadcasts)}")
    for broadcast in broadcasts:
        logger.info(f"[DEBUG-BROADCAST] picked broadcast id={broadcast['id']} name={broadcast.get('name')} env_tag={broadcast.get('env_tag')}")
        await process_single_broadcast(broadcast)


async def process_scheduled_broadcasts():
    """Auto-inicia broadcasts cujo scheduled_at já passou."""
    now = datetime.now(timezone.utc).isoformat()
    broadcasts = (await db_call(
        lambda: get_supabase().table("broadcasts")
        .select("id, name")
        .eq("status", "scheduled")
        .eq("env_tag", _ENV_TAG)
        .lte("scheduled_at", now)
        .execute(),
        label="broadcasts.scheduled_scan",
    )).data
    for broadcast in broadcasts:
        broadcast_id = broadcast["id"]
        pending_count = (await db_call(
            lambda: get_supabase().table("broadcast_leads")
            .select("id", count="exact")
            .eq("broadcast_id", broadcast_id)
            .eq("status", "pending")
            .execute(),
            label="broadcasts.pending_count",
        )).count or 0
        if not pending_count:
            logger.error(
                f"[SCHEDULER] broadcast {broadcast_id} sem leads pendentes — marcando como failed"
            )
            await db_call(
                lambda: get_supabase().table("broadcasts")
                .update({"status": "failed"}).eq("id", broadcast_id).execute(),
                label="broadcasts.mark_failed",
            )
            continue
        await db_call(
            lambda: get_supabase().table("broadcasts")
            .update({"status": "running"}).eq("id", broadcast_id).execute(),
            label="broadcasts.autostart",
        )
        logger.info(
            f"[SCHEDULER] broadcast {broadcast_id} ({broadcast.get('name')}) "
            f"iniciado automaticamente — {pending_count} leads"
        )


def _resolve_broadcast_prompt_key(sb, agent_profile_id: str | None) -> str | None:
    """prompt_key (persona) do agent_profile escolhido no broadcast — resolvido 1x por batch.

    Propagado a dispatch_metadata: um disparo sob `valeria_outbound` marca o cold-open como
    cold_reactivation (a escolha do operador é autoridade sobre o nome genérico do template).
    Fail-open: qualquer erro → None (classificação cai no comportamento legado por nome).
    """
    if not agent_profile_id:
        return None
    try:
        res = (
            sb.table("agent_profiles")
            .select("prompt_key")
            .eq("id", agent_profile_id)
            .limit(1)
            .execute()
        )
        if res.data:
            return res.data[0].get("prompt_key")
    except Exception as exc:
        logger.warning(
            "[BROADCAST] Failed to resolve prompt_key for profile %s: %s", agent_profile_id, exc
        )
    return None


def _broadcast_agent_kind(sb, agent_profile_id: str | None) -> str | None:
    """`kind` do agent_profile do disparo — resolvido 1x por batch. None = não é fluxo.

    Fail-open: a coluna `kind` só existe depois da migration 20260820_button_flow_agent
    e um erro aqui não pode travar disparo nenhum — sem `kind`, o disparo é o de sempre
    (sem payload custom, sem flow_state), que é exatamente o comportamento de hoje.
    """
    if not agent_profile_id:
        return None
    try:
        res = (
            sb.table("agent_profiles")
            .select("kind")
            .eq("id", agent_profile_id)
            .limit(1)
            .execute()
        )
        if isinstance(res.data, list) and res.data:
            return res.data[0].get("kind")
    except Exception as exc:
        logger.warning(
            "[BUTTON FLOW] kind do agent_profile %s não resolvido: %s (fail-open)",
            agent_profile_id, exc,
        )
    return None


class PlanoDeBotoes(NamedTuple):
    """Trilha do disparo + a posição REAL de cada botão no template aprovado.

    Os dois andam juntos porque decidem a mesma coisa: qual payload vai em qual botão.
    Separá-los foi o que permitiu o desalinhamento de índice achado em 09/09/2026.
    """
    trilha: str
    indices: tuple[int, ...]


def _componentes_aprovados(sb, broadcast: dict) -> list | None:
    """`components` do template aprovado deste disparo. None = não deu para ler.

    None é ambíguo de propósito (banco fora OU template ausente do cadastro local):
    nos dois casos a resposta do chamador é a mesma — não dá para conferir a ordem
    dos botões, então não dá para emitir payload endereçado por índice.
    """
    template_name = broadcast.get("template_name")
    if not template_name:
        return None
    try:
        res = (
            sb.table("message_templates")
            .select("components")
            .eq("name", template_name)
            .eq("language", broadcast.get("template_language_code") or "pt_BR")
            .limit(1)
            .execute()
        )
        rows = res.data if isinstance(res.data, list) else []
    except Exception as exc:
        logger.warning(
            "[BUTTON FLOW] components de '%s' não lidos: %s (segue sem payload custom)",
            template_name, exc,
        )
        return None
    if not rows:
        logger.warning(
            "[BUTTON FLOW] template '%s' não está em message_templates — disparo sai "
            "SEM payload custom (casamento por rótulo)", template_name,
        )
        return None
    return rows[0].get("components") or []


def _resolve_plano_de_botoes(sb, broadcast: dict) -> PlanoDeBotoes | None:
    """Trilha + índices do disparo, lidos do template APROVADO. None = não emitir payload.

    A trilha decide QUAL payload vai em cada botão e o índice decide ONDE ele cai, então
    os dois são lidos de onde a ordem realmente está: o componente BUTTONS aprovado.
    Deduzir do NOME do template seria adivinhação — o lembrete D+4 tem nome próprio
    (obrigatório, por causa do dedup de 14 dias) e ainda assim usa os rótulos da trilha
    de estoque.

    Sem casar nenhuma trilha, devolve None e o disparo sai SEM payload custom: o motor
    continua casando pelo rótulo. Emitir payload com índice adivinhado seria pior que
    não emitir — trocaria o efeito de dois botões entre si.

    `__flow_trilha__` em template_variables força a trilha (escape hatch para um template
    aprovado fora do padrão de rótulos); é chave reservada `__`, logo já não vira param.
    Até 09/09/2026 a trilha forçada devolvia ANTES de consultar o banco, sem cruzar com
    os rótulos aprovados — contrariando esta docstring e, pior, deixando o índice sem
    conferência. Agora o banco é consultado sempre, e a trilha forçada:
      - vence quando os rótulos aprovados não casam com nenhuma trilha (o caso do
        escape hatch), desde que a CONTAGEM de quick replies bata;
      - é RECUSADA quando os rótulos casam com outra trilha (conflito = alguém se
        enganou; sem payload é seguro, com payload trocado não é);
      - vale sozinha, com índices sequenciais, só quando não deu para ler o template.
    """
    template_variables = broadcast.get("template_variables") or {}
    forcada = template_variables.get("__flow_trilha__")
    if forcada not in flows.BOTOES_POR_TRILHA:
        forcada = None

    components = _componentes_aprovados(sb, broadcast)
    if components is None:
        if forcada is None:
            return None
        logger.warning(
            "[BUTTON FLOW] trilha '%s' forçada por __flow_trilha__ SEM conferência dos "
            "rótulos aprovados (template '%s' ilegível) — índices sequenciais",
            forcada, broadcast.get("template_name"),
        )
        return PlanoDeBotoes(forcada, tuple(range(len(flows.BOTOES_POR_TRILHA[forcada]))))

    template_name = broadcast.get("template_name")
    indices = tuple(indices_quick_reply(components))
    trilha_aprovada = resolver_trilha_por_rotulos(rotulos_quick_reply(components))

    if forcada and trilha_aprovada and forcada != trilha_aprovada:
        logger.warning(
            "[BUTTON FLOW] __flow_trilha__='%s' conflita com os rótulos aprovados de "
            "'%s' (que são da trilha '%s') — disparo SEM payload custom",
            forcada, template_name, trilha_aprovada,
        )
        return None

    trilha = forcada or trilha_aprovada
    if trilha is None:
        logger.warning(
            "[BUTTON FLOW] rótulos do template '%s' não casam com nenhuma trilha — "
            "disparo SEM payload custom (o preflight deveria ter bloqueado)", template_name,
        )
        return None

    esperados = len(flows.BOTOES_POR_TRILHA[trilha])
    if len(indices) != esperados:
        logger.warning(
            "[BUTTON FLOW] template '%s' tem %d botão(ões) QUICK_REPLY e a trilha '%s' "
            "tem %d — disparo SEM payload custom", template_name, len(indices), trilha, esperados,
        )
        return None
    if indices != tuple(range(esperados)):
        # Acontece quando o template aprovado mistura um botão URL/PHONE com os quick
        # replies: os rótulos casam, mas as posições andam. Emitimos no índice REAL —
        # e o preflight (C16) reprova esse template no /start, quando ele roda.
        logger.warning(
            "[BUTTON FLOW] template '%s' tem botão não-QUICK_REPLY misturado; payloads "
            "endereçados nos índices reais %s", template_name, indices,
        )
    return PlanoDeBotoes(trilha, indices)


def _toque_do_disparo(broadcast: dict) -> int:
    """Nº do toque desta onda (1 = D0, 2 = lembrete D+4), gravado no payload e no estado."""
    bruto = (broadcast.get("template_variables") or {}).get("__flow_toque__", 1)
    try:
        return max(1, int(bruto))
    except (TypeError, ValueError):
        return 1


def _seed_flow_state(
    conversation_id: str, trilha: str | None, toque: int, template_name: str | None,
) -> None:
    """Semeia conversations.flow_state no ENVIO, não na resposta.

    Sem isso, o lead que responde em TEXTO (60% dos respondentes do broadcast mais
    limpo que temos: 36 digitaram, 24 clicaram) chegaria ao motor sem trilha, e o
    reoferecimento sairia com os rótulos da trilha padrão — "Preciso repor" para quem
    recebeu "Retomar o pedido". Quem clica traz a trilha no próprio clique.

    Sobrescreve estado anterior de propósito: um template novo reabre a pergunta (é o
    caso do lembrete D+4). Quem já deu opt-out nunca chega aqui — o _blacklist_guardrail
    aborta o envio antes.

    Fail-soft: a coluna só existe depois da migration 20260820.
    """
    estado = {
        "flow": flows.FLOW_ID,
        "node": flows.NO_INTERESSE,
        "nudged": False,
        "toque": toque,
        "template": template_name,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    if trilha:
        estado["trilha"] = trilha
    try:
        update_conversation(conversation_id, flow_state=estado)
    except Exception as exc:
        logger.warning(
            "[BUTTON FLOW] flow_state não semeado na conversa %s: %s "
            "(migration 20260820 aplicada?)", conversation_id, exc,
        )


def _has_open_billing_alert(sb) -> bool:
    """True se há um alerta de billing (131042) aberto — mesmo sinal do guard de /start."""
    try:
        res = (
            sb.table("system_alerts")
            .select("id")
            .eq("type", "billing_payment_issue")
            .eq("resolved", False)
            .limit(1)
            .execute()
        )
        # PostgREST sempre devolve lista; só um resultado não-vazio é alerta real.
        return isinstance(res.data, list) and len(res.data) > 0
    except Exception as exc:
        logger.warning("[BROADCAST] Falha ao checar alerta de billing: %s", exc)
        return False


# Janela (dias) do dedup lead+template: o MESMO template reenviado dentro dela é
# pulado (auditoria 08/07, caso Daniel: template idêntico em 04/07 e 08/07 → opt-out).
_TEMPLATE_DEDUP_DAYS = int(os.environ.get("BROADCAST_TEMPLATE_DEDUP_DAYS", "14"))


# Janela (horas) do sinal "contato humano recente" no disparo FRIO (diretriz 13/07).
# Separada da janela de 90 dias do descarte (leads.service._RECENT_ENGAGEMENT_DAYS) de
# propósito: aqui a pergunta é "o vendedor está conversando com ele AGORA?", não "esse
# lead já foi trabalhado alguma vez?". O lote de 13/07 mostrou o custo de fundir as duas
# perguntas — 47 de 49 leads retidos por um contato humano de 18 dias atrás, sem nenhuma
# negociação viva. Configurável via env para não exigir deploy em ajuste de política.
_HUMAN_CONTACT_WINDOW_HOURS = int(os.environ.get("BROADCAST_HUMAN_CONTACT_WINDOW_HOURS", "72"))


def _hot_lead_guardrail(lead: dict, broadcast_intent: str) -> str | None:
    """Camada 2 da higiene de lista fria — TRAVA DUPLA (diretriz 13/07).

    TRAVA A (absoluta): cliente consolidado (venda em `sales`, deal `fechado_ganho` ou
    closed-won) NUNCA recebe disparo frio, independente de quando falou com alguém.
    É a trava dos casos Nayara e Kadi Guth e ela não tem janela de tempo.

    TRAVA B (temporal): lead SEM venda cujo vendedor humano falou com ele nas últimas
    `_HUMAN_CONTACT_WINDOW_HOURS` — atropelar uma conversa viva queima o lead. Fora da
    janela, ele é reabordável pela Valéria.

    Só se aplica a broadcasts de intent COLD_REACTIVATION — campanhas de reativação
    de clientes (reativacao_*) miram leads quentes DE PROPÓSITO e passam direto.
    Fail-open: erro na checagem nunca bloqueia o envio.
    """
    if broadcast_intent != COLD_REACTIVATION:
        return None
    lead_id = lead.get("id")
    try:
        if lead_is_customer(lead_id):
            return "cliente consolidado (venda registrada/negócio ganho) — excluído do disparo frio"
        if lead_recently_engaged(lead_id, hours=_HUMAN_CONTACT_WINDOW_HOURS):
            return (
                f"conversa humana viva (contato do vendedor <{_HUMAN_CONTACT_WINDOW_HOURS}h) "
                "— excluído do disparo frio"
            )
    except Exception as exc:
        logger.warning(
            "[BROADCAST][HOT] checagem de relacionamento falhou p/ %s: %s (fail-open)",
            lead_id, exc,
        )
    return None


def _template_dedup_guardrail(
    lead_id: str | None, template_name: str | None, window_days: int | None = None,
) -> str | None:
    """Pula o envio se ESTE template já foi enviado a ESTE lead dentro da janela.

    Re-blast idêntico em poucos dias queima a lista (caso Daniel, 08/07). Janela
    configurável via BROADCAST_TEMPLATE_DEDUP_DAYS (default 14). Fail-open.

    O filtro cobre o ciclo de vida INTEIRO do envio bem-sucedido — o webhook de
    delivery-status promove broadcast_leads de 'sent' para 'delivered'/'read'
    (service._handle mark_broadcast_lead_delivered), então filtrar só 'sent'
    deixava justamente os leads ENTREGUES escaparem do dedup (go/no-go 11/07).
    """
    if not lead_id or not template_name:
        return None
    days = window_days or _TEMPLATE_DEDUP_DAYS
    try:
        sb = get_supabase()
        cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
        res = (
            sb.table("broadcast_leads")
            .select("id, broadcasts!inner(template_name)")
            .eq("lead_id", lead_id)
            .in_("status", ["sent", "delivered", "read"])
            .eq("broadcasts.template_name", template_name)
            .gte("sent_at", cutoff)
            .limit(1)
            .execute()
        )
        # lista não-vazia (PostgREST devolve list) — truthiness cru dispararia com mocks.
        if isinstance(res.data, list) and res.data:
            return f"dedup: template '{template_name}' já enviado a este lead há menos de {days}d"
    except Exception as exc:
        logger.warning(
            "[BROADCAST][DEDUP] checagem de template repetido falhou p/ %s: %s (fail-open)",
            lead_id, exc,
        )
    return None


def _defer_marketing_capped_lead(
    sb, bl_id: str, broadcast_id: str, error_msg: str, *, from_status: str,
    limpar_envio: bool = False,
) -> bool:
    """Tira o lead da fila por `_MARKETING_CAP_DEFER_HOURS` em vez de queimá-lo.

    Guardado por `status = from_status` (idempotente): nunca rouba um lead que outro
    tick já mandou, nem ressuscita um `sent`. Devolve False quando o UPDATE não pegou
    — inclusive se a coluna `retry_after` ainda não existir (migration
    20260909_broadcast_marketing_capped) — para o chamador cair no tratamento antigo
    em vez de deixar o lead preso em `processing`.

    `limpar_envio` apaga `sent_at`/`wamid` do lead adotado pelo caminho ASSÍNCRONO (a
    Meta aceitou o send, devolveu wamid, e só depois reteve a mensagem pelo webhook).
    Sem isso o lead ficaria com a marca de um envio que ninguém recebeu, e um webhook
    de status atrasado com o MESMO wamid reencontraria a linha adiada e a marcaria
    failed de novo — repetindo a contabilidade que este varredor acabou de desfazer.
    """
    retry_after = datetime.now(timezone.utc) + timedelta(hours=_MARKETING_CAP_DEFER_HOURS)
    payload: dict = {
        "status": MARKETING_CAPPED_STATUS,
        "claimed_at": None,
        "retry_after": retry_after.isoformat(),
        "error_message": (error_msg or "")[:500],
    }
    if limpar_envio:
        payload["sent_at"] = None
        payload["wamid"] = None
    try:
        res = (
            sb.table("broadcast_leads")
            .update(payload)
            .eq("id", bl_id)
            .eq("status", from_status)
            .execute()
        )
    except Exception as exc:
        logger.warning(
            "[BROADCAST][CAP] não foi possível adiar o lead %s do broadcast %s: %s "
            "(migration 20260909_broadcast_marketing_capped aplicada?)",
            bl_id, broadcast_id, exc,
        )
        return False
    if isinstance(res.data, list) and not res.data:
        return False
    logger.warning(
        "[BROADCAST][CAP] 131049 no lead %s (broadcast %s) — reagendado para %s "
        "(cap de marketing do usuário; retry antes de 24h pode render mais 24h de suspensão)",
        bl_id, broadcast_id, retry_after.isoformat(),
    )
    return True


def _desfazer_contador(sb, broadcast_id: str, rpc: str) -> None:
    """Chama um decrement_broadcast_* fail-soft (a RPC pode não estar aplicada ainda).

    Contador errado é ruído de painel; derrubar a varredura do cap prenderia leads.
    """
    try:
        sb.rpc(rpc, {"broadcast_id_param": broadcast_id}).execute()
    except Exception as exc:
        logger.warning(
            "[BROADCAST][CAP] %s não aplicado p/ %s: %s "
            "(migration 20260909_broadcast_marketing_capped aplicada?)",
            rpc, broadcast_id, exc,
        )


def _sweep_marketing_capped(sb, broadcast_id: str) -> None:
    """Adota as falhas 131049 do webhook e devolve à fila as que já cumpriram as 24h.

    Duas metades, porque o 131049 tem dois caminhos de chegada:
      1. ADOÇÃO — o caminho comum. A Meta aceita o send (HTTP 200 + wamid) e só reporta
         a retenção pelo webhook de status, que já marcou o lead `failed` com o title
         dela. Sem isto, "tente amanhã" viraria falha permanente e o dedup de 14 dias
         (_template_dedup_guardrail) ainda impediria a 2ª onda de alcançar esse lead.
         Nesse caminho o lead JÁ FOI CONTADO nos dois contadores — `sent` no envio e
         `failed` no webhook — então a adoção desfaz os dois (ver `contado_como_enviado`).
      2. MATURAÇÃO — devolve para `pending` quem já passou de `retry_after`.

    O filtro de adoção é deliberadamente estreito (title com "ecosystem" ou o código
    literal): ressuscitar um lead que falhou por OUTRO motivo significaria mandar a
    mesma mensagem duas vezes. Fail-soft ponta a ponta — este varredor nunca pode
    derrubar o lote.
    """
    try:
        res = (
            sb.table("broadcast_leads")
            # `sent_at`/`wamid` decidem QUAIS contadores desfazer: só o caminho
            # assíncrono (Meta aceitou o send) chegou a contar como enviado.
            .select("id, error_message, sent_at, wamid")
            .eq("broadcast_id", broadcast_id)
            .eq("status", "failed")
            .is_("delivered_at", "null")
            .or_(",".join(f"error_message.ilike.%{hint}%" for hint in _MARKETING_CAP_MESSAGE_HINTS))
            .limit(50)
            .execute()
        )
        candidatos = res.data if isinstance(res.data, list) else []
    except Exception as exc:
        logger.warning("[BROADCAST][CAP] varredura de falhas 131049 falhou (%s): %s", broadcast_id, exc)
        candidatos = []

    for row in candidatos:
        # Segunda peneira em Python: o ilike é do banco, a decisão é nossa.
        if not _looks_like_marketing_cap(row.get("error_message")):
            continue
        # No caminho ASSÍNCRONO — o provável — a Meta devolveu HTTP 200 + wamid e o
        # worker já contou `sent` ANTES de o webhook reportar a retenção. Reclassificar
        # como adiado tem que desfazer os DOIS contadores: desfazer só a falha (o que
        # este varredor fazia até 09/09/2026) deixa a pessoa contada como enviada hoje e
        # contada de novo quando o reenvio de amanhã der certo — os números do broadcast
        # param de fechar e o gate de entrega >=85% lê um denominador inflado.
        contado_como_enviado = bool(row.get("sent_at") or row.get("wamid"))
        if _defer_marketing_capped_lead(
            sb, row["id"], broadcast_id, row.get("error_message") or "", from_status="failed",
            limpar_envio=contado_como_enviado,
        ):
            # Desfaz o incremento que o webhook já fez: o lead não falhou, foi adiado.
            _desfazer_contador(sb, broadcast_id, "decrement_broadcast_failed")
            if contado_como_enviado:
                _desfazer_contador(sb, broadcast_id, "decrement_broadcast_sent")

    try:
        maturados = (
            sb.table("broadcast_leads")
            .update({"status": "pending", "claimed_at": None, "retry_after": None})
            .eq("broadcast_id", broadcast_id)
            .eq("status", MARKETING_CAPPED_STATUS)
            .lte("retry_after", datetime.now(timezone.utc).isoformat())
            .execute()
        )
        devolvidos = len(maturados.data) if isinstance(maturados.data, list) else 0
    except Exception as exc:
        logger.warning("[BROADCAST][CAP] requeue dos adiados falhou (%s): %s", broadcast_id, exc)
        devolvidos = 0
    if devolvidos:
        logger.warning(
            "[BROADCAST][CAP] %d lead(s) do broadcast %s cumpriram as %dh do cap de "
            "marketing e voltaram para a fila", devolvidos, broadcast_id, _MARKETING_CAP_DEFER_HOURS,
        )


async def process_single_broadcast(broadcast: dict):
    sb = get_supabase()
    broadcast_id = broadcast["id"]

    # Defense-in-depth: o 131042 chega assíncrono (webhook), então entre o 1º débito e o
    # webhook pausar o broadcast há uma janela onde o worker seguiria disparando. Aqui,
    # a cada lote, se já existe alerta de billing aberto, auto-aborta e pausa — fechando
    # essa janela sem depender de o webhook por-wamid ter chegado. Paridade com /start.
    if _has_open_billing_alert(sb):
        logger.critical(
            "[BROADCAST][BILLING] Alerta de billing aberto — pausando broadcast %s (lote não enviado)",
            broadcast_id,
        )
        sb.table("broadcasts").update({"status": "paused"}).eq("id", broadcast_id).execute()
        return

    # Pre-flight: live check on Meta API — auto-resolves stale billing alerts when channel is OK.
    # Billing issues not detectable via GET are caught in real-time during per-lead send (below).
    try:
        preflight_channel_id = broadcast.get("channel_id")
        if preflight_channel_id:
            preflight_channel = get_channel_by_id(preflight_channel_id)
            if preflight_channel and preflight_channel.get("provider") == "meta_cloud":
                if not await _preflight_channel_check(preflight_channel):
                    logger.critical(
                        "[BROADCAST] Abortando broadcast '%s' (%s) — canal Meta indisponível (token/auth)",
                        broadcast.get("name"), broadcast_id,
                    )
                    sb.table("broadcasts").update({"status": "paused"}).eq("id", broadcast_id).execute()
                    return
    except Exception as exc:
        logger.error("[BROADCAST] Falha no pre-flight check para broadcast %s: %s", broadcast_id, exc)

    # Recover leads stuck in 'processing' for over 5 minutes (worker crash/restart).
    # If wamid is set, the message reached Meta — mark as sent instead of re-queuing
    # to avoid sending the same template twice.
    cutoff = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
    sb.table("broadcast_leads").update({
        "status": "sent",
        "sent_at": datetime.now(timezone.utc).isoformat(),
    }).eq("broadcast_id", broadcast_id).eq("status", "processing").lt(
        "claimed_at", cutoff
    ).filter("wamid", "not.is", "null").execute()
    sb.table("broadcast_leads").update({"status": "pending", "claimed_at": None}).eq(
        "broadcast_id", broadcast_id
    ).eq("status", "processing").lt("claimed_at", cutoff).filter("wamid", "is", "null").execute()

    # Cap de marketing por usuário (131049): adota as falhas que o webhook marcou e
    # devolve à fila quem já cumpriu as 24h. Roda no início do lote, junto da recuperação
    # de 'processing' órfão, porque é a mesma classe de trabalho — consertar a fila antes
    # de tirar leads dela.
    _sweep_marketing_capped(sb, broadcast_id)

    # Pre-fetch pipeline_id for stage move once per batch — move_to_stage_id is the same for
    # every lead, so querying pipeline_stages inside the per-lead loop is wasteful.
    move_to_stage_id: str | None = broadcast.get("move_to_stage_id")
    target_pipeline_id: str | None = None
    if move_to_stage_id:
        try:
            stage_row = sb.table("pipeline_stages").select("pipeline_id").eq("id", move_to_stage_id).limit(1).execute()
            if stage_row.data:
                target_pipeline_id = stage_row.data[0]["pipeline_id"]
            else:
                logger.warning(
                    "[BROADCAST] move_to_stage_id %s not found in pipeline_stages — stage move skipped for broadcast %s",
                    move_to_stage_id, broadcast_id,
                )
        except Exception as stage_err:
            logger.warning("[BROADCAST] Failed to fetch pipeline for move_to_stage_id %s: %s", move_to_stage_id, stage_err)

    # Segmento da campanha (Épico A4): derivado do nome do pipeline-alvo, uma vez por batch.
    # Persistido em lead.metadata.campaign_segment para a Valéria abrir o 1º turno com a
    # hipótese de segmento (lido em build_outbound_first_turn_context via lead_context).
    campaign_segment: str | None = None
    if target_pipeline_id:
        try:
            pipeline_row = sb.table("pipelines").select("name").eq("id", target_pipeline_id).limit(1).execute()
            if pipeline_row.data:
                campaign_segment = _pipeline_name_to_segment(pipeline_row.data[0].get("name"))
        except Exception as seg_err:
            logger.warning("[BROADCAST] Failed to derive campaign_segment for broadcast %s: %s", broadcast_id, seg_err)

    # Persona (prompt_key) do disparo — resolvida 1x por batch. Torna a escolha outbound do
    # operador autoridade na classificação de intent do cold-open (ver dispatch_metadata).
    broadcast_prompt_key = _resolve_broadcast_prompt_key(sb, broadcast.get("agent_profile_id"))
    # Intent do disparo (1x por batch) — os guardrails de higiene abaixo só travam
    # lead quente em disparo FRIO (cold_reactivation), nunca em reativação intencional.
    broadcast_intent = classify_template_intent(
        broadcast.get("template_name"), broadcast_prompt_key,
    )

    # Fluxo de botões (kind='button_flow') — resolvido 1x por batch. Decide duas coisas
    # que não existem em disparo comum: o payload custom de cada botão e o flow_state
    # semeado na conversa. Perfil normal ⇒ tudo isto fica None/False e nada muda.
    is_button_flow = _broadcast_agent_kind(sb, broadcast.get("agent_profile_id")) == _KIND_BUTTON_FLOW
    plano_de_botoes = _resolve_plano_de_botoes(sb, broadcast) if is_button_flow else None
    button_flow_trilha = plano_de_botoes.trilha if plano_de_botoes else None
    button_flow_indices = plano_de_botoes.indices if plano_de_botoes else None
    button_flow_toque = _toque_do_disparo(broadcast)
    if is_button_flow:
        logger.info(
            "[BUTTON FLOW] broadcast %s ('%s') — trilha=%s toque=%s índices=%s",
            broadcast_id, broadcast.get("template_name"), button_flow_trilha,
            button_flow_toque, button_flow_indices,
        )

    pending_leads = get_pending_broadcast_leads(broadcast_id, limit=10)
    logger.info(f"[DEBUG-BROADCAST] broadcast={broadcast_id} pending_leads={len(pending_leads)}")

    if not pending_leads:
        # Count both pending and processing — don't mark complete while another worker holds claims
        # `marketing_capped` conta como pendente: são leads ADIADOS, não concluídos.
        # Sem eles nesta contagem o broadcast viraria 'completed' com a fila cheia, e
        # process_broadcasts só varre broadcasts 'running' — os adiados nunca sairiam.
        remaining = (
            sb.table("broadcast_leads")
            .select("id", count="exact")
            .eq("broadcast_id", broadcast_id)
            .in_("status", ["pending", "processing", MARKETING_CAPPED_STATUS])
            .execute()
            .count
        )
        if not remaining:
            sb.table("broadcasts").update({"status": "completed"}).eq("id", broadcast_id).execute()
            logger.info(f"Broadcast {broadcast_id} completed")
        return

    for bl in pending_leads:
        # Atomic claim: only proceeds if this worker wins the race
        claim = (
            sb.table("broadcast_leads")
            .update({"status": "processing", "claimed_at": datetime.now(timezone.utc).isoformat()})
            .eq("id", bl["id"])
            .eq("status", "pending")
            .execute()
        )
        if not claim.data:
            logger.info(f"[BROADCAST] Lead {bl['id']} already claimed by another worker, skipping")
            continue
        # Check if still running
        current = sb.table("broadcasts").select("status").eq("id", broadcast_id).single().execute().data
        if current["status"] != "running":
            return

        lead = bl["leads"]

        # CAMADA 2 — guardrail rígido: ABORTA o envio se o lead estiver na blacklist AGORA
        # (opt-out dado entre a criação da campanha e este momento). Marca o job e não envia.
        block_reason = _blacklist_guardrail(lead)
        if block_reason:
            logger.warning(
                "[BROADCAST][BLACKLIST] lead %s (%s) na blacklist — disparo ABORTADO (%s)",
                lead.get("id"), lead.get("phone"), block_reason,
            )
            mark_broadcast_lead_failed(bl["id"], block_reason)
            increment_broadcast_failed(broadcast_id)
            continue

        # CAMADA 2.1 — higiene de lista fria (auditoria 08/07): cliente ativo/contato
        # humano recente não recebe template de "atualização de cadastro" (caso Nayara:
        # compradora de maio levou o template frio 3x em 13 dias).
        hot_reason = _hot_lead_guardrail(lead, broadcast_intent)
        if hot_reason:
            logger.warning(
                "[BROADCAST][HOT] lead %s (%s) — envio pulado (%s)",
                lead.get("id"), lead.get("phone"), hot_reason,
            )
            mark_broadcast_lead_failed(bl["id"], hot_reason)
            increment_broadcast_failed(broadcast_id)
            continue

        # CAMADA 2.2 — dedup lead+template na janela (caso Daniel: re-blast idêntico
        # em 4 dias terminou em "Parar mensagens").
        dedup_reason = _template_dedup_guardrail(lead.get("id"), broadcast.get("template_name"))
        if dedup_reason:
            logger.warning(
                "[BROADCAST][DEDUP] lead %s (%s) — envio pulado (%s)",
                lead.get("id"), lead.get("phone"), dedup_reason,
            )
            mark_broadcast_lead_failed(bl["id"], dedup_reason)
            increment_broadcast_failed(broadcast_id)
            continue

        # CAMADA 2.3 — trava de 48 h (H117, 16/12/2026): no máximo 1 mensagem de marketing
        # por lead a cada 48 h. Quem recebeu toque automático do João nas últimas 48 h é
        # pulado, salvo "enviar mesmo assim" na tela (`liberado_trava_48h`).
        trava_reason = trava_48h.motivo_trava_48h(
            sb, lead.get("id"), liberado=bool(bl.get("liberado_trava_48h")))
        if trava_reason:
            logger.warning(
                "[BROADCAST][TRAVA_48H] lead %s (%s) — envio pulado (%s)",
                lead.get("id"), lead.get("phone"), trava_reason,
            )
            mark_broadcast_lead_failed(bl["id"], trava_reason)
            increment_broadcast_failed(broadcast_id)
            continue

        try:
            channel_id = broadcast.get("channel_id")
            if not channel_id:
                logger.warning(
                    f"[BROADCAST] broadcast {broadcast_id} has no channel_id, skipping lead {lead['phone']}"
                )
                mark_broadcast_lead_failed(bl["id"], "broadcast has no channel_id")
                increment_broadcast_failed(broadcast_id)
                continue

            channel = get_channel_by_id(channel_id)
            if not channel:
                logger.error(f"[BROADCAST] Channel {channel_id} not found, skipping lead {lead['phone']}")
                mark_broadcast_lead_failed(bl["id"], f"channel {channel_id} not found")
                increment_broadcast_failed(broadcast_id)
                continue
            provider = get_provider(channel)
            components = _build_template_components(
                broadcast.get("template_variables") or {},
                lead,
                button_flow_trilha=button_flow_trilha,
                button_flow_toque=button_flow_toque,
                button_flow_indices=button_flow_indices,
            )
            # Endereço ENTREGÁVEL do DISPARO FRIO. Modo estrito: só confia no wa_id se ele
            # tiver procedência (from real de inbound / captura pós-envio). Lead frio sem
            # histórico → phone de 13 dígitos (E.164 com o 9), a forma canônica que a Meta
            # espera. Evita o descarte silencioso de um wa_id de 12 dígitos poluído.
            send_target = resolve_send_target(
                lead, fallback=lead["phone"], require_inbound_provenance=True
            )
            logger.info(
                "[BROADCAST] sending template '%s' (%s) to %s — components: %s",
                broadcast["template_name"],
                broadcast.get("template_language_code", "pt_BR"),
                send_target,
                components,
            )
            send_response = await provider.send_template(
                to=send_target,
                template_name=broadcast["template_name"],
                components=components,
                language_code=broadcast.get("template_language_code", "pt_BR"),
            )
            # Save wamid BEFORE marking as sent so the crash-recovery window can detect
            # that the message already reached Meta and avoid a duplicate send.
            wamid = None
            try:
                wamid = (send_response.get("messages") or [{}])[0].get("id")
                if wamid:
                    save_broadcast_lead_wamid(bl["id"], wamid)
            except Exception as wamid_err:
                logger.warning("[BROADCAST] Could not save wamid for lead %s: %s", lead["phone"], wamid_err)
            # NB: NÃO carimbamos procedência a partir da resposta SÍNCRONA do envio. A Meta
            # devolve contacts[0].wa_id (e HTTP 200 "accepted") mesmo para endereços que ela
            # NÃO entrega — foi o que recriou a poluição do wa_id. A procedência (wa_id_confirmed_at)
            # passa a vir só de prova ASSÍNCRONA de tráfego real: webhook delivered/read ou inbound
            # (ver _handle_delivery_status e o captura de wa_id do inbound em meta_router).
            mark_broadcast_lead_sent(bl["id"])
            increment_broadcast_sent(broadcast_id)
            # Send OK → zera a sequência de erros de template deste broadcast: o
            # circuit breaker só conta falhas CONSECUTIVAS (template quebrado falha
            # p/ todo lead; sucesso no meio prova que o template está são).
            _template_error_streaks.pop(broadcast_id, None)

            # Registra observação analítica de disparo no card de CRM (fail-soft).
            record_dispatch_note(lead["id"], broadcast["template_name"])

            # Fire post_broadcast automation trigger (fire-and-forget)
            try:
                from app.automation.triggers import fire_trigger as _fire_trigger
                asyncio.create_task(_fire_trigger("post_broadcast", str(lead["id"]), {
                    "broadcast_id": str(broadcast_id),
                    "replied_only": False,
                }))
            except Exception as trig_err:
                logger.warning("[BROADCAST] post_broadcast trigger error: %s", trig_err)

            # Move lead's deal to configured Kanban stage if set
            if move_to_stage_id and target_pipeline_id:
                try:
                    # B7: só deals abertos; ganho/perdido ficam intactos.
                    moved = _mover_deals_do_disparo(sb, lead, target_pipeline_id, move_to_stage_id)
                    # Track the move timestamp on the broadcast_lead row (só se algo mudou)
                    if moved:
                        try:
                            sb.table("broadcast_leads").update({
                                "deal_moved_at": datetime.now(timezone.utc).isoformat(),
                            }).eq("id", bl["id"]).execute()
                        except Exception as track_err:
                            logger.debug("[BROADCAST] deal_moved_at not tracked (run migration): %s", track_err)
                except Exception as move_err:
                    logger.warning(
                        "[BROADCAST] Failed to move deal for lead %s: %s",
                        lead["id"], move_err,
                    )

            # Always record conversation and persist outbound message
            conversation = None
            try:
                logger.info(f"[DEBUG-BROADCAST] step=get_or_create_conversation lead_id={lead['id']} channel_id={channel_id}")
                conversation = get_or_create_conversation(lead["id"], channel_id)
                logger.info(f"[DEBUG-BROADCAST] got conversation id={conversation.get('id') if conversation else None}")
                conv_updates = _build_conv_updates(broadcast)
                logger.info(f"[DEBUG-BROADCAST] step=update_conversation id={conversation['id']} updates={conv_updates}")
                update_conversation(conversation["id"], **conv_updates)
                logger.info(f"[DEBUG-BROADCAST] update_conversation OK")
                # Estado do fluxo em write SEPARADO: `flow_state` depende da migration
                # 20260820 e, no mesmo update, um erro dela derrubaria junto o status e
                # o agent_profile_id da conversa — que são o que faz o gate do fluxo
                # reconhecer a conversa quando o lead responder.
                if is_button_flow:
                    _seed_flow_state(
                        conversation["id"], button_flow_trilha, button_flow_toque,
                        broadcast.get("template_name"),
                    )
            except Exception as ce:
                logger.error(
                    f"[BROADCAST] Could not update conversation for {lead['phone']}: {ce}",
                    exc_info=True,
                )

            # Update ai_enabled on the lead regardless of whether conversation update succeeded.
            # This is the gate that controls whether Valeria responds when the lead replies.
            try:
                lead_updates = _build_lead_updates(broadcast, channel, lead, campaign_segment)
                logger.info(f"[DEBUG-BROADCAST] step=update_lead updates={lead_updates} lead_id={lead['id']}")
                update_lead(lead["id"], **lead_updates)
                logger.info(f"[DEBUG-BROADCAST] update_lead OK")
            except Exception as ce:
                logger.error(
                    f"[BROADCAST] Could not update lead ai_enabled for {lead['phone']}: {ce}",
                    exc_info=True,
                )

            try:
                if conversation:
                    logger.info(f"[DEBUG-BROADCAST] step=save_message conv_id={conversation['id']} lead_id={lead['id']}")
                    rendered_content = await _render_template_body(
                        broadcast["template_name"],
                        broadcast.get("template_variables") or {},
                        lead,
                        channel,
                    )
                    saved = save_message(
                        conversation["id"],
                        lead["id"],
                        "assistant",
                        rendered_content,
                        sent_by="broadcast",
                        wamid=wamid,
                        metadata=dispatch_metadata(broadcast["template_name"], broadcast_prompt_key),
                    )
                    logger.info(f"[DEBUG-BROADCAST] save_message OK returned={saved}")
                else:
                    logger.error(
                        f"[BROADCAST] Skipping save_message for {lead['phone']}: no conversation"
                    )
            except Exception as ce:
                logger.error(
                    f"[BROADCAST] Could not save message for {lead['phone']}: {ce}",
                    exc_info=True,
                )

            # Enroll in campaign if configured
            if broadcast.get("campaign_id"):
                try:
                    from app.campaigns.service import (
                        get_campaign, list_nodes, create_enrollment as create_campaign_enrollment,
                        is_already_enrolled,
                    )
                    campaign = get_campaign(broadcast["campaign_id"])
                    if campaign and campaign["status"] == "active":
                        nodes = list_nodes(campaign["id"])
                        trigger = next((n for n in nodes if n["type"] == "trigger"), None)
                        if trigger and trigger.get("next_node_id") and not is_already_enrolled(campaign["id"], lead["id"]):
                            create_campaign_enrollment(
                                campaign_id=campaign["id"],
                                lead_id=lead["id"],
                                current_node_id=trigger["next_node_id"],
                                next_execute_at=datetime.now(timezone.utc),
                            )
                except Exception as ce:
                    logger.warning("[CAMPAIGNS] Could not enroll lead %s from broadcast: %s", lead.get("phone", lead["id"]), ce)

            logger.info(f"Template sent to {lead['phone']}")

        except httpx.HTTPStatusError as http_err:
            meta_err: dict = {}
            try:
                meta_err = http_err.response.json().get("error", {})
                detail = meta_err.get("message", str(http_err))
                code = meta_err.get("code", "")
                error_msg = f"Meta {http_err.response.status_code}: {detail}"
                if code:
                    error_msg += f" (código {code})"
            except Exception:
                error_msg = str(http_err)
            # 131049 — cap de marketing POR USUÁRIO. Único erro Meta que NÃO é falha:
            # a mensagem não saiu porque o lead já recebeu marketing demais hoje (de
            # qualquer marca), e a própria Meta manda esperar 24h. Marcar `failed` aqui
            # custaria duas vezes: perderia o lead nesta onda e, como o dedup de 14 dias
            # só olha envios BEM-SUCEDIDOS, ele voltaria à fila sem nunca ter sido tocado.
            # Se o adiamento não pegar (migration ausente), cai no tratamento de sempre.
            adiado_por_cap = _is_marketing_cap_error(meta_err) and _defer_marketing_capped_lead(
                sb, bl["id"], broadcast_id, error_msg, from_status="processing",
            )
            if not adiado_por_cap:
                logger.error(f"[BROADCAST] Meta API error para {lead['phone']}: {error_msg}")
                mark_broadcast_lead_failed(bl["id"], error_msg)
                increment_broadcast_failed(broadcast_id)
                # Billing error detected in real-time: pause broadcast immediately so
                # remaining leads are not attempted (they would all fail the same way).
                if meta_err.get("code") == _BILLING_ERROR_CODE:
                    logger.critical(
                        "[BROADCAST] Billing error %d — pausando broadcast %s imediatamente",
                        _BILLING_ERROR_CODE, broadcast_id,
                    )
                    sb.table("broadcasts").update({"status": "paused"}).eq("id", broadcast_id).execute()
                    try:
                        from app.alerts.service import fire_billing_alert
                        asyncio.create_task(fire_billing_alert([meta_err]))
                    except Exception:
                        pass
                    return
                # Erro da classe TEMPLATE (wartime T3, send-side): o lead já foi marcado
                # failed acima SEM requeue — retentar um template quebrado é loop infinito.
                # Circuit breaker: N erros de template consecutivos = o template está
                # quebrado p/ TODOS os leads → pausa o broadcast e alerta critical (chega
                # no WhatsApp/Sentry via T2) em vez de queimar a lista inteira.
                if _is_template_error(http_err.response.status_code, meta_err):
                    streak = _template_error_streaks.get(broadcast_id, 0) + 1
                    _template_error_streaks[broadcast_id] = streak
                    logger.error(
                        "[BROADCAST][TEMPLATE] erro de template no broadcast %s (%d consecutivo(s)): %s",
                        broadcast_id, streak, error_msg,
                    )
                    if streak >= _TEMPLATE_ERROR_PAUSE_THRESHOLD:
                        logger.critical(
                            "[BROADCAST][TEMPLATE] %d erros de template consecutivos — "
                            "pausando broadcast %s (template '%s' quebrado)",
                            streak, broadcast_id, broadcast.get("template_name"),
                        )
                        sb.table("broadcasts").update({"status": "paused"}).eq("id", broadcast_id).execute()
                        _template_error_streaks.pop(broadcast_id, None)
                        try:
                            from app.alerts.service import create_system_alert
                            create_system_alert(
                                "broadcast_template_error",
                                f"Disparo pausado — erro de template '{broadcast.get('template_name')}'",
                                (
                                    f"O broadcast '{broadcast.get('name') or broadcast_id}' foi pausado "
                                    f"automaticamente após {streak} erros de template consecutivos. "
                                    f"Último erro da Meta: {error_msg}. Template: "
                                    f"'{broadcast.get('template_name')}' "
                                    f"({broadcast.get('template_language_code', 'pt_BR')}). Corrija o "
                                    f"template/variáveis e retome o disparo manualmente."
                                ),
                                severity="critical",
                                metadata={
                                    "broadcast_id": str(broadcast_id),
                                    "template_name": broadcast.get("template_name"),
                                    "meta_error_code": meta_err.get("code"),
                                },
                            )
                        except Exception as alert_err:
                            logger.warning(
                                "[BROADCAST][TEMPLATE] alerta não criado p/ %s: %s",
                                broadcast_id, alert_err,
                            )
                        return
        except httpx.TransportError as transport_err:
            # Queda TRANSITÓRIA de conexão (GOAWAY/RemoteProtocolError/ConnectError) que
            # esgotou os retries HTTP do _request_with_retry. NÃO é uma rejeição da Meta —
            # o número provavelmente está OK, a rede é que caiu. Requeue p/ 'pending' (o
            # próximo tick retenta) em vez de queimar o lead como falha permanente. Não
            # incrementa o contador de falhas. Paridade com o retry de GOAWAY do processor.
            logger.warning(
                "[BROADCAST] Erro transitório de conexão p/ %s: %s — requeue (não é falha permanente)",
                lead["phone"], transport_err,
            )
            requeue_broadcast_lead(bl["id"])
        except Exception as e:
            logger.error(f"Failed to send to {lead['phone']}: {e}")
            mark_broadcast_lead_failed(bl["id"], str(e))
            increment_broadcast_failed(broadcast_id)

        interval = random.randint(
            broadcast.get("send_interval_min", 3),
            broadcast.get("send_interval_max", 8),
        )
        await asyncio.sleep(interval)
