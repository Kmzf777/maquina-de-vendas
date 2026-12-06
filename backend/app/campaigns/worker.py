"""Peças vivas do fluxo de campanhas.

O loop próprio deste módulo (check_campaign_triggers / process_campaign_enrollments)
foi substituído pelo automation engine (app/automation/engine.py) e removido em
09/07/2026 (~200 linhas mortas). Permanecem apenas as funções consumidas por
outros módulos:

- `_execute_send_node`  → automation/engine.py (nó `send` das cadências)
- `handle_campaign_reply` → buffer/processor.py (inbound pausa/cancela/descadastra
  enrollments; desde 16/09/2026 recebe TAMBÉM o texto e o tipo da resposta, e é o que
  permite ramificar por BOTÃO de template — ver `_politica_do_botao`)
- `handle_optout_reply` / `is_optout_reply` / `_gravar_optout` → buffer/processor.py
  (opt-out determinístico do botão de saída dos templates, para o público que nunca
  chega ao LLM; `_gravar_optout` é o corpo compartilhado com a política `optout`)
- `decide_failure_update` / `_is_permanent_error` → classificador puro de erro Meta
  (permanente vs transitório) com suíte própria (test_campaigns_worker_retry.py)
"""
import logging
import re
import unicodedata
from datetime import datetime, timedelta, timezone

from app.db.supabase import get_supabase
from app.campaigns.service import (
    cancel_enrollment,
    pause_enrollment,
    reset_enrollment,
)

logger = logging.getLogger(__name__)

_TZ_BR = timezone(timedelta(hours=-3))

# Back-compat re-exports: decide_failure_update + _is_permanent_error were moved
# to app.automation.retry in Task 4. Re-exported here so existing callers/tests
# that import from campaigns.worker continue to work without modification.
from app.automation.retry import decide_failure_update, _is_permanent_error  # noqa: F401


async def _execute_send_node(enrollment: dict, node: dict, lead: dict, now: datetime) -> str | None:
    from app.whatsapp.registry import get_provider
    from app.channels.service import get_channel_for_lead
    from app.broadcast.worker import (
        _build_template_components, _render_template_body, _broadcast_ai_enabled,
    )
    from app.conversations.service import get_or_create_conversation, update_conversation, save_message
    from app.leads.service import update_lead, record_dispatch_note, is_lead_blacklisted

    # CAMADA 2 — guardrail no instante do envio, espelhando `broadcast/worker.py::
    # _blacklist_guardrail`. A camada 1 (filtro de blacklist no gatilho) só protege quem
    # ainda não entrou: um opt-out registrado NO MEIO de uma esteira não cancela
    # enrollment nenhum — nem o do botão, nem a tool `registrar_optout`, nem o
    # POST /api/leads/{id}/optout do operador: os três cancelam follow-ups e movem deals,
    # e nenhum toca `campaign_enrollments`. Sem esta re-checagem, o próximo toque saía
    # para quem tinha acabado de pedir para parar.
    if is_lead_blacklisted(enrollment.get("lead_id")):
        logger.warning(
            "[CAMPAIGNS] envio abortado — lead %s está na blacklist (opt-out / pipeline Blacklist)",
            enrollment.get("lead_id"),
        )
        return None

    cfg = node["config"]
    template_name = cfg["template_name"]
    template_variables = cfg.get("template_variables", {})
    channel_id = cfg.get("channel_id")

    channel = None
    if channel_id:
        from app.channels.service import get_channel_by_id
        channel = get_channel_by_id(channel_id)
    if not channel:
        channel = get_channel_for_lead(enrollment["lead_id"])
    if not channel:
        logger.warning("[CAMPAIGNS] No channel for lead %s, skipping send", lead["phone"])
        return None

    provider = get_provider(channel)
    components = _build_template_components(template_variables, lead)
    send_resp = await provider.send_template(
        to=lead["phone"],
        template_name=template_name,
        components=components,
        language_code=cfg.get("template_language", "pt_BR"),
    )

    wamid = None
    try:
        wamid = (send_resp.get("messages") or [{}])[0].get("id")
    except Exception:
        pass

    # Registra observação analítica de disparo no card de CRM (fail-soft).
    record_dispatch_note(enrollment["lead_id"], template_name)

    # Persist conversation + message
    try:
        conv = get_or_create_conversation(enrollment["lead_id"], channel["id"])
        update_conversation(conv["id"], status="template_sent")
        rendered = await _render_template_body(template_name, template_variables, lead, channel)
        save_message(conv["id"], enrollment["lead_id"], "assistant", rendered, sent_by="campaign", wamid=wamid)
    except Exception as e:
        logger.warning("[CAMPAIGNS] Could not persist conversation for %s: %s", lead["phone"], e)

    # Update ai_enabled
    try:
        agent_profile_id = cfg.get("agent_profile_id")
        fake_broadcast = {"agent_profile_id": agent_profile_id}
        ai_enabled = _broadcast_ai_enabled(fake_broadcast, channel)
        update_lead(enrollment["lead_id"], ai_enabled=ai_enabled)
    except Exception as e:
        logger.warning("[CAMPAIGNS] Could not update ai_enabled for %s: %s", lead["phone"], e)

    logger.info("[CAMPAIGNS] Sent template '%s' to %s", template_name, lead["phone"])
    return wamid


