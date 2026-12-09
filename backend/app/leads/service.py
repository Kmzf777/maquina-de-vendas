import logging
import re
import unicodedata
from datetime import datetime, timezone, timedelta
from typing import Any

from app.conversations.service import render_history_content
from app.db.supabase import get_supabase, run_with_retry
from app.leads.segmento import SEGMENTOS_B2B, normalizar_segmento
from app.utils.receita_venda import receita_da_venda, venda_cancelada

logger = logging.getLogger(__name__)

_PHONE_RE = re.compile(r"[^\d]+")
_TZ_BR = timezone(timedelta(hours=-3))

# BSUID (Business-Scoped User ID): two ASCII letters + '.' + alphanumerics,
# e.g. "US.13491208655302741918". Phones are digits-only, so the letter+dot
# prefix disambiguates them. Optional "ENT." segment = parent BSUID (also matches).
_BSUID_RE = re.compile(r"^[A-Za-z]{2}\.(?:ENT\.)?[A-Za-z0-9]+$")


def is_bsuid(value: str | None) -> bool:
    """True if the value is a WhatsApp Business-Scoped User ID (not a phone number)."""
    if not value:
        return False
    return bool(_BSUID_RE.match(value.strip()))

# Autor fixo das observações geradas automaticamente ao disparar um template.
# Aparece como rótulo na timeline do card de CRM (lead_notes).
DISPATCH_NOTE_AUTHOR = "sistema-disparo"


def normalize_phone(phone: str | None) -> str:
    """Normalize to E.164 without '+'. Injects the Brazilian 9th digit when missing.

    If `phone` is a WhatsApp BSUID (e.g. "US.13491208655302741918"), it is returned
    unchanged — BSUIDs are not phone numbers and must not be stripped of their letters.
    """
    if not phone:
        return ""
    if is_bsuid(phone):
        return phone.strip()
    if phone.startswith("whatsapp:"):
        phone = phone[len("whatsapp:"):]
    digits = _PHONE_RE.sub("", phone)
    # Detect and fix doubled phone (e.g., "1198115400211981154002" → "11981154002")
    if len(digits) > 15 and len(digits) % 2 == 0:
        half = len(digits) // 2
        if digits[:half] == digits[half:]:
            logger.warning(
                "normalize_phone: doubled phone detected and fixed: %s → %s",
                digits, digits[:half],
            )
            digits = digits[:half]
    # Brazilian mobiles stored without 9th digit: 55 + 2-digit DDD + 8 digits = 12 total
    if len(digits) == 12 and digits.startswith("55"):
        digits = digits[:4] + "9" + digits[4:]
    return digits


# Caractere que denuncia "handle"/username em vez de nome real (dígito ou underscore).
# Ex.: "Brunor_barista", "cassianofonseca15" — usar como nome próprio soa robótico
# ("Falo com Brunor_barista neste número?"). Nesses casos preferimos "sem nome".
_HANDLE_CHAR_RE = re.compile(r"[0-9_]")
# Lixo de importação/CRM que não pode ir pro WhatsApp do cliente como nome
# (ex.: "João - Import - Leads Frios"). Marcadores: separador " - " e palavras de import.
_IMPORT_GARBAGE_RE = re.compile(
    r"(\s-\s|\bimport\b|leads?\s+frios?|lead\s+frio|sem\s+nome|desconhecid)",
    re.IGNORECASE,
)

# Task C-4 (higiene de nome): widgets de chat de LP e o push_name do WhatsApp às vezes
# entregam uma SAUDACAO no campo nome ("Olá, boa tarde", "Boa tarde.... Luiz", "Boa
# tarde."). Sem tratamento, isso vaza pro CRM e cascateia pros templates — casos reais
# 01-02/07: o disparo de LP saudou "olá Olá," e o resgate do João abriu "Olá, Olá,!"
# porque `lead_name.split()[0]` pegou a palavra da saudacao como se fosse o nome.
# Case/acento-insensitivo na DETECCAO (ex.: "OLÁ"/"ola" casam); o RESTANTE devolvido
# preserva a grafia original (nao forca title-case) — "josé" continua "josé".
_GREETING_WORD_RE = re.compile(
    # Acentos listados em ambas as caixas explicitamente (nao confia so no re.IGNORECASE
    # para casefold de acentuados) — "á"/"Á" e "í"/"Í" cobertos sem depender de tabela
    # Unicode implicita.
    r"^(?:ol[aáAÁ]|oi|bom\s+dia|boa\s+tarde|boa\s+noite|tudo\s+bem|e\s+a[iíIÍ])\b",
    re.IGNORECASE,
)
# Pontuacao/reticencias que tipicamente separam a saudacao do resto do texto
# ("Boa tarde.... Luiz", "Olá, boa tarde"): virgula, ponto, reticencias (".", "..." e o
# caractere unico "…"), exclamacao, interrogacao, ponto-e-virgula, dois-pontos, hifen e
# espacos em geral.
_LEADING_NOISE_RE = re.compile(r"^[\s,.…!?;:\-]+")

# Prefixo de APRESENTACAO ("meu nome é Ricardo", "me chamo Ana", "sou o Carlos") — o lead
# digita a frase inteira no campo nome e sem tratamento o `.split()[0]` do broadcast/LP
# pega "meu"/"me"/"sou" como se fosse o nome ("olá meu" — auditoria 15/07). Removido do
# INICIO junto com a saudacao, no mesmo laço iterativo (cobre "Olá, meu nome é Ricardo").
# Case-insensitivo (re.IGNORECASE cobre o casefold de "É"/"é"); o RESTANTE preserva a
# grafia/caixa original. Cada alternativa consome pelo menos um separador (\s+/hifen) para
# nao truncar nomes que apenas COMEÇAM parecido ("Souza", "Eduardo", "Meurer").
_PRESENTATION_PREFIX_RE = re.compile(
    r"^(?:"
    r"meu\s+nome\s+(?:é|eh|e)\s+"        # "meu nome é/eh/e Ricardo"
    r"|meu\s+nome\s+"                     # "meu nome Ricardo" (sem verbo)
    r"|me\s+chamo\s+"                     # "me chamo Ana"
    r"|chamo-me\s+"                       # "chamo-me Ana"
    r"|eu\s+sou\s+(?:o\s+|a\s+)?"         # "eu sou / eu sou o / eu sou a"
    r"|sou\s+(?:o|a|eu)\s+"               # "sou o / sou a / sou eu"
    r"|aqui\s+(?:é|eh|e)\s+(?:o|a)\s+"    # "aqui é o / aqui é a"
    r"|pode\s+me\s+chamar\s+de\s+"        # "pode me chamar de"
    r"|pode\s+chamar\s+de\s+"             # "pode chamar de"
    r")",
    re.IGNORECASE,
)


def strip_greeting_prefix(name: str | None) -> str | None:
    """Remove um prefixo de saudação e/ou de APRESENTAÇÃO (e a pontuação/reticências que o
    acompanha) do início de `name`, de forma ITERATIVA — cobre saudações compostas ("Olá,
    boa tarde" remove "Olá" e depois "boa tarde") e apresentações após saudação ("Olá, meu
    nome é Ricardo" remove "Olá," e depois "meu nome é " -> "Ricardo").

    Retorna o restante — preservando a grafia/caixa original (não força title-case) —
    ou None se sobrar vazio, ou seja, se `name` era SÓ saudação/apresentação.

    Casos reais: "Boa tarde.... Luiz" -> "Luiz" (recupera o nome real colado após a
    saudação); "Olá, boa tarde" -> None; "Boa tarde." -> None; "Maycon" -> "Maycon"
    (intocado); "meu nome é Ricardo" -> "Ricardo" (auditoria 15/07 — o "olá meu"). O
    RESTANTE ainda passa pelas checagens de `sanitize_display_name` (ex.: "meu nome é sim"
    -> "sim" -> cai em _CONVERSATIONAL_NON_NAMES -> None).
    """
    if not name:
        return None
    remainder = name.strip()
    while True:
        remainder = _LEADING_NOISE_RE.sub("", remainder)
        match = _GREETING_WORD_RE.match(remainder)
        if match:
            remainder = remainder[match.end():]
            continue
        match = _PRESENTATION_PREFIX_RE.match(remainder)
        if match:
            remainder = remainder[match.end():]
            continue
        break
    remainder = remainder.strip()
    return remainder or None


# Apelidos afetivos genéricos usados como pushname do WhatsApp (QA 10/07 — lead
# "querido" virou "boa, querido" numa bolha da Valéria em conversa B2B). Match EXATO
# do nome inteiro normalizado (minúsculas, sem acento) — nunca substring, para não
# derrubar nomes legítimos ("Amora", "Vidal", "Vida Nova Cafés").
_PUSHNAME_ENDEARMENTS = frozenset({
    "querido", "querida", "amor", "meu amor", "mozao", "bebe",
    "vida", "eu", "eu mesmo", "eu mesma",
})

# Respostas conversacionais que chegam como "nome" (forense 11/07 — lead cadastrado
# como "Sim" pelo formulário da LP virou vocativo "olá Sim" na Valéria). Mesmo
# regime do _PUSHNAME_ENDEARMENTS: match EXATO do nome inteiro normalizado, nunca
# substring — "Simone", "Simão", "Okada", "Testolini" e "Sim Silva" passam.
_CONVERSATIONAL_NON_NAMES = frozenset({
    "sim", "nao", "ok", "okay", "okey", "blz", "beleza",
    "teste", "test", "testando",
    "quero", "quero sim", "sim quero", "nao sei", "sei nao",
    "obrigado", "obrigada", "valeu", "oi",
    "cliente", "lead", "contato", "whatsapp", "nome", "meu nome",
})


def _normalize_name_for_blocklist(text: str) -> str:
    nfd = unicodedata.normalize("NFD", text.lower().strip())
    return "".join(c for c in nfd if unicodedata.category(c) != "Mn")


# Pushname de EMPRESA usado como vocativo soa robótico ("fechado, Empório Da Canastra" —
# varredura 12/07). Match por PALAVRA INTEIRA no nome normalizado: qualquer um destes
# tokens torna o nome um nome de NEGÓCIO → cai em "sem nome" e a Valéria pergunta o nome
# da pessoa (o negócio em si ela descobre e registra na conversa). Deliberadamente sem
# termos que colidam com nome próprio.
_BUSINESS_NAME_TOKENS = frozenset({
    "emporio", "distribuidora", "cafeteria", "torrefacao", "comercio", "comercial",
    "ltda", "cafe", "cafes", "restaurante", "padaria", "mercearia", "mercado",
    "atacado", "atacadista", "loja", "alimentos", "industria", "supermercado",
})


def _looks_like_business_name(normalized: str) -> bool:
    """True se o nome normalizado contém uma palavra inteira de negócio."""
    return any(w in _BUSINESS_NAME_TOKENS for w in normalized.split())


def sanitize_display_name(name: str | None) -> str | None:
    """Retorna o nome se parecer um nome real; None se parecer saudação, handle/username,
    apelido de pushname ou lixo de import.

    None faz o fluxo cair naturalmente em "sem nome" (a Valéria não usa nome nenhum em vez de
    chamar o lead por um handle -- ela não pergunta mais pelo nome; o template do disparo usa "você").
    Conservador: só descarta
    com sinal claro — saudação pura (ex.: "Olá, boa tarde"), handle (dígito/underscore),
    apelido afetivo genérico de pushname ("querido") ou marcador de lixo de importação/CRM
    — pra não derrubar nomes legítimos como "João Silva".

    Task C-4: o strip de saudação roda ANTES das checagens de handle/import, e sobre o
    RESULTADO do strip — assim "Boa tarde.... Luiz" vira "Luiz" antes de ser validado (e
    passa), em vez de vazar a saudação inteira como se fosse o nome do lead.
    """
    if not name:
        return None
    n = name.strip()
    if not n:
        return None
    n = strip_greeting_prefix(n)
    if not n:
        return None
    if _HANDLE_CHAR_RE.search(n):
        return None
    if _IMPORT_GARBAGE_RE.search(n):
        return None
    normalized = _normalize_name_for_blocklist(n)
    if normalized in _PUSHNAME_ENDEARMENTS:
        return None
    if normalized in _CONVERSATIONAL_NON_NAMES:
        return None
    if _looks_like_business_name(normalized):
        return None
    return n


# Estágios de deal que indicam relacionamento ativo (em tratativa humana). 'novo' é o
# estado default da massa e fica DE FORA de propósito.
_ACTIVE_DEAL_STAGES: tuple[str, ...] = ("ja_chamado",)
# Estágios de deal que indicam negócio fechado positivamente (closed-won) no CRM.
_WON_DEAL_STAGES: tuple[str, ...] = ("fechado_ganho",)
# Estágios de perda — usados para EXCLUIR da heurística de closed-won por closed_at.
_LOST_DEAL_STAGES: tuple[str, ...] = ("perdido", "fechado_perdido")


def _won_stage_ids(sb) -> list[str]:
    """IDs dos `pipeline_stages` de ganho (key='fechado_ganho'), em todos os pipelines.

    A key é o contrato estável do estágio; o label é editável pelo operador e o
    `deals.stage` legado está morto. Sem cache: a lista é minúscula e um cache aqui
    envelheceria justamente quando um pipeline novo fosse criado.
    """
    res = sb.table("pipeline_stages").select("id").eq("key", "fechado_ganho").execute()
    if not isinstance(res.data, list):
        return []
    return [row["id"] for row in res.data if row.get("id")]


