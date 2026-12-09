"""Ciclo de recompra por cliente (S16; decisões A4, H55 e H56 do Rafael). PURO.

A mesma regra do alerta de ciclo do frontend (`frontend/src/lib/alerta-ciclo.ts`), aqui para a
régua automática de reposição (`follow_up/*`) usar o MESMO número que o alerta mostra ao João.
Se mudar aqui, mude lá (e vice-versa): os testes dos dois repetem os mesmos casos.

- Dia de pedido: o dia em Brasília de cada venda que é pedido (não cancelada, sem kit), sem repetir.
- Ciclo: com 2 ou mais dias de pedido, a mediana dos intervalos entre eles (com 2 dias, o único
  intervalo) — "medido por cliente" (H55). Com 1 dia só: o do segmento (private label 36,
  atacado 42; medianas da F7, 30/11/2026). Nunca abaixo de 14 dias.
- Toques (H56): o 1º sai `depois_do_ciclo` dias depois do ciclo; os seguintes contam a partir do 1º.
"""
from __future__ import annotations

import math
from datetime import date, datetime, timedelta, timezone
from typing import Any, Iterable, Sequence
from zoneinfo import ZoneInfo

CICLO_PADRAO: dict[str, int] = {"private_label": 36, "atacado": 42}
CICLO_MINIMO_DIAS = 14
FOLGA_MINIMA_DIAS = 7
FOLGA_FRACAO = 0.2

_SP = ZoneInfo("America/Sao_Paulo")


def _arredonda(valor: float) -> int:
    """Arredonda como o `Math.round` do frontend (0,5 para cima), não como o `round` do Python."""
    return int(math.floor(valor + 0.5))


def _instante(valor: Any) -> datetime | None:
    if isinstance(valor, datetime):
        return valor if valor.tzinfo else valor.replace(tzinfo=timezone.utc)
    if not valor:
        return None
    try:
        dt = datetime.fromisoformat(str(valor).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def dias_de_pedido(momentos: Iterable[Any]) -> list[date]:
    """Os dias (Brasília) dos pedidos, sem repetição e em ordem. Venda sem data é ignorada."""
    dias = {dt.astimezone(_SP).date() for dt in (_instante(m) for m in momentos) if dt}
    return sorted(dias)


def _mediana(valores: Sequence[int]) -> float:
    v = sorted(valores)
    meio = len(v) // 2
    return float(v[meio]) if len(v) % 2 else (v[meio - 1] + v[meio]) / 2


def ciclo_do_cliente(dias: Sequence[date], *, private_label: bool) -> tuple[int, bool]:
    """`(dias, proprio)`: o ciclo de recompra do cliente e se ele é do próprio cliente."""
    unicos = sorted(set(dias))
    if not unicos:
        raise ValueError("cliente sem dia de pedido não tem ciclo")
    if len(unicos) >= 2:
        intervalos = [(b - a).days for a, b in zip(unicos, unicos[1:])]
        return max(CICLO_MINIMO_DIAS, _arredonda(_mediana(intervalos))), True
    padrao = CICLO_PADRAO["private_label" if private_label else "atacado"]
    return max(CICLO_MINIMO_DIAS, padrao), False


def folga_do_ciclo(ciclo: int) -> int:
    """A folga do alerta ao João: o maior entre 7 dias e 20% do ciclo."""
    return max(FOLGA_MINIMA_DIAS, _arredonda(ciclo * FOLGA_FRACAO))


def dias_dos_toques(ciclo: int, *, depois_do_ciclo: int, entre_toques: int, toques: int) -> list[int]:
    """Os dias (contados do último pedido) de cada toque da régua (H56)."""
    if toques < 1 or entre_toques < 1 or depois_do_ciclo < 0:
        raise ValueError("toques, intervalo e folga inválidos")
    primeiro = ciclo + depois_do_ciclo
    return [primeiro + i * entre_toques for i in range(toques)]


# ── Estado do cliente no alerta de ciclo (cópia da regra de lib/alerta-ciclo.ts) ──────────────
#
# Usado pela varredura do "Em atenção" (S16b, H79). Mesmos números da tela: se mudar lá, mude
# aqui. A linha é a da função do banco `alerta_de_ciclo_fatos()`.
MAX_PEDIDOS_NA_REGUA = 2
JANELA_CICLOS = 3
JANELA_MAXIMA_DIAS = 180
SILENCIO_MINIMO_DIAS = 14
SILENCIO_MAXIMO_DIAS = 30


def _dia(valor: Any) -> date | None:
    if isinstance(valor, date) and not isinstance(valor, datetime):
        return valor
    if isinstance(valor, str) and len(valor) == 10:
        try:
            return date.fromisoformat(valor)
        except ValueError:
            return None
    dt = _instante(valor)
    return dt.astimezone(_SP).date() if dt else None


def _eh_private_label(linha: dict) -> bool:
    return bool(linha.get("eh_pdm")) or linha.get("segmento") == "private_label" or linha.get("card_funil") == "private_label"


def grupo_do_cliente(linha: dict) -> str | None:
    """'praca_da_moca', 'recorrente', 'private_label' ou None (régua automática / sem pedido)."""
    n = int(linha.get("n_pedidos") or 0)
    if n <= 0 or not linha.get("dias_pedido"):
        return None
    if linha.get("eh_pdm"):
        return "praca_da_moca"
    if n > MAX_PEDIDOS_NA_REGUA:
        return "recorrente"
    if _eh_private_label(linha):
        return "private_label"
    return None


def avaliar_cliente(linha: dict, hoje: date) -> dict | None:
    """O estado do cliente hoje, como a tela calcula. None = não é do alerta."""
    grupo = grupo_do_cliente(linha)
    if not grupo:
        return None
    dias = [d for d in (_dia(x) for x in linha["dias_pedido"]) if d]
    if not dias:
        return None
    ciclo, proprio = ciclo_do_cliente(dias, private_label=_eh_private_label(linha))
    ultimo = max(dias)
    dias_sem = (hoje - ultimo).days
    limite = ciclo + folga_do_ciclo(ciclo)
    janela = min(JANELA_CICLOS * ciclo, JANELA_MAXIMA_DIAS)
    vence = ultimo + timedelta(days=ciclo)
    contato = _dia(linha.get("ultimo_contato_em"))
    perdido = _dia(linha.get("perdido_em"))
    adiar = _dia(linha.get("adiar_ate"))
    silencio = min(SILENCIO_MAXIMO_DIAS, max(SILENCIO_MINIMO_DIAS, ciclo))
    volta_contato = contato + timedelta(days=silencio) if contato and contato >= vence else None

    if dias_sem <= limite:
        estado = "no_ciclo"
    elif dias_sem > janela:
        estado = "parado"
    elif perdido and perdido >= ultimo:
        estado = "perdido"
    elif adiar and adiar > hoje:
        estado = "adiado"
    elif volta_contato and volta_contato > hoje:
        estado = "contatado"
    else:
        estado = "aberto"
    return {
        "lead_id": linha["lead_id"], "grupo": grupo, "estado": estado, "card_id": linha.get("card_id"),
        "ciclo_dias": ciclo, "ciclo_proprio": proprio, "ultimo_pedido": ultimo.isoformat(),
        "dias_sem_pedido": dias_sem, "avisa_em": (ultimo + timedelta(days=limite + 1)).isoformat(),
        "valor_12m": float(linha.get("valor_12m") or 0),
    }