def _trigger_on_reply(campaign_id: str | None) -> str | None:
    """`on_reply` do nó de GATILHO — a política de resposta da cadeia INTEIRA.

    O nó de envio descreve um toque; o gatilho descreve a esteira. A distinção importa
    porque um enrollment passa a maior parte da vida parado num nó `wait` — e é ali que
    a maioria das respostas chega. Sem esta consulta, `on_reply='cancel'` configurado
    nos envios nunca era alcançado: o enrollment ia para `paused`, estado que
    `is_already_enrolled` conta como ativo e que ninguém retoma, deixando o lead
    inelegível para reentrar na esteira para sempre.

    FAIL-SAFE: campanha sem gatilho, sem o campo, ou erro de leitura → None, e o
    chamador pausa. Pausar por engano é recuperável; cancelar por engano perde a esteira.
    """
    if not campaign_id:
        return None
    try:
        from app.campaigns.service import list_nodes
        for n in list_nodes(campaign_id) or []:
            if n.get("type") == "trigger":
                return (n.get("config") or {}).get("on_reply") or None
    except Exception as exc:
        logger.warning(
            "[CAMPAIGNS] on_reply do gatilho: falha ao ler campanha %s: %s — pausando",
            campaign_id, exc,
        )
    return None


def _trigger_first_node(campaign_id: str | None) -> str | None:
    """`next_node_id` do nó de gatilho — o primeiro nó EXECUTÁVEL da esteira.

    É para ele que `on_reply='reset'` rebobina. Espelha `_trigger_on_reply`: mesma
    consulta (import local de `list_nodes`, para casar com o alvo de patch já usado por
    `test_esteiras_on_reply.py` / `test_esteiras_reply_todos_enrollments_2026_09_04.py`
    — `app.campaigns.service.list_nodes`), mesma doutrina fail-safe (None → o chamador
    pausa em vez de adivinhar).
    """
    if not campaign_id:
        return None
    try:
        from app.campaigns.service import list_nodes
        for n in list_nodes(campaign_id) or []:
            if n.get("type") == "trigger" and n.get("next_node_id"):
                return n["next_node_id"]
    except Exception as exc:
        logger.error("[CAMPAIGNS] falha ao resolver o primeiro nó de %s: %s", campaign_id, exc)
    return None