def lead_is_customer(lead_id: str) -> bool:
    """True se o lead é CLIENTE CONSOLIDADO — venda registrada ou negócio ganho.

    Sinal ESTREITO e atemporal, separado de propósito do "falou com um humano
    recentemente" (`lead_recently_engaged`). É a trava dura do disparo frio: cliente
    não recebe prospecção fria nem que o último contato tenha sido há um ano
    (casos Nayara e Kadi Guth). Fail-open=False.

    NÃO inclui `ja_chamado`: tratativa humana em aberto é sinal de CONTATO, não de
    venda — quem decide sobre esse lead é a janela temporal do chamador.
    """
    if not lead_id:
        return False
    try:
        sb = get_supabase()
        # NB: checagens usam "lista não-vazia" (PostgREST sempre devolve list) em vez
        # de truthiness cru — um client mockado/anômalo nunca deve virar positivo.
        # (1) Venda registrada na tabela `sales` = cliente definitivo (sinal mais forte).
        # D7 (1e6381fe): venda cancelada não faz do lead um cliente. Sem `limit`, para
        # uma cancelada não ocupar a única linha lida.
        sale = sb.table("sales").select("id, freight, status").eq("lead_id", lead_id).execute()
        if isinstance(sale.data, list) and any(not venda_cancelada(s) for s in sale.data):
            return True
        # (2) Deal em estágio de GANHO. A verdade do estágio é `deals.stage_id` ->
        # `pipeline_stages.key`; a coluna legada `deals.stage` está CONGELADA (auditoria
        # 13/07: zero linhas no banco inteiro com stage='fechado_ganho', e deals do
        # estágio real "Perdido" carregam stage='novo'/'ja_chamado'). Ler a coluna legada
        # aqui é o que fazia a heurística de closed_at classificar deal perdido como
        # cliente — e um dia deixaria passar um cliente de verdade.
        won_stage_ids = _won_stage_ids(sb)
        if won_stage_ids:
            won = (
                sb.table("deals").select("id")
                .eq("lead_id", lead_id)
                .in_("stage_id", won_stage_ids)
                .limit(1).execute()
            )
            if isinstance(won.data, list) and won.data:
                return True
        return False
    except Exception as exc:
        logger.warning("leads.service: lead_is_customer falhou p/ %s: %s", lead_id, exc)
        return False


def lead_has_active_relationship(lead_id: str) -> bool:
    """True se o lead já é cliente / está em tratativa humana.

    Sinal LARGO = cliente consolidado OU tratativa humana em aberto (`ja_chamado`) OU
    contato humano nos últimos 90 dias. Usado pelo guardrail de descarte em
    `agent/tools.py` (caso Kadi Guth), que precisa da rede mais ampla: descartar um
    lead como "perdido" é pior do que deixar de descartar.

    O worker de broadcast NÃO usa este sinal — ele compõe `lead_is_customer` (trava
    absoluta) com uma janela temporal curta, porque lá o custo é o inverso: reter um
    lead frio de mais é perder receita. Fail-open=False.
    """
    if not lead_id:
        return False
    try:
        if lead_is_customer(lead_id):
            return True
        sb = get_supabase()
        # Deal em tratativa humana em aberto (ja_chamado) — não é venda, mas para o
        # descarte conta como relacionamento vivo.
        deal = (
            sb.table("deals").select("id")
            .eq("lead_id", lead_id)
            .in_("stage", list(_ACTIVE_DEAL_STAGES))
            .limit(1).execute()
        )
        if isinstance(deal.data, list) and deal.data:
            return True
        # Heurística legada de closed-won por `closed_at` sobre a coluna `stage`. Ela é
        # IMPRECISA (a coluna está congelada — ver `lead_is_customer`) e por isso NÃO
        # entra na trava do disparo frio. Aqui ela fica de propósito: no descarte, errar
        # para o lado de "tem relacionamento" só impede um lead de ser marcado perdido,
        # o que é barato; o erro caro é o inverso (caso Kadi Guth).
        closed_won = (
            sb.table("deals").select("id")
            .eq("lead_id", lead_id)
            .filter("stage", "not.in", f"({','.join(_LOST_DEAL_STAGES)})")
            .filter("closed_at", "not.is", "null")
            .limit(1).execute()
        )
        if isinstance(closed_won.data, list) and closed_won.data:
            return True
        # Contato humano recente (mensagens de seller <90d) — caso Nayara 08/07:
        # compra em maio nunca virou `sales` nem deal fechado, mas as MENSAGENS do
        # vendedor estavam lá; ela entrou na lista fria e levou template 3x em 13 dias.
        return lead_recently_engaged(lead_id)
    except Exception as exc:
        logger.warning("leads.service: lead_has_active_relationship falhou p/ %s: %s", lead_id, exc)
        return False


# Janela padrão do sinal "contato humano recente" (dias). Um lead com conversa de
# vendedor dentro desta janela NÃO é frio, mesmo sem venda/deal registrado.
_RECENT_ENGAGEMENT_DAYS = 90


def lead_recently_engaged(
    lead_id: str, days: int = _RECENT_ENGAGEMENT_DAYS, hours: int | None = None,
) -> bool:
    """True se um vendedor humano trocou mensagem com o lead na janela informada.

    Sinal complementar ao `lead_has_active_relationship`: cobre o cliente real cuja
    compra nunca virou `sales`/deal fechado no CRM (caso Nayara, 08/07/2026).

    `hours` tem precedência sobre `days` quando informado — o disparo frio usa uma
    janela curta (horas) para distinguir "em conversa AGORA" de "trabalhado no mês
    passado", enquanto o descarte segue na janela larga de 90 dias.
    Fail-open=False: erro de checagem nunca bloqueia o fluxo.
    """
    if not lead_id:
        return False
    try:
        sb = get_supabase()
        delta = timedelta(hours=hours) if hours is not None else timedelta(days=days)
        cutoff = (datetime.now(timezone.utc) - delta).isoformat()
        res = (
            sb.table("messages").select("id")
            .eq("lead_id", lead_id)
            .eq("sent_by", "seller")
            # Mensagem que a Meta não entregou não é contato (H93, 09/12/2026); o nulo das
            # mensagens antigas (sem status de entrega) continua contando.
            .or_("delivery_status.is.null,delivery_status.not.in.(failed,undelivered)")
            .gte("created_at", cutoff)
            .limit(1).execute()
        )
        return isinstance(res.data, list) and bool(res.data)
    except Exception as exc:
        logger.warning("leads.service: lead_recently_engaged falhou p/ %s: %s", lead_id, exc)
        return False


def is_lead_blacklisted(lead_id: str) -> bool:
    """True se o lead está na BLACKLIST e NÃO pode receber disparo outbound ativo.

    Critério (hard opt-out — proibição definitiva de contato):
      - leads.opt_out IS TRUE  (canônico — setado por registrar_optout), OU
      - o lead tem QUALQUER deal no pipeline Blacklist (BLACKLIST_PIPELINE_ID) — cobre o
        caso de lead movido para a Blacklist sem o flag opt_out (defesa em profundidade).

    NÃO inclui stage='perdido' (SOFT rejection — registrar_sem_interesse_atual mantém
    opt_out=False e o lead é reativável; excluí-lo aqui quebraria campanhas de reativação).

    Fail-open=False: erro de checagem retorna False (não bloqueia o disparo por causa da
    checagem), espelhando lead_has_active_relationship. A proteção real vem das DUAS camadas
    (filtro na criação + guardrail no envio), não de fail-closed.
    """
    if not lead_id:
        return False
    try:
        sb = get_supabase()
        lead = sb.table("leads").select("opt_out").eq("id", lead_id).limit(1).execute()
        if lead.data and lead.data[0].get("opt_out"):
            return True
        deal = (
            sb.table("deals").select("id")
            .eq("lead_id", lead_id)
            .eq("pipeline_id", BLACKLIST_PIPELINE_ID)
            .limit(1).execute()
        )
        return bool(deal.data)
    except Exception as exc:
        logger.warning("leads.service: is_lead_blacklisted falhou p/ %s: %s", lead_id, exc)
        return False


# Colunas de atribuição/rastreio persistíveis na criação do lead. Whitelist defensiva:
# só estas chaves de `tracking` são gravadas, evitando injeção de colunas arbitrárias.
TRACKING_COLUMNS: tuple[str, ...] = (
    "ctwa_clid",     # Click-to-WhatsApp (anúncio → WhatsApp)
    "meta_ad_id",    # ID do anúncio CTWA (referral.source_id) — liga o lead à campanha Meta
    "fbclid",        # Facebook click id (anúncio → site/LP)
    "gclid",         # Google click id (anúncio → site/LP)
    "gbraid",        # Google click id de iOS (app → web)
    "wbraid",        # Google click id de iOS (web → web)
    "utm_source",
    "utm_medium",
    "utm_campaign",
)

# utm_medium que caracteriza tráfego PAGO. Fora desta lista (mas com sinal de UTM) => orgânico.
_PAID_MEDIUMS: frozenset[str] = frozenset({
    "cpc", "ppc", "pmax", "performance_max", "paid", "paid_social", "paidsocial",
    "paid_search", "display", "cpm",
})

# utm_source INEQUÍVOCOS de anúncio pago (a gestora tagueia a Meta como 'metaads'). NÃO
# incluir 'instagram'/'facebook' crus (usados no orgânico, ex.: link da bio) nem 'google'
# cru (pode ser SEO): para o Google o meio pago (cpc/pmax) já resolve.
_PAID_SOURCES: frozenset[str] = frozenset(
    {"metaads", "meta_ads", "meta-ads", "facebook_ads", "facebookads", "fb_ads"}
)


def derive_traffic_type(tracking: dict[str, Any] | None) -> str | None:
    """Classifica a origem do lead a partir do bag de rastreio.

    'paid'    se houver click-id (gclid/gbraid/wbraid/fbclid/ctwa_clid) OU utm_medium pago;
    'organic' se houver qualquer sinal de UTM (source/medium/campaign) sem ser pago;
    None      se não houver sinal algum (não classifica — evita rotular leads sem origem).
    """
    if not tracking:
        return None

    def _v(key: str) -> str:
        val = tracking.get(key)
        return val.strip().lower() if isinstance(val, str) else ("" if val is None else str(val).lower())

    if _v("gclid") or _v("gbraid") or _v("wbraid") or _v("fbclid") or _v("ctwa_clid"):
        return "paid"
    if _v("utm_source") in _PAID_SOURCES:
        return "paid"
    medium = _v("utm_medium")
    if medium in _PAID_MEDIUMS:
        return "paid"
    if _v("utm_source") or medium or _v("utm_campaign"):
        return "organic"
    return None


