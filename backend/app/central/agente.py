"""A própria central como agente: a fila dela, o custo e os botões de "você quis dizer" (prefixo central:)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.central import config
from app.central.registro import Agente, Ferramenta

FILA = "central:eventos"
PREFIXO = "central:"
BRT = timezone(timedelta(hours=-3))


def _repo():
    from app.blog.repo import RepoSupabase
    from app.db.supabase import get_supabase
    return RepoSupabase(get_supabase())


def _brl(v: float) -> str:
    return f"R$ {v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


async def _custo_do_mes(redis, mes: str | None = None) -> str:
    from app.blog import custos
    mes = mes or datetime.now(BRT).strftime("%Y-%m")
    m, c = custos.Medidor(_repo()), await custos.cotacao()
    so, tudo = await m.resumo_mes(mes, central=True), await m.resumo_mes(mes)
    return (f"Central em {mes}: {_brl(so['usd'] * c + so['brl_extra'])} (IA e áudio). "
            f"Somando todos os agentes: {_brl(tudo['usd'] * c + tudo['brl_extra'])}. Câmbio: {_brl(c)}.")


async def _nada(redis) -> list[str]:
    return []


AGENTE = Agente(
    id="central", nome="Central", emoji="🤖", prefixo_botao=PREFIXO,
    descricao="A própria central: o custo dela e o total de todos os agentes.",
    fila=FILA, esperando=_nada, ativo=config.ligada,
    evento_do_botao=lambda p: {"tipo": "texto", "texto": p[len(PREFIXO):]} if p.startswith(PREFIXO) and len(p) > len(PREFIXO) else None,
    ferramentas=[
        Ferramenta("central_custo_do_mes", "Quanto a central gastou num mês e o total somando todos os agentes.", "consulta",
                   executar=_custo_do_mes,
                   parametros={"type": "object", "properties": {"mes": {"type": "string", "description": "AAAA-MM; vazio = mês atual"}}}),
    ],
)