def handle_campaign_reply(
    lead_id: str, texto: str | None = None, tipo: str | None = None,
) -> None:
    """Called by webhook when a lead sends a message. Pauses (or cancels) EVERY
    active enrollment of the lead, regardless of which node each one is parked on.

    Previously this only acted when the current node was `send`; enrollments
    sitting in `wait` / `condition` / `action` ignored the reply and would
    advance to the next `send`, mailing the lead despite engagement. We now
    treat any inbound message as a signal to pause; the seller can resume
    manually if needed.

    E age sobre TODOS os enrollments, não sobre um. `is_already_enrolled` é por
    CAMPANHA, então o mesmo lead pode estar em duas esteiras ao mesmo tempo — e é o caso
    normal do desenho: card de recompra em "Já chamado" (esteira de reposição) + card em
    "Proposta Enviada" (esteira de proposta). Tratando só a linha que o banco devolvesse
    primeiro, ou a esteira de proposta mandava o D+8 para quem já respondeu, ou a de
    reposição rodava até o fim e marcava como PERDIDO o card de um lead que engajou.

    Cada enrollment é tratado ISOLADO — erro em um não pode deixar os outros armados.

    `texto`/`tipo` (§11, 16/09/2026) são a RESPOSTA em si. Até aqui esta função recebia
    só o id: o motor sabia que o lead falou e nada mais, então um template com os botões
    "Continuar" e "Parar atendimento" aplicava a MESMA política aos dois cliques. O dado
    sempre existiu (`webhook/meta_parser.py` preserva `payload`/`title` e marca
    `parsed_type='button'`) e era descartado nesta fronteira. Default `None` nos dois
    para que qualquer chamador antigo continue válido — e, sem texto, nada muda: nem a
    escrita de `metadata`, nem a escada de políticas.
    """
    from app.campaigns.service import get_active_enrollments_for_lead
    for enrollment in get_active_enrollments_for_lead(lead_id) or []:
        try:
            _registrar_ultima_resposta(enrollment, texto, tipo)
            _apply_reply_policy(enrollment, texto)
        except Exception as exc:
            logger.error(
                "[CAMPAIGNS] falha ao aplicar on_reply no enrollment %s do lead %s: %s",
                enrollment.get("id"), lead_id, exc, exc_info=True,
            )


def _registrar_ultima_resposta(
    enrollment: dict, texto: str | None, tipo: str | None,
) -> None:
    """Grava `metadata.ultima_resposta = {texto, tipo, em}` na matrícula. FAIL-SOFT.

    É o que a condição `clicou_botao` (`automation/engine.py::_execute_condition`) lê
    para ramificar NO MEIO da cadência — sem isto, o clique só conseguiria encerrar a
    esteira, nunca desviá-la. Sem migration: `campaign_enrollments.metadata` já é
    `jsonb` (migration `20260904`).

    Sem resposta nenhuma (chamador antigo) NÃO escreve: compatibilidade não pode custar
    um UPDATE por matrícula a cada inbound.

    O dict é copiado antes de ser alterado e devolvido também EM MEMÓRIA, porque a linha
    que já está na mão do chamador é a mesma que a política vai ler em seguida.
    """
    if texto is None and tipo is None:
        return
    metadata = dict(enrollment.get("metadata") or {})
    metadata["ultima_resposta"] = {
        "texto": texto,
        "tipo": tipo,
        "em": datetime.now(timezone.utc).isoformat(),
    }
    enrollment["metadata"] = metadata
    try:
        from app.campaigns.service import update_enrollment
        update_enrollment(enrollment["id"], metadata=metadata)
    except Exception as exc:
        logger.warning(
            "[CAMPAIGNS] não consegui gravar ultima_resposta na matrícula %s: %s",
            enrollment.get("id"), exc,
        )


def _politica_do_botao(cfg: dict, texto: str | None) -> str | None:
    """A política declarada NO NÓ para o rótulo que o lead respondeu, ou None.

    `on_reply_por_botao` é `{rótulo: política}` — e é aqui que a decisão sai do
    frozenset global de duas frases (`_OPTOUT_REPLY_LABELS`) e passa a ser DECLARADA
    pelo dono da esteira. Qualquer que seja o texto do botão, num template qualquer.

    Os DOIS lados são normalizados: o rótulo é digitado por gente na tela ("Parar
    atendimento"), e exigir que ela acerte a forma canônica seria reintroduzir, no
    campo novo, exatamente o tipo de divergência silenciosa que o registro de nós
    existe para matar.

    IGUALDADE, nunca substring — mesma doutrina de `is_optout_reply`: "não quero parar
    atendimento agora" não é o clique no botão.
    """
    mapa = cfg.get("on_reply_por_botao")
    if not isinstance(mapa, dict) or texto is None:
        return None
    chave = _normalize_reply(texto)
    if not chave:
        return None
    for rotulo, politica in mapa.items():
        if _normalize_reply(rotulo) == chave:
            return politica or None
    return None