def get_or_create_lead(
    phone: str,
    name: str | None = None,
    channel: str | None = None,
    ctwa_clid: str | None = None,
    tracking: dict[str, Any] | None = None,
    bsuid: str | None = None,
    origem_cadastro: str | None = None,
) -> dict[str, Any]:
    """Acha ou cria o lead pelo telefone (ou BSUID).

    `origem_cadastro` (b67f1c6b) só entra no lead NOVO: quem cria um lead que não chegou
    sozinho pelo WhatsApp/LP (ex.: alvo de disparo outbound → 'manual') informa a origem.
    Omitido = default da coluna, 'inbound' (webhook Meta, buffer, LP).
    """
    sb = get_supabase()
    # Não persistir handle/username (ex.: push_name "Brunor_barista") como nome do lead.
    name = sanitize_display_name(name)

    # BSUID identity path: phone omitted (username adopter). Look up by BSUID; create a
    # phone-less lead keyed by BSUID if none exists. Phone is merged later by
    # resolve_lead_identity when it reappears.
    incoming_bsuid = bsuid if is_bsuid(bsuid) else (phone if is_bsuid(phone) else None)
    if incoming_bsuid and (not phone or is_bsuid(phone)):
        existing = sb.table("leads").select("*").eq("bsuid", incoming_bsuid).limit(1).execute()
        if existing.data:
            lead = existing.data[0]
            if name and not lead.get("name"):
                try:
                    sb.table("leads").update({"name": name}).eq("id", lead["id"]).execute()
                    lead = {**lead, "name": name}
                except Exception as exc:
                    logger.warning("leads.service: failed to backfill name for bsuid lead %s: %s", lead["id"], exc)
            return lead
        insert = {"phone": "", "bsuid": incoming_bsuid}
        if name:
            insert["name"] = name
        if channel:
            insert["channel"] = channel
        if ctwa_clid:
            insert["ctwa_clid"] = ctwa_clid
        if origem_cadastro:
            insert["origem_cadastro"] = origem_cadastro
        created = sb.table("leads").insert(insert).execute()
        return created.data[0]

    normalized = normalize_phone(phone)

    # Digits-only form without 9th digit injection — matches legacy DB rows stored before normalization
    digits_only = _PHONE_RE.sub("", phone[len("whatsapp:"):] if phone.startswith("whatsapp:") else phone)

    # Look up by normalized phone first. Fallback to digits-only to catch legacy rows.
    result = sb.table("leads").select("*").eq("phone", normalized).execute()
    if result.data:
        lead = result.data[0]
        # Backfill name from WhatsApp push_name if the lead has none yet.
        if name and not lead.get("name"):
            try:
                sb.table("leads").update({"name": name}).eq("id", lead["id"]).execute()
                lead = {**lead, "name": name}
            except Exception as exc:
                logger.warning("leads.service: failed to backfill name for lead %s: %s", lead["id"], exc)
        return lead

    if digits_only != normalized:
        legacy = sb.table("leads").select("*").eq("phone", digits_only).execute()
        if legacy.data:
            # Backfill: rewrite legacy row to the normalized phone so future lookups match.
            row = dict(legacy.data[0])
            try:
                update_fields: dict[str, Any] = {"phone": normalized}
                if name and not row.get("name"):
                    update_fields["name"] = name
                sb.table("leads").update(update_fields).eq("id", row["id"]).execute()
                row["phone"] = normalized
                if "name" in update_fields:
                    row["name"] = name
            except Exception as exc:
                logger.warning(
                    "leads.service: failed to backfill phone normalization for lead %s: %s",
                    row.get("id"), exc,
                )
            return row

    # Reverse 9th-digit lookup: incoming phone is 13 digits (with 9), but DB has
    # the old 12-digit format (without the 9th digit).  This happens when leads are
    # imported directly with legacy numbers and then reply after a broadcast — Meta
    # always returns the full 13-digit number in the from_number field.
    if len(normalized) == 13 and normalized.startswith("55") and normalized[4] == "9":
        twelve_digit = normalized[:4] + normalized[5:]
        legacy12 = sb.table("leads").select("*").eq("phone", twelve_digit).execute()
        if legacy12.data:
            row = dict(legacy12.data[0])
            try:
                update_fields = {"phone": normalized}
                if name and not row.get("name"):
                    update_fields["name"] = name
                sb.table("leads").update(update_fields).eq("id", row["id"]).execute()
                row["phone"] = normalized
                if "name" in update_fields:
                    row["name"] = name
                logger.info(
                    "leads.service: backfilled phone (12→13 digit) for lead %s: %s → %s",
                    row.get("id"), twelve_digit, normalized,
                )
            except Exception as exc:
                logger.warning(
                    "leads.service: failed to backfill phone (12→13 digit) for lead %s: %s",
                    row.get("id"), exc,
                )
            return row

    # No-country-code lookup (11 digits): lead was imported as DDD + 9 + 8 digits without "55".
    # Meta always returns the full 13-digit E.164 number, so this bridges the gap.
    if len(normalized) == 13 and normalized.startswith("55"):
        eleven_digit = normalized[2:]  # strip "55" prefix
        legacy11 = sb.table("leads").select("*").eq("phone", eleven_digit).execute()
        if legacy11.data:
            row = dict(legacy11.data[0])
            try:
                update_fields: dict[str, Any] = {"phone": normalized}
                if name and not row.get("name"):
                    update_fields["name"] = name
                sb.table("leads").update(update_fields).eq("id", row["id"]).execute()
                row["phone"] = normalized
                if "name" in update_fields:
                    row["name"] = name
                logger.info(
                    "leads.service: backfilled phone (11→13 digit) for lead %s: %s → %s",
                    row.get("id"), eleven_digit, normalized,
                )
            except Exception as exc:
                logger.warning(
                    "leads.service: failed to backfill phone (11→13 digit) for lead %s: %s",
                    row.get("id"), exc,
                )
            return row

    # No-country-code + no-9th-digit lookup (10 digits): lead stored as DDD + 8 digits only.
    if len(normalized) == 13 and normalized.startswith("55") and normalized[4] == "9":
        ten_digit = normalized[2:4] + normalized[5:]  # DDD + 8 digits, no country code, no 9
        legacy10 = sb.table("leads").select("*").eq("phone", ten_digit).execute()
        if legacy10.data:
            row = dict(legacy10.data[0])
            try:
                update_fields = {"phone": normalized}
                if name and not row.get("name"):
                    update_fields["name"] = name
                sb.table("leads").update(update_fields).eq("id", row["id"]).execute()
                row["phone"] = normalized
                if "name" in update_fields:
                    row["name"] = name
                logger.info(
                    "leads.service: backfilled phone (10→13 digit) for lead %s: %s → %s",
                    row.get("id"), ten_digit, normalized,
                )
            except Exception as exc:
                logger.warning(
                    "leads.service: failed to backfill phone (10→13 digit) for lead %s: %s",
                    row.get("id"), exc,
                )
            return row

    new_lead: dict[str, Any] = {"phone": normalized, "stage": "pending", "status": "imported", "ai_enabled": True}
    if name:
        new_lead["name"] = name
    if channel:
        new_lead["channel"] = channel
    # Atribuição (first-touch): captura os identificadores de campanha na criação do lead.
    # `ctwa_clid` explícito (caminho WhatsApp) + bag `tracking` (caminho LP/site). Só chaves
    # da whitelist TRACKING_COLUMNS são gravadas; valores vazios/None são ignorados.
    merged_tracking: dict[str, Any] = {**(tracking or {})}
    if ctwa_clid:
        merged_tracking["ctwa_clid"] = ctwa_clid
    for col in TRACKING_COLUMNS:
        val = merged_tracking.get(col)
        if val:
            new_lead[col] = val
    traffic_type = derive_traffic_type(merged_tracking)
    if traffic_type:
        new_lead["traffic_type"] = traffic_type
    if is_bsuid(bsuid):
        new_lead["bsuid"] = bsuid
    if origem_cadastro:
        new_lead["origem_cadastro"] = origem_cadastro
    result = sb.table("leads").insert(new_lead).execute()
    return result.data[0]


def update_lead(lead_id: str, **fields) -> dict[str, Any]:
    # Retry de transporte (GOAWAY sob rajada de disparo perdia o write silenciosamente).
    # A lambda refaz o request inteiro a cada tentativa; erro de aplicação propaga sem retry.
    result = run_with_retry(
        lambda: get_supabase().table("leads").update(fields).eq("id", lead_id).execute(),
        label="update_lead",
    )
    return result.data[0]


def persist_lead_tracking(lead: dict[str, Any], tracking: dict[str, Any] | None) -> None:
    """Last-touch: atualiza os campos de rastreio do lead existente com novos valores.

    Só grava chaves da whitelist TRACKING_COLUMNS cujo valor é não-vazio E difere do
    armazenado — assim um novo clique (utm/gclid/fbclid) sobrescreve o anterior, mas um
    payload SEM rastreio (campos vazios) NUNCA apaga uma atribuição já capturada.
    Fail-soft: nunca levanta (rastreio não pode quebrar o cadastro do lead).
    """
    if not lead or not tracking:
        return
    updates: dict[str, Any] = {}
    for col in TRACKING_COLUMNS:
        val = tracking.get(col)
        if isinstance(val, str):
            val = val.strip()
        if val and lead.get(col) != val:
            updates[col] = val
    tt = derive_traffic_type(tracking)
    if tt and lead.get("traffic_type") != tt:
        updates["traffic_type"] = tt
    if not updates:
        return
    try:
        update_lead(lead["id"], **updates)
    except Exception as exc:
        logger.warning("persist_lead_tracking: falha ao gravar rastreio para lead %s: %s", lead.get("id"), exc)


def has_wa_id_provenance(lead: dict[str, Any] | None) -> bool:
    """True se o `wa_id` do lead tem PROCEDÊNCIA confirmada — veio de um `from` real de
    inbound ou do `contacts[0].wa_id` devolvido pela Meta no envio.

    Um `from` real de inbound sempre carimba `last_customer_message_at` junto do `wa_id`
    (ver meta_router: captura o wa_id e atualiza a janela de 24h no mesmo evento), então
    qualquer um dos dois marcadores comprova procedência. `wa_id_confirmed_at` é o marcador
    explícito setado também pela captura pós-envio (aprendizado do endereço canônico).
    """
    if not lead:
        return False
    return bool(lead.get("wa_id_confirmed_at")) or bool(lead.get("last_customer_message_at"))


def resolve_send_target(
    lead: dict[str, Any] | None,
    fallback: str | None = None,
    *,
    require_inbound_provenance: bool = False,
) -> str:
    """Endereço WhatsApp ENTREGÁVEL do lead para envio.

    O `wa_id` (o `from` real que a Meta entregou no inbound, ou o endereço canônico
    devolvido no envio) é o destino preferido: alguns números BR estão registrados SEM o
    9º dígito, e enviar para o `phone` normalizado (que injeta o 9) faz a Meta ACEITAR
    (HTTP 200) mas FALHAR a entrega com 131026.

    PORÉM, um `wa_id` sem procedência (ex.: plantado por harness de simulação, ou obsoleto)
    é uma armadilha: a Meta o aceita e descarta silenciosamente. Por isso, quando
    `require_inbound_provenance=True` (uso no DISPARO FRIO, onde o lead pode nunca ter
    interagido), o `wa_id` só é usado se `has_wa_id_provenance` — caso contrário roteamos
    para o `phone` de 13 dígitos em E.164 (com o 9), que é a forma canônica que a Meta
    espera de um número frio. O caminho QUENTE (default) mantém o comportamento anterior:
    confia no `wa_id` presente, pois um lead que já respondeu tem procedência de qualquer
    forma. Ordem de fallback: phone → bsuid (username adopters) → fallback.
    Ver migrations 20260616_leads_wa_id.sql, 20260706_wa_id_provenance_and_retry.sql.
    """
    if lead:
        wa_id = lead.get("wa_id")
        if wa_id and (not require_inbound_provenance or has_wa_id_provenance(lead)):
            return wa_id
        target = lead.get("phone") or lead.get("bsuid")
        if target:
            return target
    return fallback or ""


def resolve_lead_identity(phone: str | None, bsuid: str | None, name: str | None = None) -> dict[str, Any]:
    """Resolve (and reconcile) a lead from a phone and/or BSUID.

    - Phone present -> normal phone lookup/create; stamp the BSUID onto the lead.
    - Phone absent  -> BSUID lookup/create.
    - Merge: if a phone-lead exists and a separate BSUID-only lead also exists, prefer
      the phone-lead, stamp the BSUID onto it, and log the duplicate for manual review
      (never auto-delete a real lead).
    """
    sb = get_supabase()
    real_phone = phone if (phone and not is_bsuid(phone)) else None
    real_bsuid = bsuid if is_bsuid(bsuid) else (phone if is_bsuid(phone) else None)

    if real_phone:
        lead = get_or_create_lead(real_phone, name=name)
        if real_bsuid and lead.get("bsuid") != real_bsuid:
            try:
                dup = sb.table("leads").select("id").eq("bsuid", real_bsuid).neq("id", lead["id"]).limit(1).execute()
                if dup.data:
                    logger.warning(
                        "leads.service: BSUID %s already on lead %s while phone-lead is %s — "
                        "keeping phone-lead, manual reconcile needed",
                        real_bsuid, dup.data[0]["id"], lead["id"],
                    )
                else:
                    sb.table("leads").update({"bsuid": real_bsuid}).eq("id", lead["id"]).execute()
                    lead = {**lead, "bsuid": real_bsuid}
            except Exception as exc:
                logger.warning("leads.service: failed to stamp bsuid on lead %s: %s", lead["id"], exc)
        return lead

    return get_or_create_lead("", name=name, bsuid=real_bsuid)


def append_lead_observation(lead_id: str, text: str) -> None:
    """Anexa uma linha de observacao (timestamped pelo chamador) ao campo `notes` do lead.

    Reusa a coluna `notes` existente — nao ha coluna dedicada `observations`. O conteudo de
    `notes` ja e injetado no prompt da Valeria como "Notas do CRM" (ver build_base_prompt),
    entao a observacao realimenta o contexto da IA em conversas futuras.

    Fail-soft: nunca levanta — perder uma observacao nao pode derrubar a tool que a chamou.
    """
    try:
        lead = get_lead(lead_id) or {}
        existing = (lead.get("notes") or "").rstrip()
        new_notes = f"{existing}\n{text}".strip() if existing else text
        update_lead(lead_id, notes=new_notes)
    except Exception as exc:
        logger.error(
            "append_lead_observation: falha ao anexar observacao para lead %s: %s",
            lead_id, exc, exc_info=True,
        )


def format_dispatch_note(template_name: str, when: datetime | None = None) -> str:
    """Formata a observação de disparo no padrão analítico fixo.

    Formato: ``[DD/MM/YYYY HH:MM] - Disparo feito usando o template {template_name}``

    O timestamp é renderizado no fuso de Brasília (BRT). `when` permite
    determinismo nos testes; quando omitido usa o agora.
    """
    ts = (when or datetime.now(_TZ_BR)).astimezone(_TZ_BR)
    return (
        f"[{ts.strftime('%d/%m/%Y %H:%M')}] - "
        f"Disparo feito usando o template {template_name}"
    )


def record_dispatch_note(
    lead_id: str, template_name: str, when: datetime | None = None
) -> None:
    """Registra uma observação de disparo no log de notas do lead (`lead_notes`).

    A nota aparece na timeline do card de CRM e permite quantificar quantos
    disparos foram feitos para cada lead e em quais datas (fim analítico).

    Fail-soft: nunca levanta — perder a observação não pode interromper nem
    derrubar o fluxo de disparo que a chamou. Vira no-op se faltar lead_id ou
    template_name (ex.: lead sem card ativo / disparo sem template nomeado).
    """
    if not lead_id or not template_name:
        return
    try:
        get_supabase().table("lead_notes").insert({
            "lead_id": lead_id,
            "author": DISPATCH_NOTE_AUTHOR,
            "content": format_dispatch_note(template_name, when),
        }).execute()
    except Exception as exc:
        logger.error(
            "record_dispatch_note: falha ao registrar observação de disparo "
            "para lead %s (template %s): %s",
            lead_id, template_name, exc, exc_info=True,
        )


