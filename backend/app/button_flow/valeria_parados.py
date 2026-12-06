"""Quem parou na ValerIA de botões v1: repasse por tempo, lembrete e recontato prometido.

Três rotinas, todas chamadas pela varredura de 10 minutos (`valeria_repasse.varrer`) e
todas DESLIGADAS por padrão, cada uma com a sua chave. Vêm da investigação do CRM de
30/11/2026 (frente F2) e das decisões do Rafael (DECISOES.md):

  14. `repassar_parados`  — quem viu a oferta (preço ou proposta) e não clicou vai ao
      vendedor com card. A varredura que existia só olhava a v2, e a produção roda a v1:
      108 conversas pararam nessas telas sem ninguém.
      Chave: `VALERIA_REPASSE_AUTO_V1_ENABLED`.
  13. `lembrar_parados`   — quem parou no menu ou no meio recebe um toque depois de
      3 h e outro depois de 20 h, sempre dentro da janela de 24 h da última mensagem
      dele (mensagem livre, sem template). 425 conversas morreram na 1ª tela sem
      segunda tentativa. O desenho final e os textos são da cadeia única da F3; os que
      estão aqui são PROVISÓRIOS. Chave: `VALERIA_LEMBRETE_ENABLED`.
  15. `cumprir_recontatos` — "anotei aqui e te chamo nessa época" passa a ter quem leia
      a data (`leads.metadata.recontatar_em`). Fora da janela de 24 h só template
      alcança o lead: sem `VALERIA_RECONTATO_TEMPLATE` a rotina não envia nada.
      Chave: `VALERIA_RECONTATO_ENABLED`.

Tetos por rodada em todas (a explosão de follow-up de 03–04/10/2026 veio de agendamento
sem limite). Nenhuma levanta.
"""
from __future__ import annotations

import asyncio
import logging
import os
from dataclasses import replace
from datetime import datetime, timedelta, timezone

from app.button_flow import config, effects
from app.button_flow import valeria_arvore as arvore
from app.button_flow import valeria_engine as motor
from app.button_flow import valeria_politica as politica
from app.button_flow import valeria_registry as reg
from app.button_flow import valeria_resumo as resumo_lead
from app.db.supabase import get_supabase

logger = logging.getLogger(__name__)
_LOG = "[VALERIA PARADOS]"
_TZ_BR = timezone(timedelta(hours=-3))
_LIGADO = ("1", "on", "true", "yes")

TAMANHO_PAGINA = 200
MAX_PAGINAS = 5

# ── 14. repasse por tempo ───────────────────────────────────────────────────
ENV_REPASSE = "VALERIA_REPASSE_AUTO_V1_ENABLED"
REPASSE_MIN_HORAS = 2
REPASSE_MAX_HORAS = 22
MAX_REPASSES_POR_RODADA = 30
# PROVISÓRIO (redação da F4). `{quando}` diz a verdade sobre o horário do João.
MSG_REPASSE_AUTO = ("vi que você parou por aqui, então já deixei o João Brás avisado "
                    "pra te ajudar\n\n{quando}")

# ── 13. lembretes ───────────────────────────────────────────────────────────
ENV_LEMBRETE = "VALERIA_LEMBRETE_ENABLED"
LEMBRETE_1_HORAS = 3.0
LEMBRETE_2_HORAS = 20.0
LEMBRETE_FIM_HORAS = 23.5          # depois disso a janela de 24 h fecha
LEMBRETE_HORA_INICIO = 8           # não manda de madrugada
LEMBRETE_HORA_FIM = 21
MAX_LEMBRETES_POR_RODADA = 40
# Esperam a aprovação do Rafael (S4, 05/12/2026). A linha do "atendente" só entra com a
# árvore nova ligada: é ela que faz a palavra levar ao vendedor (decisão 21).
CORPO_LEMBRETE = {
    1: "oi! ficou faltando só um toque pra eu te levar pro que você precisa 👇",
    2: ("passando pra não te deixar sem resposta: se ainda fizer sentido, é só tocar "
        "numa opção 👇"),
}
LINHA_ATENDENTE = "se preferir falar com uma pessoa, escreve \"atendente\""

