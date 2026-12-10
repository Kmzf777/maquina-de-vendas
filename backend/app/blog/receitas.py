"""Receitas (decisão do Rafael, 06/12/2026): entram quando o blog passa 3 dias sem post publicado.

Prioridade: uma receita que a Canastra já gravou em vídeo (vídeo avaliado como `receita` e ainda não usado). Sem
vídeo, uma receita clássica da lista, ainda não feita. Nada de receita enquanto outro post está a caminho
(esboço, revisão ou agendado; o que está parado esperando o Rafael há mais de 3 dias não segura), e no máximo uma proposta de receita a cada 3 dias, mesmo se a anterior foi recusada.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from app.blog.grupos import agrupar, representante
from app.blog.tipos import Guia, Proposta, Video

DIAS_SEM_POST = 3
A_CAMINHO = ("proposto", "transcrevendo", "pesquisando", "esbocando", "esboco", "redigindo", "revisao", "agendado")
# Parado esperando o Rafael há mais de 3 dias não conta como "a caminho" (10/12/2026: um esboço de em alta parado desde
# 06/12 segurou a receita e o blog ficou 4 dias sem post).
ESPERANDO_RAFAEL = ("proposto", "esboco", "revisao")

RECEITAS_CLASSICAS = (
    "Cold brew em casa",
    "Affogato",
    "Café gelado com leite",
    "Café com canela",
    "Tiramisu com café especial",
    "Espresso tônica",
    "Café com doce de leite mineiro",
    "Pudim de café",
    "Mocha caseiro",
    "Café vienense",
)


def _dt(s: str | None) -> datetime | None:
    return datetime.fromisoformat(s) if s else None


def precisa_receita(guias: list[Guia], agora: datetime, dias: int = DIAS_SEM_POST) -> bool:
    limite = timedelta(days=dias)
    if any(g.estado in A_CAMINHO and not (g.estado in ESPERANDO_RAFAEL and agora - _dt(g.atualizado_em) >= limite) for g in guias):
        return False
    if any(g.tipo == "receita" and agora - _dt(g.criado_em) < limite for g in guias):
        return False
    publicados = [_dt(g.publicado_em) for g in guias if g.estado == "publicado" and g.publicado_em]
    return not publicados or agora - max(publicados) >= limite


def escolher_receita(videos: list[Video], guias: list[Guia]) -> Proposta | None:
    grupo = agrupar(videos)  # o mesmo vídeo em outra rede conta como usado
    usados = {grupo.get(v, v) for g in guias for v in g.videos}
    feitas = {(g.assunto or "").strip().lower() for g in guias if g.tipo == "receita"}
    de_video = [v for v in videos if v.tipo_conteudo == "receita" and grupo.get(v.id, v.id) not in usados]
    if de_video:
        v = max(de_video, key=lambda x: (x.saves or 0) * 3 + (x.shares or 0) * 3 + (x.views or 0) / 100)
        v = representante([x for x in videos if grupo.get(x.id, x.id) == grupo.get(v.id, v.id)])
        nome = (v.titulo or (v.legenda or "").strip().split("\n")[0])[:80] or "Receita com café"
        return Proposta(tema="receitas", tipo="receita", videos=[v.id], assunto=nome)
    for r in RECEITAS_CLASSICAS:
        if r.lower() not in feitas:
            return Proposta(tema="receitas", tipo="receita", videos=[], assunto=r)
    return None