def reset_lead(lead_id: str) -> None:
    """Reset lead: apaga o histórico e volta ao começo.

    `leads.stage` é FASE (b67f1c6b): volta para 'triagem' e o segmento é esquecido.
    `conversations.stage` continua no vocabulário do agente ('secretaria').
    """
    sb = get_supabase()
    sb.table("messages").delete().eq("lead_id", lead_id).execute()
    sb.table("leads").update({
        "stage": "triagem",
        "segmento": None,
        "status": "active",
    }).eq("id", lead_id).execute()
    sb.table("conversations").update({
        "stage": "secretaria",
        "status": "active",
    }).eq("lead_id", lead_id).execute()


_DEV_PURGE_WHITELIST = {"5534996652412", "5534932262600", "5534988861441"}


def purge_dev_lead(phone: str) -> dict:
    """Hard purge: deletes ALL CRM data for a dev phone number in correct FK order.

    Only allowed for phones in _DEV_PURGE_WHITELIST. Raises ValueError for any other number.
    meta_webhook_logs is intentionally preserved for audit history.
    """
    normalized = normalize_phone(phone)
    if normalized not in _DEV_PURGE_WHITELIST:
        raise ValueError(f"purge_dev_lead: phone {normalized!r} not in dev whitelist")

    sb = get_supabase()
    lead_res = sb.table("leads").select("id").eq("phone", normalized).execute()
    if not lead_res.data:
        return {"purged": False, "reason": "lead not found"}

    lead_id = lead_res.data[0]["id"]

    sb.table("follow_up_jobs").delete().eq("lead_id", lead_id).execute()
    sb.table("campaign_enrollments").delete().eq("lead_id", lead_id).execute()
    sb.table("broadcast_leads").delete().eq("lead_id", lead_id).execute()
    sb.table("deals").delete().eq("lead_id", lead_id).execute()
    sb.table("lead_tags").delete().eq("lead_id", lead_id).execute()
    sb.table("token_usage").delete().eq("lead_id", lead_id).execute()
    sb.table("messages").delete().eq("lead_id", lead_id).execute()
    sb.table("conversations").delete().eq("lead_id", lead_id).execute()
    sb.table("leads").delete().eq("id", lead_id).execute()

    return {"purged": True, "lead_id": lead_id, "phone": normalized}


def save_message(lead_id: str, role: str, content: str, stage: str | None = None, sent_by: str = "agent", conversation_id: str | None = None, wamid: str | None = None, agent_persona: str | None = None, metadata: dict | None = None) -> dict[str, Any]:
    sb = get_supabase()
    msg = {
        "lead_id": lead_id,
        "role": role,
        "content": content,
        "stage": stage,
        "sent_by": sent_by,
    }
    if conversation_id:
        msg["conversation_id"] = conversation_id
    # wamid da Meta: necessário para que respostas (reply/citação) a esta mensagem
    # sejam resolvíveis. Sem ele, o frontend mostra "Mensagem original não disponível".
    if wamid is not None:
        msg["wamid"] = wamid
        msg["delivery_status"] = "sent"
    # Rastreabilidade: persona (prompt_key) que gerou a resposta. NULL p/ não-persona.
    if agent_persona is not None:
        msg["agent_persona"] = agent_persona
    # metadata.dispatch (Eixo 2a): intenção do disparo lida pela resolução de persona.
    if metadata is not None:
        msg["metadata"] = metadata
    result = sb.table("messages").insert(msg).execute()
    return result.data[0]


def segmento_do_lead(lead: dict[str, Any] | None) -> str | None:
    """Segmento canônico do lead: `leads.segmento`; se vazio, o `stage` antigo.

    A reserva no `stage` é de transição (b67f1c6b): lead que ainda não passou pelo backfill
    F2 guarda o segmento em `stage`. Fase ('triagem', 'pending', ...) ou 'secretaria' -> None.
    """
    if not lead:
        return None
    return normalizar_segmento(lead.get("segmento")) or normalizar_segmento(lead.get("stage"))


# Segmento do lead (`leads.segmento`, normalizado) → NOME REAL do pipeline (verificado em prod, `pipelines`).
# Antes apontava para nomes curtos ('Atacado', 'Private Label', ...) que NÃO existem —
# create_deal caía sempre no fallback (1º pipeline por order_index). Corrigido para os
# nomes reais dos funis de produto da Valéria/Arthur.
CATEGORY_PIPELINE_NAMES: dict[str, str] = {
    "atacado": "Valeria - Atacado",
    "private_label": "Valeria - Private Label",
    "exportacao": "Arthur - Exportação",
    "consumo": "Valeria - Consumo",
}

# Roteamento de HANDOFF EXCLUSIVO para cards de LP: quando o lead qualificado já tem um
# card aberto num funil de ENTRADA da Valéria (criado no disparo de boas-vindas da LP), o
# encaminhar_humano MOVE o card para o funil de FECHAMENTO do vendedor (João), na 1ª coluna
# não-protegida. Leads sem card em funil de LP não são afetados (seguem o fluxo padrão).
LP_HANDOFF_PIPELINE_ROUTES: dict[str, str] = {
    "Valeria - Atacado": "João - Atacado",
    "Valeria - Private Label": "João - Private Label",
}


# Destino de HANDOFF por SEGMENTO (independe do pipeline de origem do card).
# Generaliza LP_HANDOFF_PIPELINE_ROUTES: garante que atacado/private_label/exportacao
# cheguem ao board do vendedor venham de LP, broadcast ou inbound (auditoria 2026-06-22:
# broadcast-qualificados ficavam presos em 'Valeria - Importação Leads Frios').
# 'consumo' fica DE FORA de proposito (self-service; sem pipeline de vendedor dedicado).
SEGMENT_HANDOFF_PIPELINE: dict[str, str] = {
    "atacado":       "João - Atacado",
    "private_label": "João - Private Label",
    "exportacao":    "Arthur - Exportação",
}


def _dono_do_pipeline(sb, pipeline_id: str | None) -> str | None:
    """`pipelines.owner_user_id` do funil (None = funil administrativo). Erro -> None."""
    if not pipeline_id:
        return None
    try:
        r = sb.table("pipelines").select("owner_user_id").eq("id", pipeline_id).limit(1).execute()
        return (r.data or [{}])[0].get("owner_user_id")
    except Exception as exc:
        logger.warning("_dono_do_pipeline: falha ao ler dono do funil %s: %s", pipeline_id, exc)
        return None


def atribuir_vendedor_ao_deal(deal: dict[str, Any] | None, vendedor_id: str | None, sb=None) -> bool:
    """Grava `deals.assigned_to = vendedor_id` só se o card estiver sem vendedor (`is null`
    no próprio UPDATE) e o id existir no cadastro `vendedores` (FK `deals_assigned_to_fkey`).
    Fail-soft (b67f1c6b): erro (inclusive de FK) só loga e devolve False — o card fica."""
    if not deal or not deal.get("id") or deal.get("assigned_to"):
        return False
    if not isinstance(vendedor_id, str) or not vendedor_id:
        return False
    try:
        from app.vendedores.service import por_id
        if not por_id(vendedor_id):
            return False
        sb = sb or get_supabase()
        (sb.table("deals").update({"assigned_to": vendedor_id})
         .eq("id", deal["id"]).is_("assigned_to", "null").execute())
        deal["assigned_to"] = vendedor_id
        return True
    except Exception as exc:
        logger.warning("atribuir_vendedor_ao_deal: deal %s sem vendedor %s: %s",
                       deal.get("id"), vendedor_id, exc)
        return False


def move_deal_to_vendor_pipeline(
    lead_id: str, segment: str | None, title: str | None = None
) -> dict[str, Any] | None:
    """Move o deal ABERTO do lead (qualquer origem) para o pipeline do vendedor do segmento.

    Resolve o destino por SEGMENTO (normalizado; quem chama passa `lead.segmento`) via SEGMENT_HANDOFF_PIPELINE, move o card
    aberto para a 1ª coluna não-protegida do destino (e atualiza o título), ou cria um card
    lá se o lead ainda não tiver deal aberto. Retorna None quando o segmento não tem pipeline
    de vendedor mapeado (ex.: consumo/secretaria) — o chamador então usa o fallback.
    Fail-soft: erro é logado e retorna None (nunca derruba o handoff).
    """
    segment = normalizar_segmento(segment)
    dest_name = SEGMENT_HANDOFF_PIPELINE.get(segment or "")
    if not dest_name:
        return None
    try:
        sb = get_supabase()
        dp = sb.table("pipelines").select("id").eq("name", dest_name).limit(1).execute()
        if not dp.data:
            logger.warning(
                "move_deal_to_vendor_pipeline: pipeline destino '%s' inexistente — lead %s",
                dest_name, lead_id,
            )
            return None
        dest_pipeline_id = dp.data[0]["id"]
        dest_stage_id = _first_unprotected_stage_id(sb, dest_pipeline_id)

        deal = get_open_deal(lead_id)
        if deal:
            update: dict[str, Any] = {
                "pipeline_id": dest_pipeline_id,
                "stage_id": dest_stage_id,
                "updated_at": datetime.now(timezone.utc).isoformat(),
            }
            if title:
                update["title"] = title
            res = sb.table("deals").update(update).eq("id", deal["id"]).execute()
            logger.info(
                "move_deal_to_vendor_pipeline: card %s movido p/ '%s' por segmento '%s' (lead %s)",
                deal["id"], dest_name, segment, lead_id,
            )
            moved = res.data[0] if res.data else {**deal, **update}
            # Card no funil do vendedor ganha o dono do funil como responsável (se vazio).
            atribuir_vendedor_ao_deal(moved, _dono_do_pipeline(sb, dest_pipeline_id), sb)
            return moved
        # Sem deal aberto: cria no pipeline do vendedor.
        return create_deal(lead_id, title=title or "Handoff", pipeline_name=dest_name)
    except Exception as exc:
        logger.error(
            "move_deal_to_vendor_pipeline: falha ao mover card do lead %s (segmento %s): %s",
            lead_id, segment, exc, exc_info=True,
        )
        return None


# Reserva de transição (b67f1c6b): João é o dono de atacado/private_label. Usado só quando o
# cadastro `vendedores` não devolve ninguém (vazio/indisponível) — o repasse nunca fica órfão.
JOAO_USER_ID = "1c3c78ed-ef47-4dca-9a63-2052f28e8fd6"


def vendor_user_id_for_segment(segment: str | None) -> str | None:
    """id do vendedor responsável por um segmento de handoff (cadastro `vendedores`).

    Fonte de verdade (b67f1c6b): `vendedores.segmentos`, via `vendedor_do_segmento` — o 1º
    vendedor ATIVO que atende o segmento. Só os segmentos com funil de vendedor
    (SEGMENT_HANDOFF_PIPELINE: atacado/private_label → João, exportacao → Arthur) resolvem;
    consumo, "secretaria", fase ou None → None (o lead fica sem responsável atribuído).
    Cadastro vazio/indisponível: atacado/private_label caem em `JOAO_USER_ID` (como antes do
    cadastro), com warning; exportação fica None (o cartão do Arthur sai pelo fixo). Fail-soft.
    """
    seg = normalizar_segmento(segment)
    if seg not in SEGMENT_HANDOFF_PIPELINE:
        return None
    try:
        from app.vendedores.service import vendedor_do_segmento
        vid = (vendedor_do_segmento(seg) or {}).get("id")
    except Exception as exc:
        logger.error("vendor_user_id_for_segment: falha ao resolver vendedor p/ segmento %s: %s", seg, exc)
        vid = None
    if not vid and seg in SEGMENTOS_B2B:
        logger.warning(
            "vendor_user_id_for_segment: cadastro de vendedores sem vendedor p/ %s — "
            "usando JOAO_USER_ID como reserva", seg,
        )
        return JOAO_USER_ID
    return vid


# ── Tags (etiquetas de CRM aplicadas pela IA) ───────────────────────────────
def add_tags_to_lead(lead_id: str, names: list[str]) -> list[str]:
    """Aplica tags (por NOME) a um lead, gravando em lead_tags com dedupe.

    Segurança: resolve o tag_id por nome EXATO na tabela `tags` (já semeada) e NUNCA cria
    tags novas — nomes inexistentes são ignorados. Pares (lead_id, tag_id) já existentes
    não são reinseridos. Fail-soft: em erro, retorna o que conseguiu (ou []).
    Retorna os nomes efetivamente aplicados nesta chamada.
    """
    if not lead_id or not names:
        return []
    try:
        sb = get_supabase()
        rows = sb.table("tags").select("id, name").in_("name", list({*names})).execute()
        by_name = {r["name"]: r["id"] for r in (rows.data or [])}
        if not by_name:
            return []
        existing = sb.table("lead_tags").select("tag_id").eq("lead_id", lead_id).execute()
        already = {r["tag_id"] for r in (existing.data or [])}
        applied: list[str] = []
        to_insert: list[dict[str, str]] = []
        for nm in names:
            tag_id = by_name.get(nm)
            if tag_id and tag_id not in already:
                to_insert.append({"lead_id": lead_id, "tag_id": tag_id})
                already.add(tag_id)
                applied.append(nm)
        if to_insert:
            sb.table("lead_tags").insert(to_insert).execute()
        return applied
    except Exception as exc:
        logger.error("add_tags_to_lead: falha ao aplicar tags %s p/ lead %s: %s", names, lead_id, exc)
        return []