def _apply_reply_policy(enrollment: dict, texto: str | None = None) -> None:
    """Pausa, cancela, reseta ou descadastra UM enrollment segundo a sua política.

    PRECEDÊNCIA, do mais específico para o mais geral:

        on_reply_por_botao[resposta normalizada]  →  on_reply do NÓ  →  do GATILHO

    O nível do BOTÃO entrou em 16/09/2026 (§11) e é o único que sabe QUAL resposta
    chegou; os outros dois só sabem que alguma chegou. Sem `texto` (chamador antigo) a
    escada começa no nó, exatamente como antes.

    O nó atual, quando define o seu, vence o gatilho — inclusive para forçar `pause`
    contra um gatilho que pede `cancel`. Sem valor no nó, vale o do nó de gatilho (a
    política da esteira inteira). `cancel` vindo do NÓ segue restrito a nós `send`, como
    sempre foi: `system_cadence` grava `on_reply='cancel'` em nós `send_text` que hoje
    pausam, e honrá-lo agora mudaria campanha existente.

    `reset` (reunião de 10/09/2026, esteira "Em conversa") rebobina a matrícula para o
    primeiro nó em vez de encerrá-la — ver `service.reset_enrollment` para o porquê de
    ela permanecer `active`.

    `optout` grava a blacklist de verdade e encerra — ver `_optout_por_politica`.
    """
    node = enrollment.get("campaign_nodes") or {}
    cfg = node.get("config") or {}
    politica = _politica_do_botao(cfg, texto)
    origem = "botão"
    if politica is None:
        node_on_reply = cfg.get("on_reply") or None
        if node_on_reply is not None:
            politica = node_on_reply
            origem = "nó"
        else:
            politica = _trigger_on_reply(enrollment.get("campaign_id"))
            origem = "gatilho"

    # `optout` é o remédio do botão decorativo: até aqui, clicar em "Parar atendimento"
    # cancelava uma matrícula e nada mais — sem `leads.opt_out`, sem funil Blacklist,
    # sem cancelar follow-up — e a reinscrição das esteiras trazia o lead de volta dias
    # depois. Grava a blacklist ANTES de cancelar: se o Supabase cair no meio, o pior
    # cenário é a matrícula viva com o opt-out registrado (o guardrail de blacklist em
    # `_execute_send_node` ainda segura o envio), e não o contrário.
    if politica == "optout":
        _optout_por_politica(enrollment, texto)
        cancel_enrollment(enrollment["id"])
        logger.info(
            "[CAMPAIGNS] Opt-out + cancelamento do enrollment %s — lead respondeu "
            "(on_reply=optout via %s, texto=%r)",
            enrollment["id"], origem, texto,
        )
        return

    # `reset` rebobina em vez de encerrar (esteira "Em conversa", reunião de 10/09/2026).
    # Fail-safe: sem primeiro nó resolvido, pausa — pausar por engano é recuperável.
    if politica == "reset":
        primeiro = _trigger_first_node(enrollment.get("campaign_id"))
        if primeiro:
            reset_enrollment(enrollment["id"], primeiro)
            logger.info(
                "[CAMPAIGNS] Reset enrollment %s — lead respondeu (on_reply=reset via %s)",
                enrollment["id"], origem,
            )
            return
        logger.warning(
            "[CAMPAIGNS] on_reply=reset em %s sem primeiro nó resolvível — pausando",
            enrollment["id"],
        )

    # `cancel` vindo do `on_reply` do NÓ segue restrito a nós `send`, como sempre foi —
    # a restrição existe para não mudar o comportamento de campanha JÁ GRAVADA
    # (`system_cadence` escreve `on_reply='cancel'` em nós `send_text` que hoje pausam).
    # `on_reply_por_botao` é campo NOVO: nenhuma campanha o tem, não há dado antigo a
    # preservar, e um rótulo declarado à mão é intenção explícita. Por isso `origem !=
    # "nó"` — que para as duas origens antigas ("nó"/"gatilho") é literalmente a mesma
    # expressão de antes.
    cancelar = politica == "cancel" and (origem != "nó" or node.get("type") == "send")
    if cancelar:
        cancel_enrollment(enrollment["id"])
        logger.info(
            "[CAMPAIGNS] Cancelled enrollment %s — lead replied (on_reply=cancel via %s)",
            enrollment["id"], origem,
        )
        return
    pause_enrollment(enrollment["id"])
    logger.info(
        "[CAMPAIGNS] Paused enrollment %s — lead replied (node_type=%s)",
        enrollment["id"], node.get("type"),
    )


