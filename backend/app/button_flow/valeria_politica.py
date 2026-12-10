"""Números da política comercial que o fluxo de botões da ValerIA diz ao lead.

Um lugar só. A fonte é `Canastra-Content-Creator/produtos/POLITICA-B2B.md` (versão 3,
05/12/2026); aqui ficam apenas os valores que entram em tela, como marcadores
(`{minimo}`, `{frete}`, `{prazo_pl}`, `{faixa_pl}`, `{lote_pl}`, `{quando}`). Marcador
sem valor some com a linha inteira (`valeria_runner._resolver`), então valor pendente
nunca vira número inventado.

Decisões do Rafael (DECISOES.md):
  5 e N18. pedido mínimo do atacado: R$ 500, no primeiro pedido;
  6. frete: "a partir de R$ 55, calculado pelo João conforme a região e o volume";
  7. prazo do private label: 15 dias úteis, podendo variar;
  J2. o horário do vendedor é o configurado no CRM (`sla_seller_config`). Este módulo
      NÃO tem horário nenhum escrito: sem configuração legível, o `{quando}` fica vazio
      e a linha some do texto;
  E23. dentro do horário o aviso diz "em alguns minutos"; fora dele, dia e hora lidos
      da configuração, sem prometer minutos.

Private label (decisão 17): lote mínimo de 100 unidades (POLITICA-B2B.md §3). O preço
"a partir de" sai do catálogo no envio (`valeria_runner.faixa_pl_do_catalogo`); dá para
fixar os dois sem deploy por `VALERIA_POLITICA_FAIXA_PL` e `VALERIA_POLITICA_LOTE_PL`.
"""
from __future__ import annotations

import logging
import os
import time as _relogio
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

from app.db.supabase import get_supabase

logger = logging.getLogger(__name__)

PEDIDO_MINIMO = "R$ 500"
FRETE = "a partir de R$ 55, calculado pelo João conforme a região e o volume do pedido"
PRAZO_PL = "15 dias úteis"
FAIXA_PL = ""                 # vazio = menor preço de 250 g do catálogo (private label)
LOTE_PL = "100 unidades"      # POLITICA-B2B.md §3; Microlote também (Rodada 2, N27)

_TZ_BR = timezone(timedelta(hours=-3))

# Quanto tempo a leitura de `sla_seller_config` fica guardada no processo. Curto de
# propósito: quem muda o horário na tela vê o texto mudar em seguida, e um turno não
# faz uma consulta a mais por mensagem.
TTL_HORARIO_S = 60
# Segmento cujo vendedor responde pelos repasses que usam `{quando}` (João).
_SEGMENTO_PADRAO = "atacado"
# Até onde procurar o próximo dia de atendimento (folgas longas, feriado prolongado).
_MAX_DIAS_A_FRENTE = 21
_NO_DIA = {0: "no domingo", 1: "na segunda", 2: "na terça", 3: "na quarta",
           4: "na quinta", 5: "na sexta", 6: "no sábado"}


@dataclass(frozen=True)
class Horario:
    """Janela de atendimento de um vendedor, no formato de `sla_seller_config`.

    `ini`/`fim` em minutos desde 00:00 (horário de Brasília); `dias` no padrão `dow` do
    Postgres (0 = domingo … 6 = sábado); `excluidas` = datas 'AAAA-MM-DD' de folga
    (`sla_overrides`).
    """
    ini: int
    fim: int
    dias: frozenset = frozenset()
    excluidas: frozenset = frozenset()

    def valido(self) -> bool:
        return bool(self.dias) and 0 <= self.ini < self.fim <= 24 * 60

    def atende_no_dia(self, dia: date) -> bool:
        dow = (dia.weekday() + 1) % 7          # Python seg=0 → Postgres dom=0
        return dow in self.dias and dia.isoformat() not in self.excluidas


def _env(nome: str, padrao: str) -> str:
    return (os.getenv(nome) or "").strip() or padrao


def faixa_pl() -> str:
    return _env("VALERIA_POLITICA_FAIXA_PL", FAIXA_PL)


def lote_pl() -> str:
    return _env("VALERIA_POLITICA_LOTE_PL", LOTE_PL)


# ── Horário do vendedor (J2) ────────────────────────────────────────────────
_LER = object()                               # "leia da configuração"
_cache_horario: dict[str, tuple[float, Horario | None]] = {}


def esquecer_horario() -> None:
    """Zera a leitura guardada (testes e troca de configuração)."""
    _cache_horario.clear()


def _vendedor_id(segmento: str) -> str | None:
    from app.leads.service import vendor_user_id_for_segment
    return vendor_user_id_for_segment(segmento)


def _datas(inicio, fim) -> set[str]:
    try:
        d0 = date.fromisoformat(str(inicio)[:10])
        d1 = date.fromisoformat(str(fim or inicio)[:10])
    except (TypeError, ValueError):
        return set()
    if d1 < d0 or (d1 - d0).days > 366:
        return set()
    return {(d0 + timedelta(days=i)).isoformat() for i in range((d1 - d0).days + 1)}