def get_lead(lead_id: str) -> dict[str, Any] | None:
    sb = get_supabase()
    result = sb.table("leads").select("*").eq("id", lead_id).limit(1).execute()
    return result.data[0] if result.data else None


def get_open_deal(lead_id: str, *, pipeline_id: str | None = None) -> dict[str, Any] | None:
    """Retorna o deal ABERTO (closed_at IS NULL) mais recente do lead, ou None.

    'Aberto' = ainda não fechado (nem ganho nem perdido). Serve como guard de
    idempotência para não duplicar cards: quando um card já nasceu antes (ex.: disparo
    de boas-vindas da LP cria o card em 'Valeria - X / Entrada') e depois a IA chama
    encaminhar_humano, queremos reaproveitar esse card em vez de criar um segundo.

    `pipeline_id` opcional escopa a busca a um único funil. Sem ele, mantém o
    comportamento histórico: qualquer deal aberto do lead, em qualquer funil, é
    candidato a reaproveitamento — é o que o fluxo LP→inbound→encaminhar_humano
    precisa. Com ele, só um deal aberto NAQUELE funil conta — necessário para dedupes
    como o de reposição, onde reaproveitar um card aberto em outro funil (ex.: o
    handoff da ValerIA) faria o card de reposição nunca nascer.

    Fail-soft: em caso de erro de consulta retorna None (o chamador decide criar) —
    nunca levanta para não derrubar o fluxo que a chamou.
    """
    sb = get_supabase()
    try:
        query = (
            sb.table("deals")
            .select("id, title, pipeline_id, stage_id, category")
            .eq("lead_id", lead_id)
            .is_("closed_at", "null")
        )
        if pipeline_id:
            query = query.eq("pipeline_id", pipeline_id)
        res = query.order("created_at", desc=True).limit(1).execute()
    except Exception as exc:
        logger.error(
            "get_open_deal: falha ao buscar deal aberto do lead %s: %s", lead_id, exc, exc_info=True
        )
        return None
    if res.data:
        return res.data[0]
    return _card_reaberto_com_closed_at(sb, lead_id, pipeline_id)


# H95 (Rafael, 09/12/2026): card arrastado de Ganho/Perdido de volta a uma etapa aberta guardava
# o `closed_at` antigo e a trava acima não o via, então `create_deal` abria outro por cima.
_ETAPAS_QUE_FECHAM = frozenset({
    "fechado_ganho", "fechado_perdido", "perdido", "encerrado", "recuperado", "descadastrado",
})


def _card_reaberto_com_closed_at(sb, lead_id: str, pipeline_id: str | None) -> dict[str, Any] | None:
    """O card mais novo do lead com `closed_at` preenchido mas em etapa ABERTA, ou None.
    Fail-soft: qualquer erro devolve None (comportamento antigo)."""
    try:
        query = (
            sb.table("deals")
            .select("id, title, pipeline_id, stage_id, category")
            .eq("lead_id", lead_id)
            .not_.is_("closed_at", "null")
        )
        if pipeline_id:
            query = query.eq("pipeline_id", pipeline_id)
        cards = query.order("created_at", desc=True).limit(20).execute().data or []
        ids = sorted({c["stage_id"] for c in cards if c.get("stage_id")})
        if not ids:
            return None
        etapas = sb.table("pipeline_stages").select("id, key").in_("id", ids).execute().data or []
        chave = {e["id"]: e.get("key") for e in etapas}
        for c in cards:
            k = chave.get(c.get("stage_id"))
            if k and k not in _ETAPAS_QUE_FECHAM:
                return c
    except Exception as exc:  # noqa: BLE001
        logger.warning("get_open_deal: card reaberto do lead %s não conferido: %s", lead_id, exc)
    return None


def create_deal(
    lead_id: str,
    title: str,
    category: str | None = None,
    *,
    pipeline_name: str | None = None,
    pipeline_id: str | None = None,
    stage_label: str | None = None,
    stage_key: str | None = None,
    dedupe_open: bool = False,
    dedupe_pipeline_id: str | None = None,
) -> dict[str, Any]:
    """Cria um deal (card de CRM) para o lead.

    Resolução do PIPELINE (precedência):
      1. `pipeline_id` explícito (UUID) — usado quando o chamador já resolveu o funil
         de destino ele mesmo (ex.: reposição, cujo destino depende do funil de
         origem da venda). UUID não é editável pela tela, ao contrário do nome.
      2. `pipeline_name` explícito (ex.: 'Valeria - Atacado') — usado pelo roteamento de LP.
      3. `category` → CATEGORY_PIPELINE_NAMES.
      4. fallback: primeiro pipeline por order_index.
    Se um nome explícito/por categoria não existir naquele ambiente (ex.: pipelines da
    Valeria não existem no homolog), cai no fallback — o código roda em dev e prod sem
    modificação, só muda o dado.

    Resolução do STAGE: se `stage_key` for informado, resolve por key (autoritativo —
    sobrevive a renome de rótulo na tela) com fallback em `stage_label`; senão usa só
    `stage_label` se existir no pipeline resolvido; senão a primeira coluna
    não-protegida por order_index.

    `dedupe_open=True`: se o lead já tiver um deal aberto, reaproveita-o e NÃO insere
    outro (retorna o existente). Evita cards duplicados no fluxo
    LP→inbound→encaminhar_humano. `dedupe_pipeline_id` escopa essa busca a um único
    funil — sem ele, qualquer deal aberto do lead (em qualquer funil) é reaproveitado,
    o comportamento histórico.
    """
    sb = get_supabase()

    if dedupe_open:
        existing = get_open_deal(lead_id, pipeline_id=dedupe_pipeline_id)
        if existing:
            # Reaproveitar o card NÃO pode significar ignorar a etapa pedida.
            #
            # Até 16/09/2026 este bloco devolvia `existing` onde ele estivesse, e o
            # `stage_key` do chamador era descartado em silêncio. Quem pagou a conta
            # foi `reposicao.ensure_reposicao_deal`, que pede stage_key='novo'
            # ("Cliente Ativo") no funil de reposição: 684 leads já tinham card ABERTO
            # nesse MESMO funil, parados em "Já chamado" (key 'chamado_reposicao'),
            # herdados de uma importação antiga. O dedupe achava esses cards e os
            # devolvia intactos. Efeito real e permanente: "Cliente Ativo" ficou com
            # ZERO cards, e a esteira de Reposição — cujo gatilho é "parado 45 dias em
            # Cliente Ativo" — nunca encontrou ninguém para disparar. Venda fechada
            # não movia nada.
            #
            # Contrato correto: o dedupe reaproveita a LINHA (não duplica card), mas a
            # ETAPA pedida ainda manda. Só quando `stage_key` foi informado — sem ele
            # (fluxo LP→inbound→encaminhar_humano) o comportamento histórico de não
            # tocar no card continua valendo.
            if stage_key:
                try:
                    target_stage_id = stage_id_by_key(
                        sb, existing.get("pipeline_id"), stage_key, label_fallback=stage_label
                    )
                    if not target_stage_id:
                        # Etapa apagada/renomeada na tela: não move, mas não passa em
                        # silêncio — silêncio de resolução de funil já produziu dois
                        # incidentes de card extraviado (09/09 e 10/09/2026).
                        logger.warning(
                            "create_deal: stage_key '%s' não existe no funil %s — card %s "
                            "reaproveitado ONDE ESTÁ (etapa de destino segue vazia)",
                            stage_key, existing.get("pipeline_id"), existing.get("id"),
                        )
                    elif target_stage_id != existing.get("stage_id"):
                        now_iso = datetime.now(timezone.utc).isoformat()
                        update: dict[str, Any] = {
                            "stage_id": target_stage_id,
                            # `entered_stage_at` é o relógio que a RPC
                            # get_deals_stage_stagnant lê
                            # (`entered_stage_at <= now() - stage_days`). Mover sem
                            # renovar entregaria o card na etapa nova já "parado há
                            # meses" e a esteira dispararia na primeira varredura, em
                            # cima de uma venda recém-fechada. Explícito de propósito:
                            # o trigger trg_update_deal_entered_stage_at faz o mesmo,
                            # mas depende da migration 20260904 estar aplicada.
                            "entered_stage_at": now_iso,
                            "updated_at": now_iso,
                        }
                        res = sb.table("deals").update(update).eq("id", existing["id"]).execute()
                        existing = res.data[0] if res.data else {**existing, **update}
                        logger.info(
                            "create_deal: card %s do lead %s movido para a etapa '%s' (%s) "
                            "no dedupe — relógio de etapa reiniciado",
                            existing.get("id"), lead_id, stage_key, target_stage_id,
                        )
                    # target_stage_id == stage_id atual → NADA. Renovar
                    # `entered_stage_at` à toa reiniciaria o relógio do gatilho sem que
                    # nada tenha acontecido, e o card nunca completaria os 45 dias.
                except Exception as exc:
                    # Fail-soft: create_deal está no caminho de venda e de Kanban —
                    # devolve o card como está, nunca levanta.
                    logger.warning(
                        "create_deal: falha ao mover card %s do lead %s para stage_key "
                        "'%s': %s — reaproveitado sem mover",
                        existing.get("id"), lead_id, stage_key, exc, exc_info=True,
                    )
            logger.info(
                "create_deal: lead %s já possui deal aberto %s — reaproveitando (sem duplicar)",
                lead_id, existing.get("id"),
            )
            return existing

    resolved_pipeline_id: str | None = None
    stage_id: str | None = None

    # (1) pipeline_id explícito (UUID) — maior precedência, não editável pela tela
    if pipeline_id:
        resolved_pipeline_id = pipeline_id

    # (2) pipeline explícito por nome
    if not resolved_pipeline_id and pipeline_name:
        p = sb.table("pipelines").select("id").eq("name", pipeline_name).limit(1).execute()
        if p.data:
            resolved_pipeline_id = p.data[0]["id"]

    # (3) pipeline derivado da categoria
    if not resolved_pipeline_id:
        cat_pipeline_name = CATEGORY_PIPELINE_NAMES.get(normalizar_segmento(category) or "")
        if cat_pipeline_name:
            p = sb.table("pipelines").select("id").eq("name", cat_pipeline_name).limit(1).execute()
            if p.data:
                resolved_pipeline_id = p.data[0]["id"]

    # (4) fallback: primeiro pipeline
    if not resolved_pipeline_id:
        p = sb.table("pipelines").select("id").order("order_index", desc=False).limit(1).execute()
        if p.data:
            resolved_pipeline_id = p.data[0]["id"]

    if resolved_pipeline_id:
        # Stage por key explícita (autoritativa); senão label explícito (ex.: 'Entrada');
        # senão 1ª coluna não-protegida.
        if stage_key:
            stage_id = stage_id_by_key(sb, resolved_pipeline_id, stage_key, label_fallback=stage_label)
        if not stage_id and stage_label:
            s = (
                sb.table("pipeline_stages")
                .select("id")
                .eq("pipeline_id", resolved_pipeline_id)
                .eq("label", stage_label)
                .limit(1)
                .execute()
            )
            if s.data:
                stage_id = s.data[0]["id"]
        if not stage_id:
            s = (
                sb.table("pipeline_stages")
                .select("id")
                .eq("pipeline_id", resolved_pipeline_id)
                .eq("is_protected", False)
                .order("order_index", desc=False)
                .limit(1)
                .execute()
            )
            if s.data:
                stage_id = s.data[0]["id"]

    deal = {
        "lead_id": lead_id,
        "title": title,
        "stage": "novo",
        "category": category,
        "pipeline_id": resolved_pipeline_id,
        "stage_id": stage_id,
    }
    result = sb.table("deals").insert(deal).execute()
    row = result.data[0]
    # Funil com dono (vendedor): o card novo nasce atribuído a ele. Separado do INSERT para
    # que um id fora de `vendedores` (FK) nunca derrube a criação do card.
    if resolved_pipeline_id:
        atribuir_vendedor_ao_deal(row, _dono_do_pipeline(sb, resolved_pipeline_id), sb)
    return row


# ── Resolução de stage por key (autoritativa) com fallback por label ─────────
# Keys estáveis do funil 'Valeria - Importação Leads Frios' (migration
# 20260625_valeria_coldfunnel_stage_keys). O reflexo de reply e as tools de pipeline
# resolvem por `key` (robusto a renome no CRM) e caem no label só como rede de segurança.
COLD_DISPARO_KEY = "disparo_feito"
COLD_RESPONDEU_KEY = "respondeu"
COLD_QUALIFICADO_KEY = "qualificado"
COLD_ENCERRADO_KEY = "encerrado"


def stage_id_by_key(
    sb, pipeline_id: str | None, key: str, label_fallback: str | None = None
) -> str | None:
    """Resolve o stage_id por `key` dentro de um pipeline; fallback por `label` exato.

    Fail-soft: erro de consulta → None (o chamador decide o no-op).
    """
    if not pipeline_id:
        return None
    try:
        r = (
            sb.table("pipeline_stages")
            .select("id")
            .eq("pipeline_id", pipeline_id)
            .eq("key", key)
            .limit(1)
            .execute()
        )
        if r.data:
            return r.data[0]["id"]
        if label_fallback:
            r = (
                sb.table("pipeline_stages")
                .select("id")
                .eq("pipeline_id", pipeline_id)
                .eq("label", label_fallback)
                .limit(1)
                .execute()
            )
            if r.data:
                return r.data[0]["id"]
    except Exception as exc:
        logger.error(
            "stage_id_by_key: falha ao resolver stage key=%s pipeline=%s: %s",
            key, pipeline_id, exc,
        )
    return None