# ─── Opt-out determinístico (sem LLM) ────────────────────────────────────────────
#
# Os templates de esteira e o corpus outbound trazem uma SAÍDA DIGNA como QUICK_REPLY —
# é ela que protege o rating do número. A spec §7 afirma que esse botão "já alimenta a
# blacklist"; era falso para o público das esteiras. `leads.opt_out` só era gravado pela
# tool `registrar_optout`, que SÓ o agente LLM chama, e lead de esteira tem
# `ai_enabled=False` por definição (o handoff desliga a IA), num número de vendedor que
# roda `mode='human'`. Nos dois casos o inbound retorna antes do agente: apertar o botão
# cancelava um enrollment e nada mais — sem `opt_out`, sem pipeline Blacklist, sem
# cancelar follow-up. Somado à reinscrição das esteiras, quem disse "não tenho interesse"
# voltava a receber dias depois.
_OPTOUT_REPLY_LABELS: frozenset[str] = frozenset({
    "nao tenho interesse",  # esteiras do vendedor (scripts/create_esteira_templates.py)
    "parar mensagens",      # corpus outbound da Valéria
})

_RE_PUNCT = re.compile(r"[^\w\s]", re.UNICODE)
_RE_WS = re.compile(r"\s+")


def _normalize_reply(text: str | None) -> str:
    """minúsculas, sem acento, sem pontuação, espaços colapsados. Função PURA.

    Mesma receita de `follow_up/scheduler.py::_strip_accents` e
    `agent/tools.py::_normalize_for_dedup`; reescrita aqui (4 linhas) para não acoplar o
    caminho quente do inbound ao grafo de imports daqueles módulos.
    """
    t = unicodedata.normalize("NFKD", (text or "").lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    return _RE_WS.sub(" ", _RE_PUNCT.sub(" ", t)).strip()


def is_optout_reply(text: str | None, *, apos_toque_automatico: bool = False) -> bool:
    """True SÓ quando a mensagem INTEIRA é o rótulo do botão de saída.

    IGUALDADE normalizada, nunca substring — e a diferença é a de um lead quente virar
    blacklist permanente: "não tenho interesse em cápsulas, só em grãos" é interesse.
    Por isso não serve nem `in`, nem o `_keyword_hit` de `automation/triggers.py`, que é
    casamento com fronteira de palavra (ainda substring).

    O parser da Meta achata o clique de QUICK_REPLY em texto (`meta_parser.py`: tipo
    `button` e `interactive.button_reply` viram `type='text'` com o rótulo no corpo),
    então botão e digitação são indistinguíveis aqui — a igualdade é o que garante que
    só a frase exata conte.

    A igualdade é POR MENSAGEM, não pelo texto inteiro (05/10/2026). O buffer do inbound
    junta as mensagens que chegam dentro do debounce com "\\n" (`buffer/manager.py`)
    antes de entregar aqui, então o clique no botão seguido de um "Bom dia" chegava como
    "Parar mensagens\\nBom dia" — e não casava. 4 leads apertaram o botão entre 30/09 e
    02/10 e continuaram matriculados. Cada linha é uma mensagem que o lead mandou
    separada; uma delas ser EXATAMENTE o rótulo é o clique. "não tenho interesse em
    cápsulas" continua sendo interesse, porque a linha inteira não é o rótulo.
    """
    if any(
        _normalize_reply(linha) in _OPTOUT_REPLY_LABELS
        for linha in (text or "").splitlines()
    ):
        return True
    # D5 (05/12/2026): o texto DIGITADO só conta quando quem chama garante o contexto
    # (a última mensagem que o lead recebeu foi um toque automático). Sem a garantia,
    # esta função continua sendo só o botão — é o que protege a conversa com o vendedor.
    return bool(apos_toque_automatico) and is_optout_typed(text)


# ─── Saída por texto DIGITADO (D5, 05/12/2026) ───────────────────────────────────
#
# O 1º toque da cadência nova do João não tem botão (combinado do Rafael com o João em
# 04/12), então "parar" e "não quero" escritos precisam valer. Duas travas, e as duas são
# o que impede frase comercial de tirar lead quente:
#
#   1. LISTA FECHADA comparada com a mensagem INTEIRA (por linha, como o botão), com
#      cortesia tolerada só nas PONTAS. Nunca substring: "não quero o moído, quero em
#      grãos" não casa, porque sobra texto depois de "nao quero".
#   2. CONTEXTO: só vale quando a última mensagem que o lead recebeu foi um toque
#      automático (`ultima_saida_foi_toque_automatico`). "não quero" respondendo a uma
#      pergunta do João é conversa.
#
# "nao", "cancelar" e "remover" ficam FORA de propósito: sozinhos, são resposta a uma
# pergunta ou falam de um pedido.
_OPTOUT_TYPED_PHRASES: frozenset[str] = frozenset({
    "parar", "pare", "para", "pode parar", "parar mensagens", "parar as mensagens",
    "para de mandar mensagem", "para de mandar mensagens", "pare de mandar mensagem",
    "pare de mandar mensagens", "parar de receber", "parar de receber mensagens",
    "sair", "quero sair", "quero parar",
    "nao quero", "nao quero mais", "nao quero receber", "nao quero mais receber",
    "nao quero receber mensagens", "nao quero mais receber mensagens",
    "nao quero mais mensagens", "nao quero mensagens",
    "nao tenho interesse", "nao tenho mais interesse", "sem interesse",
    "nao me mande mais", "nao me mande mais mensagem", "nao me mande mais mensagens",
    "nao mande mais", "nao mande mais mensagem", "nao mande mais mensagens",
    "nao me mande mensagem", "nao me mande mensagens",
    "nao envie mais", "nao envie mais mensagens", "nao me envie mais mensagens",
    "me tira da lista", "me tire da lista", "me remova da lista", "me remove da lista",
})

# Cortesia que pode vir colada na saída. Só é removida das PONTAS da mensagem; no meio
# ela faz parte de uma frase que não é a saída.
_CORTESIA: tuple[tuple[str, ...], ...] = tuple(
    tuple(frase.split()) for frase in (
        "por favor", "por gentileza", "pfv", "pf", "obrigado", "obrigada", "obg", "brigado",
        "muito obrigado", "muito obrigada", "grato", "grata", "ok", "okay", "ola", "oi",
        "bom dia", "boa tarde", "boa noite", "joao", "mas",
    )
)

# Quem mandou a última mensagem que o lead RECEBEU, quando ela é de automação. `seller`
# (vendedor pela tela), `agent`/`valeria_botoes`/`button_flow` (Valéria) ficam de fora:
# a Valéria tem opt-out próprio, e o vendedor é conversa.
_SENT_BY_AUTOMATICO: frozenset[str] = frozenset({"followup", "broadcast", "campaign", "automation"})

DESTINO_PERDIDO = "perdido"
DESTINO_CLIENTE = "cliente"
_MOTIVO_SEM_INTERESSE = "Sem interesse (pediu para não receber mensagens)"
_MOTIVO_PARAR = "Pediu para parar as mensagens"
_ROTULOS_SEM_INTERESSE: frozenset[str] = frozenset({
    "nao tenho interesse", "nao tenho mais interesse", "sem interesse", "nao quero",
    "nao quero mais",
})


def _sem_cortesia(normalizado: str) -> str:
    """Tira saudação e agradecimento das PONTAS de um texto já normalizado. PURA."""
    palavras = normalizado.split()
    mudou = True
    while mudou and palavras:
        mudou = False
        for frase in _CORTESIA:
            n = len(frase)
            if len(palavras) > n and tuple(palavras[:n]) == frase:
                palavras, mudou = palavras[n:], True
            if len(palavras) > n and tuple(palavras[-n:]) == frase:
                palavras, mudou = palavras[:-n], True
    return " ".join(palavras)


def is_optout_typed(text: str | None) -> bool:
    """Alguma LINHA da mensagem é, inteira, um pedido de saída digitado? PURA.

    Igualdade com a lista fechada depois de normalizar e de tirar a cortesia das pontas.
    Quem decide se o contexto permite agir é o chamador (`handle_optout_reply`).
    """
    return any(
        _sem_cortesia(_normalize_reply(linha)) in _OPTOUT_TYPED_PHRASES
        for linha in (text or "").splitlines()
    )


def motivo_da_saida(text: str | None) -> str:
    """O motivo gravado no card: "sem interesse" ou "pediu para parar". PURA."""
    for linha in (text or "").splitlines():
        if _sem_cortesia(_normalize_reply(linha)) in _ROTULOS_SEM_INTERESSE:
            return _MOTIVO_SEM_INTERESSE
    return _MOTIVO_PARAR


def ultima_saida_foi_toque_automatico(lead_id: str | None) -> bool:
    """A última mensagem que o lead RECEBEU saiu de automação? Falha FECHADA (False).

    Não saber o contexto é razão para não tirar ninguém por uma palavra solta: o botão
    continua valendo sem esta consulta.
    """
    if not lead_id:
        return False
    try:
        res = (
            get_supabase().table("messages").select("sent_by, role")
            .eq("lead_id", lead_id).in_("role", ["assistant"])
            .order("created_at", desc=True).limit(1).execute()
        )
        linhas = res.data or []
        return bool(linhas) and (linhas[0].get("sent_by") in _SENT_BY_AUTOMATICO)
    except Exception as exc:
        logger.warning("[OPT-OUT] não li a última mensagem enviada ao lead %s: %s", lead_id, exc)
        return False


def lead_ja_comprou(lead_id: str | None) -> bool:
    """O lead tem alguma venda não cancelada? Na dúvida, True.

    A assimetria é de propósito (E18): fechar como Perdido o card de quem compra é o erro
    caro; deixar aberto o de quem não compra é só um card a mais no quadro.
    """
    if not lead_id:
        return False
    try:
        res = get_supabase().table("sales").select("id, status").eq("lead_id", lead_id).execute()
        return any(
            not str(v.get("status") or "").lower().startswith("cancel") for v in (res.data or [])
        )
    except Exception as exc:
        logger.warning("[OPT-OUT] não li as vendas do lead %s (trato como cliente): %s", lead_id, exc)
        return True


def _aplicar_saida(lead: dict, text: str | None) -> str:
    """O destino de quem pediu para sair (E18, 05/12/2026). Devolve `DESTINO_*`.

    Substitui `leads.service.apply_optout_side_effects` NESTE caminho: aquele manda todo
    card para o funil Blacklist, que por decisão do Rafael fica só para bloqueio manual.
    Aqui:

      · tudo o que é automático é cancelado (matrículas de campanha e follow-ups), para
        cliente e para prospect;
      · quem NUNCA comprou tem os cards levados a Perdido no PRÓPRIO funil, com o motivo;
      · quem já comprou fica onde está — o vendedor segue atendendo.

    O que cala os envios daqui para a frente é `leads.opt_out`, que o chamador já gravou.
    """
    lead_id = lead["id"]
    try:
        from app.campaigns.service import cancel_enrollments_for_lead
        cancel_enrollments_for_lead(lead_id)
    except Exception as exc:
        logger.error("[OPT-OUT] falha ao cancelar matrículas do lead %s: %s", lead_id, exc)
    phone = lead.get("phone") or ""
    if phone:
        try:
            from app.follow_up.service import cancel_followups_by_phone
            cancel_followups_by_phone(phone, reason="optout_botao", preserve_scheduled_return=False)
        except Exception as exc:
            logger.error("[OPT-OUT] falha ao cancelar follow-ups do lead %s: %s", lead_id, exc)
    if lead_ja_comprou(lead_id):
        return DESTINO_CLIENTE
    from app.leads.service import move_lead_deals_to_perdido
    move_lead_deals_to_perdido(lead_id, motivo_da_saida(text), codigo="outro")
    return DESTINO_PERDIDO


def _optout_por_politica(enrollment: dict, texto: str | None) -> None:
    """Política `optout` de uma matrícula → o MESMO opt-out do botão de saída.

    Não é um quarto caminho de blacklist: carrega o lead e chama `_gravar_optout`, o
    corpo que `handle_optout_reply` já usava. O que muda é só o GATILHO da decisão —
    lá é o frozenset de duas frases, aqui é o rótulo declarado no nó.

    FAIL-SOFT, e de propósito sem levantar: quem chama cancela a matrícula em seguida, e
    é esse cancelamento que efetivamente cala a esteira. Opt-out que não gravou é um
    problema; toque que continua saindo depois do "Parar atendimento" é o problema.
    """
    lead_id = enrollment.get("lead_id")
    if not lead_id:
        logger.warning(
            "[OPT-OUT] matrícula %s sem lead_id — política optout ignorada",
            enrollment.get("id"),
        )
        return
    try:
        from app.leads.service import get_lead
        _gravar_optout(get_lead(lead_id), texto, None)
    except Exception as exc:
        logger.error(
            "[OPT-OUT] política optout falhou para o lead %s (matrícula %s): %s",
            lead_id, enrollment.get("id"), exc, exc_info=True,
        )


def handle_optout_reply(
    lead: dict | None, text: str | None, conversation_id: str | None = None,
) -> bool:
    """Grava a marca de blacklist quando o inbound É a saída de opt-out. True se gravou.

    O GATE é `is_optout_reply` — o frozenset de duas frases, que atende quem NÃO está em
    cadência. Quem está tem a política `optout` do nó (§11), que decide pelo rótulo
    declarado e cai no mesmo `_gravar_optout` daqui.
    """
    if is_optout_reply(text):
        return _gravar_optout(lead, text, conversation_id)
    # Texto digitado (D5): a consulta de contexto só é paga quando a frase casa.
    if is_optout_typed(text) and not (lead or {}).get("opt_out") and (
        ultima_saida_foi_toque_automatico((lead or {}).get("id"))
    ):
        return _gravar_optout(lead, text, conversation_id)
    return False


def _gravar_optout(
    lead: dict | None, text: str | None, conversation_id: str | None = None,
) -> bool:
    """O opt-out em si, sem o gate de reconhecimento. True se gravou.

    Escreve os MESMOS campos de `agent/tools.py::registrar_optout` — `leads.opt_out=True`
    + `apply_optout_side_effects` (deals para o pipeline Blacklist + cancelamento dos
    follow-ups pendentes) — para não existirem duas definições de "está na blacklist"
    divergindo. É esse par que `leads/service.py::is_lead_blacklisted` lê.

    NÃO envia mensagem nenhuma: quem pediu para sair não recebe despedida automática
    (e o público daqui está num número humano, onde a IA não fala).

    Marcador próprio no histórico (`[optout_botao]`, não `[registrar_optout]`): o QA
    diário do watchdog conta `[registrar_optout]%` para medir o comportamento do LLM —
    contaminar aquele número com o que o LLM não fez estragaria a métrica.

    Fail-soft em todos os passos: erro aqui não pode derrubar o processamento da mensagem.
    """
    lead = lead or {}
    lead_id = lead.get("id")
    if not lead_id or lead.get("opt_out"):
        return False  # idempotente: quem já está na blacklist não é regravado
    try:
        from app.leads.service import update_lead
        update_lead(lead_id, ai_enabled=False, opt_out=True)
    except Exception as exc:
        logger.error(
            "[OPT-OUT] falha ao gravar opt_out do lead %s: %s", lead_id, exc, exc_info=True,
        )
        return False
    limpo = (text or "").strip()
    destino = None
    try:
        destino = _aplicar_saida(lead, text)
    except Exception as exc:
        logger.error(
            "[OPT-OUT] destino da saída do lead %s falhou (opt_out já gravado): %s",
            lead_id, exc, exc_info=True,
        )
    try:
        from app.leads.service import append_lead_observation, save_message
        _ts = datetime.now(_TZ_BR).strftime("%d/%m/%Y %H:%M")
        if destino == DESTINO_CLIENTE:
            detalhe = "Cliente: o card fica onde está e o vendedor segue atendendo."
        elif destino == DESTINO_PERDIDO:
            detalhe = f"Card fechado como Perdido no próprio funil ({motivo_da_saida(text)})."
        else:
            detalhe = "Card não foi movido (falha ao aplicar o destino)."
        append_lead_observation(
            lead_id,
            f"🚫 [SEM MENSAGENS AUTOMÁTICAS] Registado em {_ts}. "
            f"O lead pediu para sair ({limpo!r}). {detalhe}",
        )
        save_message(
            lead_id, "system",
            f"[optout_botao] lead pediu para sair das mensagens automáticas: {limpo!r}",
            conversation_id=conversation_id,
        )
    except Exception as exc:
        logger.error(
            "[OPT-OUT] registro da saída do lead %s falhou (opt_out já gravado): %s",
            lead_id, exc, exc_info=True,
        )
    logger.info(
        "[OPT-OUT] opt_out=True gravado sem LLM para o lead %s — texto=%r", lead_id, limpo,
    )
    return True