# ── 15. recontato prometido ─────────────────────────────────────────────────
ENV_RECONTATO = "VALERIA_RECONTATO_ENABLED"
ENV_RECONTATO_TEMPLATE = "VALERIA_RECONTATO_TEMPLATE"
ENV_RECONTATO_IDIOMA = "VALERIA_RECONTATO_TEMPLATE_LANG"
ENV_RECONTATO_COM_NOME = "VALERIA_RECONTATO_TEMPLATE_COM_NOME"
MAX_RECONTATOS_POR_RODADA = 15
RECONTATO_HORA_INICIO = 9
RECONTATO_HORA_FIM = 18
# Ramo do adiamento → tela em que a resposta do lead reabre o fluxo (mesma porta da LP).
ENTRADA_DO_RAMO = {"atacado": "N1", "private_label": "P1"}


def _ligado(nome_env: str) -> bool:
    return (os.getenv(nome_env) or "").strip().lower() in _LIGADO


def repasse_habilitado() -> bool:
    return _ligado(ENV_REPASSE)


def lembrete_habilitado() -> bool:
    return _ligado(ENV_LEMBRETE)


def recontato_habilitado() -> bool:
    return _ligado(ENV_RECONTATO)


def _horas_desde(valor, agora: datetime) -> float | None:
    try:
        dt = datetime.fromisoformat(str(valor).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return max((agora - dt).total_seconds() / 3600, 0.0)


def _lead_da_linha(conv: dict) -> dict | None:
    lead = conv.get("leads")
    if isinstance(lead, list):
        lead = lead[0] if lead else None
    return lead if isinstance(lead, dict) else None


def _pagina(sb, nos: list[str], inicio: str, fim: str, offset: int) -> list[dict]:
    return (
        sb.table("conversations")
        .select("*, leads(*)")
        .eq("flow_state->>flow", reg.FLOW_ID)
        .in_("flow_state->>node", nos)
        .is_("flow_state->>repasse_auto", "null")
        .gte("last_customer_message_at", inicio)
        .lte("last_customer_message_at", fim)
        .order("last_customer_message_at")
        .order("id")
        .range(offset, offset + TAMANHO_PAGINA - 1)
        .execute()
        .data
    ) or []


async def _guardas(lead: dict, conversation: dict, channel: dict) -> str | None:
    """As guardas de um turno normal. Devolve o motivo de NÃO agir, ou None."""
    from app.button_flow import runner as irmao
    from app.button_flow import valeria_runner as v1

    if not config.enabled(reg.FLOW_ID):
        return "fluxo desligado"
    if lead.get("opt_out") is True:
        return "opt-out"
    if lead.get("human_control") is True:
        return "humano no controle"
    fluxo = await asyncio.to_thread(irmao.fluxo_efetivo, conversation, channel)
    if fluxo != reg.FLOW_ID:
        return f"conversa não é da v1 ({fluxo})"
    deal = await asyncio.to_thread(v1.get_open_deal, lead.get("id"))
    return await asyncio.to_thread(
        irmao._motivo_para_nao_rodar, lead, conversation.get("flow_state"), deal)


async def _canal_e_provedor(conv: dict):
    from app.channels.service import get_channel_by_id
    from app.whatsapp.registry import get_provider

    if not conv.get("channel_id"):
        return None, None
    channel = await asyncio.to_thread(get_channel_by_id, conv["channel_id"])
    if not channel:
        return None, None
    return channel, get_provider(channel)


# ═══ 14. Repasse por tempo ══════════════════════════════════════════════════
def _travar_repasse(conversation_id, estado: dict, node: str, quando: str) -> bool:
    """UPDATE condicional: só grava se o nó é o lido e ninguém repassou antes."""
    resultado = (
        get_supabase().table("conversations")
        .update({"flow_state": {**estado, "repasse_auto": quando}})
        .eq("id", conversation_id)
        .eq("flow_state->>node", node)
        .is_("flow_state->>repasse_auto", "null")
        .execute()
    )
    return bool(getattr(resultado, "data", None))


async def repassar_parado(*, lead: dict, conversation: dict, channel: dict, provider,
                          horas: float) -> bool:
    """Leva ao vendedor quem parou numa tela de oferta. True = este chamador repassou."""
    from app.button_flow import valeria_runner as v1
    from app.leads import repasse as _repasse

    conversation_id = conversation.get("id")
    try:
        estado = conversation.get("flow_state")
        node = v1.no_atual(estado)
        if node not in arvore.NOS_DE_OFERTA:
            return False
        motivo = await _guardas(lead, conversation, channel)
        if motivo:
            logger.info("%s repasse por tempo não roda conv=%s: %s", _LOG,
                        conversation_id, motivo)
            return False
        ramo = v1._ramo_do_estado(estado, node)
        destino = reg.HANDOFF_DO_RAMO.get(ramo or "")
        if destino is None:
            return False
        quando = datetime.now(timezone.utc).isoformat()
        if not await asyncio.to_thread(_travar_repasse, conversation_id, estado, node, quando):
            return False
    except Exception as exc:
        logger.error("%s repasse por tempo não travado conv=%s: %s", _LOG,
                     conversation_id, exc, exc_info=True)
        return False

    estado_travado = {**estado, "repasse_auto": quando}
    try:
        nos, terminais, *_ = await asyncio.to_thread(v1._carregar_conteudo)
        decisao = motor._ir_para(destino, nos, terminais)
        respostas = resumo_lead.respostas_do(estado)
        digitados = await asyncio.to_thread(v1._textos_digitados, conversation_id)
        codigo = _repasse.MOTIVO_AUTOMATICO
        resumo = resumo_lead.resumo(respostas, digitados, ramo, codigo) or None
        efeitos = decisao.efeitos
        if resumo_lead.e_brinde(respostas):
            efeitos = replace(efeitos, tags=(*efeitos.tags, arvore.TAG_BRINDE))
        with _repasse.motivo_do_repasse(codigo, resumo_lead.estados(respostas, codigo)):
            await asyncio.to_thread(
                effects.aplicar, efeitos, lead=lead,
                conversation_id=conversation_id, evidencia={"origem": "repasse_auto"},
                fluxo=effects.FLUXO_VALERIA, ramo=ramo, resumo=resumo,
                motivo_texto=f"repasse automático — parado há {horas:.0f}h em {node}",
            )
        telefone = v1.resolve_send_target(lead, lead.get("phone"))
        terminal = terminais.get(destino)
        corpo = v1._resolver(MSG_REPASSE_AUTO, politica.contexto())
        resultado = await provider.send_text(telefone, corpo)
        if resultado is not None:
            await v1._persistir_mensagem(
                conversation, lead, motor.Mensagem(corpo=corpo, botoes=()), {}, None,
                resultado, terminal=terminal)
            await v1._enviar_cartao(provider, telefone, terminal, channel,
                                    conversation=conversation, lead=lead)
        campos = v1.proximo_estado(estado_travado, destino)
        await v1._persistir_estado(conversation, estado_travado, campos)
        logger.info("%s repasse por tempo conv=%s %s -> %s", _LOG, conversation_id,
                    node, destino)
    except Exception as exc:
        logger.error("%s repasse por tempo incompleto conv=%s: %s", _LOG,
                     conversation_id, exc, exc_info=True)
    return True


async def repassar_parados() -> int:
    """Varre a v1 atrás de quem parou na oferta entre 2 h e 22 h atrás."""
    if not repasse_habilitado():
        return 0
    try:
        agora = datetime.now(timezone.utc)
        inicio = (agora - timedelta(hours=REPASSE_MAX_HORAS)).isoformat()
        fim = (agora - timedelta(hours=REPASSE_MIN_HORAS)).isoformat()
        sb = get_supabase()
        feitos = 0
        offset = 0
        for _ in range(MAX_PAGINAS):
            linhas = await asyncio.to_thread(
                _pagina, sb, sorted(arvore.NOS_DE_OFERTA), inicio, fim, offset)
            for conv in linhas:
                if feitos >= MAX_REPASSES_POR_RODADA:
                    break
                try:
                    lead = _lead_da_linha(conv)
                    if not lead:
                        continue
                    channel, provider = await _canal_e_provedor(conv)
                    if not channel:
                        continue
                    conversa = {k: v for k, v in conv.items() if k != "leads"}
                    horas = _horas_desde(conv.get("last_customer_message_at"), agora)
                    if await repassar_parado(lead=lead, conversation=conversa,
                                             channel=channel, provider=provider,
                                             horas=horas or REPASSE_MIN_HORAS):
                        feitos += 1
                except Exception as exc:
                    logger.error("%s repasse por tempo falhou conv=%s: %s", _LOG,
                                 conv.get("id"), exc, exc_info=True)
            if feitos >= MAX_REPASSES_POR_RODADA or len(linhas) < TAMANHO_PAGINA:
                break
            offset += TAMANHO_PAGINA
        logger.info("%s repasse por tempo: %d repasse(s)", _LOG, feitos)
        return feitos
    except Exception as exc:
        logger.error("%s repasse por tempo abortado: %s", _LOG, exc, exc_info=True)
        return 0


# ═══ 13. Lembretes ══════════════════════════════════════════════════════════
def toque_devido(horas: float | None, ja_enviados: int, agora: datetime) -> int | None:
    """Qual lembrete cabe agora (1 ou 2), ou None. Pura.

    1º: de 3 h a 20 h depois da última mensagem do lead, se nenhum saiu.
    2º: de 20 h a 23,5 h, se saiu no máximo um. Fora de 8h–21h (Brasília) não sai nada;
    a rodada seguinte pega, enquanto a janela de 24 h estiver aberta.
    """
    if horas is None:
        return None
    local = agora.astimezone(_TZ_BR)
    if not (LEMBRETE_HORA_INICIO <= local.hour < LEMBRETE_HORA_FIM):
        return None
    if LEMBRETE_2_HORAS <= horas < LEMBRETE_FIM_HORAS and ja_enviados <= 1:
        return 2
    if LEMBRETE_1_HORAS <= horas < LEMBRETE_2_HORAS and ja_enviados == 0:
        return 1
    return None


def _lembretes(estado) -> int:
    valor = estado.get("lembretes", 0) if isinstance(estado, dict) else 0
    return valor if isinstance(valor, int) and not isinstance(valor, bool) else 0


def nos_de_lembrete() -> list[str]:
    """Telas em que o lembrete vale: todas as de conversa, menos as de oferta quando o
    repasse por tempo está ligado (ali quem age é o vendedor, não um segundo aviso)."""
    todos = set(arvore.NOS_TODOS)
    if repasse_habilitado():
        todos -= arvore.NOS_DE_OFERTA
    return sorted(todos)


def _travar_lembrete(conversation_id, estado: dict, node: str, toque: int) -> bool:
    """UPDATE condicional no nó e na contagem lida: duas rodadas não mandam o mesmo toque."""
    consulta = (
        get_supabase().table("conversations")
        .update({"flow_state": {**estado, "lembretes": toque}})
        .eq("id", conversation_id)
        .eq("flow_state->>node", node)
    )
    anteriores = _lembretes(estado)
    if anteriores:
        consulta = consulta.eq("flow_state->>lembretes", str(anteriores))
    else:
        consulta = consulta.is_("flow_state->>lembretes", "null")
    return bool(getattr(consulta.execute(), "data", None))


def corpo_do_lembrete(toque: int, no: reg.No) -> str:
    """O lembrete + a pergunta da tela em que o lead parou (último parágrafo do corpo)."""
    pergunta = (no.corpo or "").strip().split("\n\n")[-1].strip()
    aviso = CORPO_LEMBRETE.get(toque, CORPO_LEMBRETE[1])
    if toque >= 2 and arvore.ligada():
        aviso = f"{aviso}\n\n{LINHA_ATENDENTE}"
    return f"{aviso}\n\n{pergunta}" if pergunta else aviso


async def lembrar_parado(*, lead: dict, conversation: dict, channel: dict, provider,
                         toque: int) -> bool:
    """Reenvia a tela em que o lead parou, com o texto do lembrete. True = enviou."""
    from app.button_flow import valeria_runner as v1

    conversation_id = conversation.get("id")
    try:
        estado = conversation.get("flow_state")
        node = v1.no_atual(estado)
        nos, _terminais, _nudge, rotulo_lista, _ = await asyncio.to_thread(
            v1._carregar_conteudo)
        no = nos.get(node or "")
        if no is None or not no.botoes:
            return False
        motivo = await _guardas(lead, conversation, channel)
        if motivo:
            return False
        if not await asyncio.to_thread(_travar_lembrete, conversation_id, estado, node, toque):
            return False
        conversation["flow_state"] = {**estado, "lembretes": toque}
        telefone = v1.resolve_send_target(lead, lead.get("phone"))
        corpo = corpo_do_lembrete(toque, no)
        contexto = await asyncio.to_thread(v1._contexto_de_envio, no,
                                           motor.Decisao(proximo_no=node))
        resultado = await v1.enviar_no(provider, telefone, no, contexto, corpo=corpo,
                                       rotulo_lista=rotulo_lista, sem_foto=True)
        if resultado is None:
            return False
        await v1._persistir_mensagem(
            conversation, lead, motor.Mensagem(corpo=corpo, botoes=no.botoes), contexto,
            no, resultado, sem_foto=True, rotulo_lista=rotulo_lista)
        logger.info("%s lembrete %d enviado conv=%s nó=%s", _LOG, toque,
                    conversation_id, node)
        return True
    except Exception as exc:
        logger.error("%s lembrete não enviado conv=%s: %s", _LOG, conversation_id, exc,
                     exc_info=True)
        return False


async def lembrar_parados() -> int:
    if not lembrete_habilitado():
        return 0
    try:
        agora = datetime.now(timezone.utc)
        if toque_devido(LEMBRETE_1_HORAS, 0, agora) is None:
            return 0                                   # fora de 8h–21h
        inicio = (agora - timedelta(hours=LEMBRETE_FIM_HORAS)).isoformat()
        fim = (agora - timedelta(hours=LEMBRETE_1_HORAS)).isoformat()
        sb = get_supabase()
        nos = nos_de_lembrete()
        enviados = 0
        offset = 0
        for _ in range(MAX_PAGINAS):
            linhas = await asyncio.to_thread(_pagina, sb, nos, inicio, fim, offset)
            for conv in linhas:
                if enviados >= MAX_LEMBRETES_POR_RODADA:
                    break
                try:
                    lead = _lead_da_linha(conv)
                    estado = conv.get("flow_state")
                    horas = _horas_desde(conv.get("last_customer_message_at"), agora)
                    toque = toque_devido(horas, _lembretes(estado), agora)
                    if not lead or toque is None:
                        continue
                    channel, provider = await _canal_e_provedor(conv)
                    if not channel:
                        continue
                    conversa = {k: v for k, v in conv.items() if k != "leads"}
                    if await lembrar_parado(lead=lead, conversation=conversa,
                                            channel=channel, provider=provider,
                                            toque=toque):
                        enviados += 1
                except Exception as exc:
                    logger.error("%s lembrete falhou conv=%s: %s", _LOG, conv.get("id"),
                                 exc, exc_info=True)
            if enviados >= MAX_LEMBRETES_POR_RODADA or len(linhas) < TAMANHO_PAGINA:
                break
            offset += TAMANHO_PAGINA
        logger.info("%s lembretes: %d enviado(s)", _LOG, enviados)
        return enviados
    except Exception as exc:
        logger.error("%s lembretes abortados: %s", _LOG, exc, exc_info=True)
        return 0


# ═══ 15. Recontato prometido ════════════════════════════════════════════════
def _hora_de_recontato(agora: datetime) -> bool:
    local = agora.astimezone(_TZ_BR)
    return (local.isoweekday() <= 5
            and RECONTATO_HORA_INICIO <= local.hour < RECONTATO_HORA_FIM)


def _leads_com_recontato_vencido(sb, agora_iso: str) -> list[dict]:
    return (
        sb.table("leads")
        .select("id, phone, name, opt_out, human_control, metadata")
        .lte("metadata->>recontatar_em", agora_iso)
        .is_("metadata->>recontato_feito", "null")
        .order("metadata->>recontatar_em")
        .limit(MAX_RECONTATOS_POR_RODADA * 3)
        .execute()
        .data
    ) or []


def _conversa_do_lead(sb, lead_id: str) -> dict | None:
    linhas = (
        sb.table("conversations")
        .select("*")
        .eq("lead_id", lead_id)
        .eq("flow_state->>flow", reg.FLOW_ID)
        .order("last_customer_message_at", desc=True)
        .limit(1)
        .execute()
        .data
    ) or []
    return linhas[0] if linhas else None


async def cumprir_recontato(*, lead: dict, conversation: dict, channel: dict, provider,
                            template: str) -> bool:
    """Manda o template de recontato e deixa a conversa pronta para a resposta."""
    from app.button_flow import valeria_runner as v1

    lead_id = lead.get("id")
    try:
        agora = datetime.now(timezone.utc).isoformat()
        # Marca ANTES de enviar: duas rodadas não mandam o mesmo recontato, e um envio
        # que falhe fica registrado como tentativa (o operador vê a nota).
        if not await asyncio.to_thread(
                effects.atualizar_metadata, lead,
                {"recontato_feito": {"at": agora, "template": template}},
                rotulo="recontato_feito"):
            return False
        componentes = None
        if _ligado(ENV_RECONTATO_COM_NOME):
            primeiro_nome = (lead.get("name") or "").strip().split(" ")[0] or "tudo bem"
            componentes = [{"type": "body",
                            "parameters": [{"type": "text", "text": primeiro_nome}]}]
        telefone = v1.resolve_send_target(lead, lead.get("phone"))
        resultado = await provider.send_template(
            telefone, template, components=componentes,
            language_code=(os.getenv(ENV_RECONTATO_IDIOMA) or "pt_BR").strip())
        estado = conversation.get("flow_state") or {}
        ramo = estado.get("ramo") if isinstance(estado, dict) else None
        novo: dict = {"flow": reg.FLOW_ID}
        entrada = ENTRADA_DO_RAMO.get(ramo or "")
        if entrada:
            from app.button_flow import valeria_entrada_lp as entrada_lp
            novo[entrada_lp.CHAVE_ENTRADA] = entrada
        respostas = resumo_lead.respostas_do(estado)
        if respostas:
            novo[resumo_lead.CHAVE] = respostas
        await v1._persistir_estado(conversation, estado, novo)
        await asyncio.to_thread(
            effects.anotar, lead_id, conversation.get("id"),
            f"⏰ [RECONTATO CUMPRIDO] Template {template} enviado na data combinada "
            f"(bot de botões da ValerIA).")
        return resultado is not None
    except Exception as exc:
        logger.error("%s recontato não enviado lead=%s: %s", _LOG, lead_id, exc,
                     exc_info=True)
        return False


async def cumprir_recontatos() -> int:
    if not recontato_habilitado():
        return 0
    template = (os.getenv(ENV_RECONTATO_TEMPLATE) or "").strip()
    if not template:
        logger.info("%s recontato ligado sem %s: nada enviado", _LOG, ENV_RECONTATO_TEMPLATE)
        return 0
    try:
        agora = datetime.now(timezone.utc)
        if not _hora_de_recontato(agora):
            return 0
        sb = get_supabase()
        leads = await asyncio.to_thread(_leads_com_recontato_vencido, sb, agora.isoformat())
        feitos = 0
        for lead in leads:
            if feitos >= MAX_RECONTATOS_POR_RODADA:
                break
            try:
                if lead.get("opt_out") is True or lead.get("human_control") is True:
                    continue
                conv = await asyncio.to_thread(_conversa_do_lead, sb, lead["id"])
                if not conv:
                    continue
                channel, provider = await _canal_e_provedor(conv)
                if not channel or not config.enabled(reg.FLOW_ID):
                    continue
                if await cumprir_recontato(lead=lead, conversation=conv, channel=channel,
                                           provider=provider, template=template):
                    feitos += 1
            except Exception as exc:
                logger.error("%s recontato falhou lead=%s: %s", _LOG, lead.get("id"), exc,
                             exc_info=True)
        logger.info("%s recontatos: %d enviado(s)", _LOG, feitos)
        return feitos
    except Exception as exc:
        logger.error("%s recontatos abortados: %s", _LOG, exc, exc_info=True)
        return 0


async def varrer() -> dict:
    """As três rotinas, em ordem: quem vai ao vendedor não recebe lembrete."""
    return {
        "repasses": await repassar_parados(),
        "lembretes": await lembrar_parados(),
        "recontatos": await cumprir_recontatos(),
    }