# Stages de PRÉ-RESPOSTA: a partir de qualquer um deles, uma resposta do lead avança o card
# para 'respondeu'. Cobre o funil frio ('disparo_feito'/'frio') E os funis de segmento
# pós-migration 20260626 ('entrada'/'novo'). Stages posteriores (respondeu/qualificado/
# fechado_ganho/perdido/encerrado) NÃO estão aqui → o reflexo nunca regride o que já avançou.
# 'kit_enviado' (S3a): no funil "João - Degustação", a resposta do lead leva o card a "Em conversa".
_REPLY_ADVANCE_FROM_KEYS: tuple[str, ...] = ("disparo_feito", "frio", "entrada", "novo", "kit_enviado")


def advance_deal_on_reply(lead_id: str) -> bool:
    """REFLEXO DE SISTEMA (sem LLM): card aberto em stage de pré-resposta → 'Respondeu'.

    Disparado quando o lead responde. Generaliza o reflexo do funil frio para QUALQUER funil
    da Valéria (vocabulário de key unificado, migration 20260626): se o stage ATUAL do card é
    um de pré-resposta (disparo_feito/frio/entrada/novo), move para 'respondeu'. Idempotente e
    nunca regride — card já em respondeu/qualificado/ganho/perdido é deixado intacto. Funis que
    não têm coluna 'respondeu' (ex.: board do vendedor João) → no-op natural.

    Fail-soft: nunca levanta (não pode derrubar o processamento do inbound).
    Retorna True só quando moveu o card.
    """
    try:
        sb = get_supabase()
        deal = get_open_deal(lead_id)
        if not deal or not deal.get("pipeline_id") or not deal.get("stage_id"):
            return False
        pipeline_id = deal["pipeline_id"]
        respondeu_id = stage_id_by_key(sb, pipeline_id, COLD_RESPONDEU_KEY, "Respondeu")
        if not respondeu_id or deal["stage_id"] == respondeu_id:
            return False  # funil sem 'respondeu' OU já está lá → nada a fazer
        from_ids = {
            sid
            for k in _REPLY_ADVANCE_FROM_KEYS
            if (sid := stage_id_by_key(sb, pipeline_id, k)) is not None
        }
        if deal["stage_id"] not in from_ids:
            return False  # já passou da pré-resposta (qualificado/ganho/perdido) → não regride
        sb.table("deals").update({
            "stage_id": respondeu_id,
            "stage": "respondeu",
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }).eq("id", deal["id"]).execute()
        logger.info(
            "advance_deal_on_reply: card %s movido (pré-resposta) → 'Respondeu' (lead %s)",
            deal["id"], lead_id,
        )
        return True
    except Exception as exc:
        logger.error(
            "advance_deal_on_reply: falha p/ lead %s: %s", lead_id, exc, exc_info=True
        )
        return False


def move_deal_to_stage_key(
    lead_id: str, key: str, label_fallback: str | None = None
) -> bool:
    """Move o deal ABERTO do lead para o stage `key` DENTRO do pipeline atual do card.

    Não troca de pipeline — só reposiciona a coluna. No-op (False) se não há deal aberto ou
    se o pipeline atual não tem aquele stage (ex.: lead já no funil do vendedor). Idempotente.
    Fail-soft: erro nunca levanta. Usado pelas tools da IA (ex.: marcar_interesse → Qualificado).
    """
    try:
        sb = get_supabase()
        deal = get_open_deal(lead_id)
        if not deal or not deal.get("pipeline_id"):
            return False
        stage_id = stage_id_by_key(sb, deal["pipeline_id"], key, label_fallback)
        if not stage_id:
            return False
        if deal.get("stage_id") == stage_id:
            return True  # já está no stage alvo
        sb.table("deals").update({
            "stage_id": stage_id,
            "stage": key,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }).eq("id", deal["id"]).execute()
        logger.info(
            "move_deal_to_stage_key: card %s → stage '%s' (lead %s)", deal["id"], key, lead_id
        )
        return True
    except Exception as exc:
        logger.error(
            "move_deal_to_stage_key: falha p/ lead %s (key %s): %s",
            lead_id, key, exc, exc_info=True,
        )
        return False


def ensure_segment_deal(
    lead_id: str, segment: str | None, title: str | None = None
) -> bool:
    """CRIAÇÃO ADIADA: garante um card no funil do SEGMENTO, sem duplicar.

    Chamada quando a IA descobre o segmento do lead (mudar_stage). Só age para segmentos
    conhecidos (CATEGORY_PIPELINE_NAMES: atacado/private_label/exportacao/consumo) — assim o
    inbound orgânico, que não tinha card até o handoff, passa a aparecer no Kanban assim que é
    classificado. No-op (False) se já existe deal aberto (LP/broadcast/handoff) ou se o segmento
    é desconhecido ('pending'/'secretaria' → funil indefinido). Idempotente. Fail-soft: nunca
    levanta. Retorna True só quando cria o card.
    """
    try:
        segment = normalizar_segmento(segment)
        if not segment or segment not in CATEGORY_PIPELINE_NAMES:
            return False
        if get_open_deal(lead_id):
            return False
        lead = get_lead(lead_id) or {}
        lead_name = lead.get("name") or lead.get("phone") or "Lead"
        create_deal(
            lead_id,
            title=title or f"{lead_name} - Inbound",
            category=segment,
            dedupe_open=True,
        )
        logger.info(
            "ensure_segment_deal: card criado no funil de '%s' p/ lead %s", segment, lead_id
        )
        return True
    except Exception as exc:
        logger.error(
            "ensure_segment_deal: falha ao criar card (segmento %s) p/ lead %s: %s",
            segment, lead_id, exc, exc_info=True,
        )
        return False


def mark_deal_qualificado(lead_id: str, segment: str | None = None) -> bool:
    """CREATE-OR-MOVE: leva o card do lead para 'Qualificado' no funil ativo.

    Usada por marcar_interesse. Se o lead ainda NÃO tem card (inbound orgânico que demonstrou
    interesse antes de qualquer handoff), cria um no funil do segmento e então o move para
    'qualificado'. Se já tem card, apenas move dentro do funil atual. No-op gracioso quando o
    segmento é desconhecido e não há card (não há funil onde colocar). Fail-soft: nunca levanta.
    """
    try:
        if not get_open_deal(lead_id):
            ensure_segment_deal(lead_id, normalizar_segmento(segment))
        return move_deal_to_stage_key(lead_id, COLD_QUALIFICADO_KEY, "Qualificado")
    except Exception as exc:
        logger.error(
            "mark_deal_qualificado: falha p/ lead %s (segmento %s): %s",
            lead_id, segment, exc, exc_info=True,
        )
        return False


def _first_unprotected_stage_id(sb, pipeline_id: str) -> str | None:
    """Retorna o stage_id da 1ª coluna não-protegida do pipeline (ex.: 'Novo')."""
    s = (
        sb.table("pipeline_stages")
        .select("id")
        .eq("pipeline_id", pipeline_id)
        .eq("is_protected", False)
        .order("order_index", desc=False)
        .limit(1)
        .execute()
    )
    return s.data[0]["id"] if s.data else None