def _ler_horario(segmento: str) -> Horario | None:
    user_id = _vendedor_id(segmento)
    if not user_id:
        return None
    sb = get_supabase()
    linhas = (
        sb.table("sla_seller_config")
        .select("user_id, window_start_minute, window_end_minute, active_weekdays, "
                "active, updated_at")
        .eq("user_id", user_id)
        .eq("active", True)
        .execute()
        .data
    ) or []
    linhas = [l for l in linhas if isinstance(l, dict) and l.get("user_id") == user_id
              and l.get("active") is not False]
    if not linhas:
        return None
    # Várias configurações ativas do mesmo vendedor: vale a de `updated_at` mais recente
    # (mesma regra do watchdog e do painel).
    linha = max(linhas, key=lambda l: str(l.get("updated_at") or ""))
    ini, fim = linha.get("window_start_minute"), linha.get("window_end_minute")
    if not isinstance(ini, int) or not isinstance(fim, int):
        return None
    dias = linha.get("active_weekdays")
    excluidas: set[str] = set()
    try:
        folgas = (sb.table("sla_overrides").select("user_id, start_date, end_date")
                  .execute().data) or []
        for folga in folgas:
            # Folga sem vendedor vale para todos (mesma regra do CRM).
            if isinstance(folga, dict) and folga.get("user_id") in (None, user_id):
                excluidas |= _datas(folga.get("start_date"), folga.get("end_date"))
    except Exception as exc:
        logger.warning("[VALERIA POLITICA] folgas ilegíveis, seguindo sem elas: %s", exc)
    return Horario(ini=ini, fim=fim,
                   dias=frozenset(d for d in (dias or []) if isinstance(d, int)),
                   excluidas=frozenset(excluidas))


def horario_do_vendedor(segmento: str = _SEGMENTO_PADRAO) -> Horario | None:
    """Horário configurado do vendedor do segmento, ou None se não der para ler.

    Nunca levanta e nunca devolve um horário "padrão": sem configuração o texto ao lead
    sai sem a promessa de hora.
    """
    agora = _relogio.monotonic()
    guardado = _cache_horario.get(segmento)
    if guardado is not None and agora - guardado[0] < TTL_HORARIO_S:
        return guardado[1]
    try:
        horario = _ler_horario(segmento)
    except Exception as exc:
        logger.warning("[VALERIA POLITICA] horário do vendedor ilegível (%s): %s",
                       segmento, exc)
        horario = None
    _cache_horario[segmento] = (agora, horario)
    return horario


def _local(agora: datetime | None) -> datetime:
    return (agora or datetime.now(timezone.utc)).astimezone(_TZ_BR)


def vendedor_atende_agora(agora: datetime | None = None, horario=_LER) -> bool:
    h = horario_do_vendedor() if horario is _LER else horario
    if h is None or not h.valido():
        return False
    local = _local(agora)
    return h.atende_no_dia(local.date()) and h.ini <= local.hour * 60 + local.minute < h.fim


def _hora(minutos: int) -> str:
    """540 → "das 9h"; 510 → "das 8h30"; 60 → "da 1h"."""
    h, m = divmod(minutos, 60)
    return f"{'da' if h == 1 else 'das'} {h}h{m:02d}" if m else f"{'da' if h == 1 else 'das'} {h}h"


def quando_o_vendedor_chama(agora: datetime | None = None, horario=_LER) -> str:
    """Frase verdadeira sobre quando o vendedor responde, pelo horário configurado.

    Era "ele te responde em instantes" para todo mundo: 44% dos repasses dos botões
    saíam fora do horário e a mediana até o contato era de 17,7 h (F2, achado 6).
    Vazio quando não há horário legível: a linha some do texto.
    """
    h = horario_do_vendedor() if horario is _LER else horario
    if h is None or not h.valido():
        return ""
    local = _local(agora)
    if vendedor_atende_agora(agora, h):
        return "ele te chama em alguns minutos"
    minuto = local.hour * 60 + local.minute
    for adiante in range(_MAX_DIAS_A_FRENTE + 1):
        dia = local.date() + timedelta(days=adiante)
        if not h.atende_no_dia(dia) or (adiante == 0 and minuto >= h.ini):
            continue
        hora = _hora(h.ini)
        if adiante == 0:
            return f"ele te chama hoje a partir {hora}"
        if adiante == 1:
            return f"ele te chama amanhã a partir {hora}"
        if adiante < 7:
            return f"ele te chama {_NO_DIA[(dia.weekday() + 1) % 7]} a partir {hora}"
        return f"ele te chama no dia {dia.day}/{dia.month:02d} a partir {hora}"
    return ""


_DIA = {0: "domingo", 1: "segunda", 2: "terça", 3: "quarta", 4: "quinta", 5: "sexta",
        6: "sábado"}
_ORDEM_DA_SEMANA = (1, 2, 3, 4, 5, 6, 0)


def _hhmm(minutos: int) -> str:
    h, m = divmod(minutos, 60)
    return f"{h}h{m:02d}" if m else f"{h}h"


def horario_por_extenso(horario=_LER) -> str:
    """"de segunda a sexta, das 9h às 17h", lido da configuração. Vazio sem horário.

    É o único jeito de um texto ao lead citar horário de atendimento (J2).
    """
    h = horario_do_vendedor() if horario is _LER else horario
    if h is None or not h.valido():
        return ""
    dias = [d for d in _ORDEM_DA_SEMANA if d in h.dias]
    posicoes = [_ORDEM_DA_SEMANA.index(d) for d in dias]
    seguidos = posicoes == list(range(posicoes[0], posicoes[0] + len(posicoes)))
    nomes = [_DIA[d] for d in dias]
    if len(nomes) >= 3 and seguidos:
        quais = f"de {nomes[0]} a {nomes[-1]}"
    elif len(nomes) == 1:
        quais = nomes[0]
    else:
        quais = ", ".join(nomes[:-1]) + " e " + nomes[-1]
    return f"{quais}, das {_hhmm(h.ini)} às {_hhmm(h.fim)}"


def contexto(agora: datetime | None = None) -> dict:
    """Marcadores de política para `_resolver`. Vazio = a linha do marcador é cortada."""
    return {
        "minimo": PEDIDO_MINIMO,
        "frete": FRETE,
        "prazo_pl": PRAZO_PL,
        "faixa_pl": faixa_pl(),
        "lote_pl": lote_pl(),
        "quando": quando_o_vendedor_chama(agora),
    }