def move_open_deal_for_handoff(lead_id: str, title: str | None = None) -> dict[str, Any] | None:
    """MOVE o card de LP do lead para o funil de fechamento do vendedor (handoff).

    Escopo EXCLUSIVO de LP: só atua quando o lead tem um deal ABERTO cujo pipeline atual é
    um funil de ENTRADA da Valéria mapeado em LP_HANDOFF_PIPELINE_ROUTES
    ('Valeria - Atacado' / 'Valeria - Private Label'). Nesse caso faz UPDATE do card —
    pipeline_id + stage_id (1ª coluna não-protegida do destino, ex.: 'Novo') e, se informado,
    o título — e retorna o deal atualizado.

    Retorna None quando NÃO há card de LP a mover (sem deal aberto, ou o deal está em outro
    funil): o chamador então segue o fluxo padrão (create_deal). Assim, leads que não vieram
    de LP não são afetados.

    Fail-soft: qualquer erro é logado e retorna None (o chamador decide o fallback) — nunca
    levanta, para não derrubar o handoff.
    """
    try:
        sb = get_supabase()
        deal = get_open_deal(lead_id)
        if not deal or not deal.get("pipeline_id"):
            return None

        p = sb.table("pipelines").select("name").eq("id", deal["pipeline_id"]).limit(1).execute()
        src_name = p.data[0]["name"] if p.data else None
        dest_name = LP_HANDOFF_PIPELINE_ROUTES.get(src_name or "")
        if not dest_name:
            return None  # card não está num funil de entrada de LP → não mexe

        dp = sb.table("pipelines").select("id").eq("name", dest_name).limit(1).execute()
        if not dp.data:
            logger.warning(
                "move_open_deal_for_handoff: pipeline destino '%s' inexistente — card %s mantido",
                dest_name, deal["id"],
            )
            return None
        dest_pipeline_id = dp.data[0]["id"]
        dest_stage_id = _first_unprotected_stage_id(sb, dest_pipeline_id)

        update: dict[str, Any] = {
            "pipeline_id": dest_pipeline_id,
            "stage_id": dest_stage_id,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        if title:
            update["title"] = title
        res = sb.table("deals").update(update).eq("id", deal["id"]).execute()
        logger.info(
            "move_open_deal_for_handoff: card %s movido '%s' → '%s' (lead %s)",
            deal["id"], src_name, dest_name, lead_id,
        )
        return res.data[0] if res.data else {**deal, **update}
    except Exception as exc:
        logger.error(
            "move_open_deal_for_handoff: falha ao mover card do lead %s: %s",
            lead_id, exc, exc_info=True,
        )
        return None


BLACKLIST_PIPELINE_ID = "8988e852-2836-4add-b023-4db4d6cd0e6e"
BLACKLIST_STAGE_ID = "fbace13d-d788-423a-879d-ee468dff29ed"


def move_lead_deals_to_blacklist(lead_id: str) -> None:
    """Move ALL of the lead's deals into the Blacklist pipeline/stage.

    If the lead has no deal, create one in Blacklist so the opt-out is tracked.
    Fail-soft: log on error, never raise (opt-out must not break on deal issues).
    """
    try:
        sb = get_supabase()
        result = (
            sb.table("deals")
            .update({
                "pipeline_id": BLACKLIST_PIPELINE_ID,
                "stage_id": BLACKLIST_STAGE_ID,
                "updated_at": datetime.now(timezone.utc).isoformat(),
            })
            .eq("lead_id", lead_id)
            .execute()
        )
        if result.data:
            logger.info(
                "move_lead_deals_to_blacklist: %d deal(s) movidos para Blacklist para lead %s",
                len(result.data), lead_id,
            )
        else:
            # No deals existed — insert a tracking deal in Blacklist
            lead = get_lead(lead_id)
            lead_name = (lead.get("name") or lead.get("phone") or "Lead") if lead else "Lead"
            sb.table("deals").insert({
                "lead_id": lead_id,
                "title": f"{lead_name} - Opt-out",
                "stage": "novo",
                "pipeline_id": BLACKLIST_PIPELINE_ID,
                "stage_id": BLACKLIST_STAGE_ID,
            }).execute()
            logger.info(
                "move_lead_deals_to_blacklist: nenhum deal existente — deal de opt-out criado na Blacklist para lead %s",
                lead_id,
            )
    except Exception as exc:
        logger.error(
            "move_lead_deals_to_blacklist: erro ao mover deals para Blacklist para lead %s: %s",
            lead_id, exc, exc_info=True,
        )


def _perdido_stage_id(sb, pipeline_id: str | None) -> str | None:
    """Resolve o stage_id de fechamento por perda dentro de um pipeline.

    Aceita as keys 'perdido'/'fechado_perdido' (funis de produto/vendedor) E 'encerrado'
    (funil 'Importação Leads Frios', que não tem coluna 'Perdido'). Sem essa última, a
    soft-rejection marcava o card como closed mas o deixava preso em 'Disparo feito'
    (auditoria 2026-06-25). Pega o maior order_index entre os candidatos.
    """
    if not pipeline_id:
        return None
    res = (
        sb.table("pipeline_stages")
        .select("id, key")
        .eq("pipeline_id", pipeline_id)
        .in_("key", ["perdido", "fechado_perdido", "encerrado"])
        .order("order_index", desc=True)
        .limit(1)
        .execute()
    )
    return res.data[0]["id"] if res.data else None


def _perdido_target_for_category(sb, category: str | None) -> tuple[str | None, str | None]:
    """(pipeline_id, stage_id) do 'Perdido' para a categoria do lead — mesma resolucao de create_deal."""
    pipeline_id: str | None = None
    pipeline_name = CATEGORY_PIPELINE_NAMES.get(normalizar_segmento(category) or "")
    if pipeline_name:
        p = sb.table("pipelines").select("id").eq("name", pipeline_name).limit(1).execute()
        if p.data:
            pipeline_id = p.data[0]["id"]
    if not pipeline_id:
        p = sb.table("pipelines").select("id").order("order_index", desc=False).limit(1).execute()
        if p.data:
            pipeline_id = p.data[0]["id"]
    return pipeline_id, _perdido_stage_id(sb, pipeline_id)


def move_lead_deals_to_perdido(lead_id: str, reason: str, *, codigo: str | None = None,
                               concorrente: str | None = None) -> None:
    """Move os deals do lead para o stage 'Perdido' do PROPRIO pipeline (Soft Rejection).

    Diferente do opt-out (que joga tudo no pipeline Blacklist), uma rejeicao branda mantem o
    deal no pipeline de origem e so o move para o stage Perdido daquele pipeline, registrando
    lost_reason/closed_at. Se o lead ainda nao tem deal, cria um no Perdido do pipeline da sua
    categoria. Fail-soft: nunca levanta (descarte nao pode quebrar por problema de deal).

    F4: grava tambem `lost_reason_code` (vocabulario fechado de `motivo_perda`; ausente ou
    invalido vira 'outro') e `lost_competitor`, e emite `deal_closed_lost` por deal perdido.
    """
    from app.leads import motivo_perda
    # Sem código (o agente ainda não manda um): inferido do texto do motivo, e na dúvida 'outro'.
    estruturado = motivo_perda.campos_de_perda(
        motivo_perda.normalizar_codigo(codigo) or motivo_perda.inferir_codigo(reason), concorrente)
    try:
        sb = get_supabase()
        now_iso = datetime.now(timezone.utc).isoformat()
        deals = sb.table("deals").select("id, pipeline_id").eq("lead_id", lead_id).execute()
        if deals.data:
            for deal in deals.data:
                stage_id = _perdido_stage_id(sb, deal.get("pipeline_id"))
                update: dict[str, Any] = {
                    "stage": "perdido",
                    "lost_reason": reason,
                    **estruturado,
                    "closed_at": now_iso,
                    "updated_at": now_iso,
                }
                if stage_id:
                    update["stage_id"] = stage_id
                sb.table("deals").update(update).eq("id", deal["id"]).execute()
                motivo_perda.emitir_deal_closed_lost(
                    lead_id, deal["id"], estruturado["lost_reason_code"])
            logger.info(
                "move_lead_deals_to_perdido: %d deal(s) movidos para Perdido para lead %s",
                len(deals.data), lead_id,
            )
        else:
            lead = get_lead(lead_id) or {}
            # `stage` aqui já é a FASE 'perdido' (quem chama grava antes): o funil vem do segmento.
            category = segmento_do_lead(lead)
            lead_name = lead.get("name") or lead.get("phone") or "Lead"
            pipeline_id, stage_id = _perdido_target_for_category(sb, category)
            criado = sb.table("deals").insert({
                "lead_id": lead_id,
                "title": f"{lead_name} - Sem interesse",
                "stage": "perdido",
                "category": category,
                "pipeline_id": pipeline_id,
                "stage_id": stage_id,
                "lost_reason": reason,
                **estruturado,
                "closed_at": now_iso,
            }).execute()
            linhas = getattr(criado, "data", None)
            novo_id = linhas[0].get("id") if isinstance(linhas, list) and linhas and isinstance(linhas[0], dict) else None
            motivo_perda.emitir_deal_closed_lost(lead_id, novo_id, estruturado["lost_reason_code"])
            logger.info(
                "move_lead_deals_to_perdido: nenhum deal existente — deal Perdido criado para lead %s",
                lead_id,
            )
    except Exception as exc:
        logger.error(
            "move_lead_deals_to_perdido: erro ao mover deals para Perdido para lead %s: %s",
            lead_id, exc, exc_info=True,
        )


def apply_optout_side_effects(lead_id: str, phone: str, reason: str) -> None:
    """Shared opt-out side-effects: Blacklist + cancela campanhas + cancela follow-ups.

    Os TRÊS caminhos de opt-out convergem aqui — a tool `registrar_optout`, o botão de
    saída dos templates (`campaigns/worker.py::handle_optout_reply`) e o
    POST /api/leads/{id}/optout manual — então a sequência vive em UM lugar só. Os
    chamadores mantêm o seu próprio `ai_enabled=False` e a sua mensagem de sistema (que
    legitimamente diferem). Fail-soft: nunca levanta.

    O sistema tem DOIS motores de mensagem automática e este helper desarmava só um.
    `cancel_enrollments_for_lead` fecha o outro: opt-out no meio de uma cadência deixava
    o enrollment `active`, e o toque seguinte saía para quem tinha pedido para parar.
    Cancelar (em vez de deixar pendurado) também devolve o lead ao mundo —
    `is_already_enrolled` conta `active`/`paused` como inscrito, e um enrollment órfão
    tornaria o lead invisível para qualquer campanha futura, para sempre.

    Vem ANTES do bloco de follow-ups porque não depende de `phone`: lead sem telefone
    gravado também tem direito a sair da esteira.

    Os dois cancelamentos são importados de forma preguiçosa para evitar import circular
    (app.follow_up.service importa de app.leads.service) e para não acoplar este módulo
    ao de campanhas.
    """
    move_lead_deals_to_blacklist(lead_id)  # already fail-soft internally
    try:
        from app.campaigns.service import cancel_enrollments_for_lead
        cancelados = cancel_enrollments_for_lead(lead_id)
        if cancelados:
            logger.info(
                "apply_optout_side_effects: %d enrollment(s) de campanha cancelados para o lead %s",
                cancelados, lead_id,
            )
    except Exception as exc:
        logger.error(
            "apply_optout_side_effects: falha ao cancelar enrollments do lead %s: %s",
            lead_id, exc, exc_info=True,
        )
    if phone:
        try:
            from app.follow_up.service import cancel_followups_by_phone
            # Parada terminal (opt-out): também cancela `ai_scheduled_return` — um lead
            # que pediu para sair não pode receber um retorno proativo depois.
            cancel_followups_by_phone(phone, reason=reason, preserve_scheduled_return=False)
        except Exception as exc:
            logger.error(
                "apply_optout_side_effects: falha ao cancelar follow-ups para lead %s (phone %s): %s",
                lead_id, phone, exc, exc_info=True,
            )


# ── Bloquear / desbloquear lead (botão do CRM em /conversas) ────────────────
# Bloquear NÃO é conceito novo: é o hard opt-out que já existe. A fonte da verdade
# continua sendo `leads.opt_out` (canônico) OU deal no funil Blacklist — exatamente o
# critério de `is_lead_blacklisted` (:381), e nenhuma coluna nova foi criada.
#
# O que estas funções acrescentam é fechar o furo do caminho MANUAL. Até 18/09/2026 o
# POST /api/leads/{id}/optout desligava a IA e mandava os cards para a Blacklist, mas
# nunca gravava `opt_out = true`: o bloqueio ficava pendurado só no braço "tem deal na
# Blacklist" e evaporava no instante em que alguém arrastasse o card no Kanban — sem
# aviso, sem registro, e com o lead voltando a ser elegível a disparo.
#
# E acrescentam a volta: desbloquear é direito do operador que errou o clique, mas a
# PROVA do opt-out nunca é apagada (`opt_out_at`, `opt_out_channel` e a evidência
# original ficam onde estão — o desbloqueio só ACRESCENTA a revogação).

# Vocabulário de `leads.opt_out_channel` (COMMENT da coluna em
# 20260909_recuperacao_stages_optout.sql): minúsculo, sem acento. Este é o valor do
# operador agindo pelo CRM — os do bot vivem em button_flow/effects.py.
OPTOUT_CANAL_MANUAL = "manual_crm"


def _snapshot_para_desbloqueio(lead_id: str, lead: dict[str, Any]) -> dict[str, Any]:
    """Fotografa o estado que o bloqueio vai destruir, para o desbloqueio devolver.

    OBRIGATORIAMENTE antes de `apply_optout_side_effects`: ele chama
    `move_lead_deals_to_blacklist`, que sobrescreve `pipeline_id`/`stage_id` de TODOS os
    cards do lead. Depois dele a origem não existe mais em lugar nenhum — o Kanban não
    guarda histórico de movimentação — e o desbloqueio só saberia dizer "está na
    Blacklist", sem para onde voltar.

    Fail-soft: um snapshot vazio degrada o desbloqueio para `deals_pendentes` (ruim, mas
    seguro — ver `unblock_lead`); uma exceção aqui impediria o bloqueio, que não é.
    """
    snapshot: dict[str, Any] = {
        "ai_enabled": lead.get("ai_enabled", True),
        "deals": [],
        "conversations": [],
    }
    try:
        sb = get_supabase()
        deals = (
            sb.table("deals").select("id, pipeline_id, stage_id")
            .eq("lead_id", lead_id).execute()
        )
        snapshot["deals"] = [
            {"id": d.get("id"), "pipeline_id": d.get("pipeline_id"), "stage_id": d.get("stage_id")}
            for d in (deals.data or [])
            if d.get("id")
        ]
        convs = (
            sb.table("conversations").select("id, status")
            .eq("lead_id", lead_id).execute()
        )
        snapshot["conversations"] = [
            {"id": c.get("id"), "status": c.get("status")}
            for c in (convs.data or [])
            if c.get("id")
        ]
    except Exception as exc:
        logger.error(
            "_snapshot_para_desbloqueio: falha ao fotografar o estado do lead %s — o "
            "desbloqueio vai precisar do operador para mover os cards: %s",
            lead_id, exc, exc_info=True,
        )
    return snapshot


def _evidencia_de_bloqueio(
    lead_id: str, snapshot: dict[str, Any], by: str | None, reason: str | None,
) -> dict[str, Any]:
    """As 3 colunas de prova do opt-out manual (`opt_out_at/channel/evidence`).

    Reimplementa o contrato de `button_flow.effects._campos_de_evidencia` (:170) em vez
    de importá-lo por dois motivos. O menor: `app.button_flow.effects` importa DESTE
    módulo no topo, então o import direto seria circular. O maior: aquela função carimba
    `source="button_flow"`, o que seria mentira num bloqueio feito pelo operador no CRM —
    e o valor inteiro de uma evidência é ela não mentir sobre a própria origem.

    `restore` viaja dentro da prova de propósito: é o único lugar onde a origem dos cards
    sobrevive ao `move_lead_deals_to_blacklist`, e uma coluna própria custaria uma
    migration (que ninguém aplica no deploy) para um dado que só faz sentido ao lado do
    opt-out que o gerou.
    """
    agora = datetime.now(timezone.utc).isoformat()
    prova: dict[str, Any] = {
        "source": "crm_manual",
        "registrado_em": agora,
        "lead_id": lead_id,
        "canal": OPTOUT_CANAL_MANUAL,
        "restore": snapshot,
    }
    if by:
        prova["by"] = by
    if reason:
        prova["reason"] = reason
    return {
        "opt_out_at": agora,
        "opt_out_channel": OPTOUT_CANAL_MANUAL,
        "opt_out_evidence": prova,
    }


def _marcar_conversas_bloqueadas(lead_id: str) -> int:
    """`status='blocked'` + `unread_count=0` em todas as conversas do lead. Fail-soft.

    O zero no `unread_count` não é cosmético: a conversa some da listagem de /conversas
    (que passa a filtrar `status <> 'blocked'`), mas o contador continuaria somando a cada
    mensagem contabilizada e voltaria como badge de não-lidas de uma conversa que o
    operador não tem mais como abrir para "ler". É o mesmo zero de
    `conversations.service.reset_unread_count`, aplicado em lote pelo lead.
    """
    try:
        sb = get_supabase()
        res = (
            sb.table("conversations")
            .update({"status": "blocked", "unread_count": 0})
            .eq("lead_id", lead_id)
            .execute()
        )
        return len(res.data or [])
    except Exception as exc:
        logger.error(
            "_marcar_conversas_bloqueadas: falha ao bloquear conversas do lead %s — o "
            "opt-out já está gravado, a conversa é que segue visível: %s",
            lead_id, exc, exc_info=True,
        )
        return 0


def block_lead(lead_id: str, *, by: str | None = None, reason: str | None = None) -> dict[str, Any]:
    """Bloqueia o lead: hard opt-out canônico + Blacklist + conversa fora de /conversas.

    Ponto único do bloqueio manual — o endpoint /block, o /optout legado e qualquer
    script futuro passam por aqui, para que a sequência não divirja entre chamadores.

    ORDEM E DEGRADAÇÃO, copiadas de `button_flow.effects._aplicar_optout` (:114) porque o
    incidente que as motivou é o mesmo: primeiro tenta gravar booleano + evidência e, se o
    PostgREST devolver PGRST204 (colunas de evidência ausentes porque a migration ainda
    não foi aplicada à mão), REGRAVA só `{ai_enabled, opt_out}`. Nunca o contrário. Perder
    a evidência é um problema de auditoria; perder o `opt_out` é continuar disparando para
    quem pediu para sair.

    FAIL-HARD só na gravação do `opt_out` (a segunda tentativa propaga a exceção: sem o
    booleano não há bloqueio nenhum e o operador precisa saber). Tudo o que vem depois é
    efeito colateral e é FAIL-SOFT — um card que não moveu ou um follow-up que não
    cancelou não podem desfazer um opt-out já honrado no banco.

    IDEMPOTENTE: lead já com `opt_out` volta `already=True` sem tocar em nada. Isso é o que
    protege o snapshot — uma segunda chamada fotografaria os cards JÁ na Blacklist e
    gravaria "a origem é a Blacklist", destruindo a única cópia da origem real.

    Retorna `{"blocked": True, "already": bool, "deals": n, "conversations": m}`.
    """
    lead = get_lead(lead_id)
    if not lead:
        raise ValueError(f"block_lead: lead {lead_id} não encontrado")

    if lead.get("opt_out"):
        logger.info("block_lead: lead %s já estava bloqueado — nenhum efeito reaplicado", lead_id)
        return {"blocked": True, "already": True, "deals": 0, "conversations": 0}

    snapshot = _snapshot_para_desbloqueio(lead_id, lead)

    obrigatorio = {"ai_enabled": False, "opt_out": True}
    try:
        update_lead(lead_id, **obrigatorio,
                    **_evidencia_de_bloqueio(lead_id, snapshot, by, reason))
    except Exception as exc:
        logger.warning(
            "block_lead: evidência não gravada p/ lead %s (migration 20260909 aplicada?) "
            "— regravando só o booleano; o desbloqueio perde o snapshot: %s", lead_id, exc,
        )
        update_lead(lead_id, **obrigatorio)  # fail-HARD de propósito: sem isto não há bloqueio

    try:
        apply_optout_side_effects(lead_id, lead.get("phone") or "", reason="block_manual")
    except Exception as exc:  # já é fail-soft internamente; a rede aqui é contra regressão
        logger.error(
            "block_lead: efeitos colaterais falharam p/ lead %s (opt_out JÁ gravado): %s",
            lead_id, exc, exc_info=True,
        )

    conversas = _marcar_conversas_bloqueadas(lead_id)

    detalhe = f" por {by}" if by else ""
    detalhe += f" — motivo: {reason}" if reason else ""
    try:
        save_message(
            lead_id, "system",
            f"🚫 [bloqueio] Lead bloqueado no CRM{detalhe}. Cards na Blacklist, IA "
            "desativada, follow-ups e esteiras cancelados, mensagens recebidas "
            "descartadas até o desbloqueio.",
        )
    except Exception as exc:
        logger.warning("block_lead: falha ao salvar system message do lead %s: %s", lead_id, exc)

    # `deals` sai do snapshot (o que tínhamos ANTES de mover) e não da resposta do update:
    # é o número que o operador reconhece — quantos cards existiam e foram para a Blacklist.
    deals = len(snapshot.get("deals") or [])
    logger.info(
        "block_lead: lead %s bloqueado (%d deal(s), %d conversa(s))", lead_id, deals, conversas,
    )
    return {"blocked": True, "already": False, "deals": deals, "conversations": conversas}


def _restaurar_deals(lead_id: str, snapshot: dict[str, Any]) -> tuple[int, int]:
    """Devolve cada card da Blacklist ao funil/etapa de origem. (restaurados, pendentes).

    NÃO ADIVINHA destino. Card na Blacklist sem origem no snapshot — lead bloqueado antes
    desta entrega, ou snapshot perdido na degradação PGRST204 — é CONTADO em `pendentes` e
    deixado onde está. Chutar um funil espalharia cards em boards de vendedor que ninguém
    pediu; deixar parado mantém `is_lead_blacklisted` em True e o lead efetivamente
    bloqueado, que é o lado seguro do erro. A UI avisa o operador para mover à mão.

    Card cuja origem JÁ era a Blacklist também entra em `pendentes`: "restaurar" ali seria
    um no-op silencioso que devolveria um `deals_restaurados` mentiroso à tela.
    """
    origens = {
        d["id"]: d for d in (snapshot.get("deals") or [])
        if isinstance(d, dict) and d.get("id")
    }
    restaurados = pendentes = 0
    try:
        sb = get_supabase()
        atuais = (
            sb.table("deals").select("id, pipeline_id, stage_id")
            .eq("lead_id", lead_id).eq("pipeline_id", BLACKLIST_PIPELINE_ID).execute()
        )
        for deal in (atuais.data or []):
            origem = origens.get(deal.get("id")) or {}
            destino = origem.get("pipeline_id")
            if not destino or destino == BLACKLIST_PIPELINE_ID:
                pendentes += 1
                continue
            update: dict[str, Any] = {
                "pipeline_id": destino,
                "updated_at": datetime.now(timezone.utc).isoformat(),
            }
            if origem.get("stage_id"):
                update["stage_id"] = origem["stage_id"]
            try:
                sb.table("deals").update(update).eq("id", deal["id"]).execute()
                restaurados += 1
            except Exception as exc:
                # Por card: um destino que não existe mais (funil apagado) não pode
                # impedir a volta dos outros.
                pendentes += 1
                logger.error(
                    "_restaurar_deals: card %s do lead %s não voltou para o funil %s: %s",
                    deal.get("id"), lead_id, destino, exc, exc_info=True,
                )
    except Exception as exc:
        logger.error(
            "_restaurar_deals: falha ao listar cards do lead %s na Blacklist: %s",
            lead_id, exc, exc_info=True,
        )
    return restaurados, pendentes


def _restaurar_conversas(lead_id: str, snapshot: dict[str, Any]) -> int:
    """Tira as conversas do lead de `status='blocked'`. Fail-soft. Devolve quantas voltaram.

    Só toca em quem está `blocked`: o bloqueio pode ter sido dado sobre uma conversa que
    já estava arquivada/encerrada por outro motivo, e reabri-la seria inventar estado.
    Sem status de origem no snapshot o destino é `'active'` — o default da coluna desde
    007_multi_channel.sql:33.
    """
    origens = {
        c["id"]: c.get("status") for c in (snapshot.get("conversations") or [])
        if isinstance(c, dict) and c.get("id")
    }
    voltaram = 0
    try:
        sb = get_supabase()
        atuais = (
            sb.table("conversations").select("id, status")
            .eq("lead_id", lead_id).eq("status", "blocked").execute()
        )
        for conv in (atuais.data or []):
            destino = origens.get(conv.get("id")) or "active"
            if destino == "blocked":
                # O snapshot foi tirado DEPOIS de um bloqueio anterior; devolver
                # 'blocked' deixaria a conversa invisível para sempre.
                destino = "active"
            sb.table("conversations").update({"status": destino}).eq("id", conv["id"]).execute()
            voltaram += 1
    except Exception as exc:
        logger.error(
            "_restaurar_conversas: falha ao reativar conversas do lead %s: %s",
            lead_id, exc, exc_info=True,
        )
    return voltaram


def unblock_lead(lead_id: str, *, by: str | None = None) -> dict[str, Any]:
    """Desbloqueia o lead SEM apagar a prova de que o bloqueio existiu.

    `opt_out_at`, `opt_out_channel` e a evidência original ficam intocados: a defesa do
    legítimo interesse na ANPD (LGPD art. 18 §2) depende de saber QUANDO e POR ONDE a
    pessoa se opôs, e isso continua verdade depois de ela voltar atrás. O desbloqueio só
    ACRESCENTA `opt_out_evidence["revogado"] = {"em", "por"}`, preservando o resto do
    jsonb — por isso o update reescreve a evidência a partir de uma CÓPIA da existente,
    em vez de gravar um objeto novo.

    Mesma degradação em duas tentativas de `block_lead`, pelo mesmo motivo invertido: se
    a coluna de evidência não existir, o lead precisa sair da lista de bloqueados mesmo
    assim — ficar preso num bloqueio por causa de uma migration pendente é pior que ficar
    sem o registro da revogação.

    Retorna `{"blocked": False, "deals_restaurados": n, "deals_pendentes": m}`. Com
    `deals_pendentes > 0` o lead segue EFETIVAMENTE bloqueado (`is_lead_blacklisted` lê o
    card na Blacklist), e é a UI que avisa o operador a mover o card no Kanban.
    """
    lead = get_lead(lead_id)
    if not lead:
        raise ValueError(f"unblock_lead: lead {lead_id} não encontrado")

    evidencia = lead.get("opt_out_evidence")
    evidencia = dict(evidencia) if isinstance(evidencia, dict) else {}
    snapshot = evidencia.get("restore")
    snapshot = snapshot if isinstance(snapshot, dict) else {}

    ai_enabled = snapshot.get("ai_enabled")
    obrigatorio = {"opt_out": False, "ai_enabled": True if ai_enabled is None else bool(ai_enabled)}
    evidencia["revogado"] = {"em": datetime.now(timezone.utc).isoformat(), "por": by}
    try:
        update_lead(lead_id, **obrigatorio, opt_out_evidence=evidencia)
    except Exception as exc:
        logger.warning(
            "unblock_lead: revogação não registrada p/ lead %s (migration 20260909 "
            "aplicada?) — desbloqueando só o booleano: %s", lead_id, exc,
        )
        update_lead(lead_id, **obrigatorio)  # fail-HARD: sem isto o lead continua bloqueado

    restaurados, pendentes = _restaurar_deals(lead_id, snapshot)
    _restaurar_conversas(lead_id, snapshot)

    detalhe = f" por {by}" if by else ""
    aviso = (
        f" {pendentes} card(s) continuam na Blacklist (origem desconhecida) e precisam "
        "ser movidos à mão no Kanban." if pendentes else ""
    )
    try:
        save_message(
            lead_id, "system",
            f"✅ [desbloqueio] Lead desbloqueado no CRM{detalhe}. {restaurados} card(s) "
            f"devolvidos ao funil de origem.{aviso}",
        )
    except Exception as exc:
        logger.warning("unblock_lead: falha ao salvar system message do lead %s: %s", lead_id, exc)

    logger.info(
        "unblock_lead: lead %s desbloqueado (%d card(s) restaurados, %d pendente(s))",
        lead_id, restaurados, pendentes,
    )
    return {"blocked": False, "deals_restaurados": restaurados, "deals_pendentes": pendentes}


def get_relationship_summary(lead_id: str) -> str:
    """Resumo do relacionamento do lead para a tool de percepção (consultar_relacionamento).

    Retorna uma string descritiva sobre o histórico de compras / tratativa do lead:
    - Com venda registrada → CLIENTE ATIVO com detalhes da última compra.
    - Sem venda mas em tratativa ativa → mensagem de tratativa.
    - Sem histórico → indicação de lead novo.
    - Fail-soft: qualquer exceção → string neutra; nunca levanta.
    """
    try:
        sb = get_supabase()
        # D7 (1e6381fe): a última venda NÃO cancelada, com valor sem frete.
        sale = (
            sb.table("sales")
            .select("product, value, freight, status, sold_at")
            .eq("lead_id", lead_id)
            .order("sold_at", desc=True)
            .execute()
        )
        validas = [s for s in (sale.data or []) if not venda_cancelada(s)]
        if validas:
            row = validas[0]
            product = row.get("product", "")
            value = receita_da_venda(row)
            sold_at = row.get("sold_at", "") or ""
            # Formata data como DD/MM/YYYY
            try:
                dt = datetime.fromisoformat(str(sold_at).replace("Z", "+00:00"))
                date_str = dt.strftime("%d/%m/%Y")
            except Exception:
                date_str = str(sold_at)
            # Formata valor no padrão BRL (ex.: 1.169,70)
            try:
                value_float = float(value)
                # f"{1169.70:,.2f}" → "1,169.70"; troca separadores para pt-BR
                value_str = f"{value_float:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
            except Exception:
                value_str = str(value)
            return (
                f"CLIENTE ATIVO. Última compra: {product} (R$ {value_str}) em {date_str}. "
                f"Trate como reabastecimento/upsell — NÃO requalifique."
            )
        if lead_has_active_relationship(lead_id):
            return (
                "CLIENTE ATIVO / em tratativa (sem venda detalhada registrada). "
                "NÃO rode funil de lead novo."
            )
        return "SEM histórico de compra — tratar como lead novo."
    except Exception as exc:
        logger.warning(
            "get_relationship_summary: falha ao consultar relacionamento p/ %s: %s",
            lead_id, exc,
        )
        return "Não foi possível consultar o relacionamento agora."


def get_history(
    lead_id: str, limit: int = 30, since: str | None = None, latest: bool = False
) -> list[dict[str, Any]]:
    """Histórico cross-canal do lead (todas as conversas). `since` (ISO) filtra apenas
    mensagens com created_at > since — usado pela Camada de Memória para buscar só o DELTA
    desde o último resumo rolante (ver app/agent/memory_manager.py).

    `latest=True` devolve a janela das `limit` mensagens MAIS RECENTES (ainda em ordem
    cronológica) — com asc+limit o corte pegaria as mais ANTIGAS, o que inutilizava o
    cap do backfill de dossiê (consolidava o começo da história, não o fim)."""
    sb = get_supabase()
    query = (
        sb.table("messages")
        # message_type entra no select p/ render_history_content conseguir mapear content
        # vazio de mídia (áudio/imagem do vendedor) num placeholder legível E envelopar a
        # LEGENDA com tipo+autoria — sem isso o dossiê lia a legenda das NOSSAS fotos como
        # fala do lead (falha real 13/07, lead 5564999289099).
        .select("role, content, stage, created_at, message_type")
        .eq("lead_id", lead_id)
    )
    if since:
        query = query.gt("created_at", since)
    if latest:
        result = query.order("created_at", desc=True).limit(limit).execute()
        rows = list(reversed(result.data))
    else:
        result = query.order("created_at", desc=False).limit(limit).execute()
        rows = result.data
    for row in rows:
        row["content"] = render_history_content(row)
    return rows
