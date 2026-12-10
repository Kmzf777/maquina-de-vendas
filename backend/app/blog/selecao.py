"""Seleção: tema com 3+ vídeos bons e sem guia vira proposta; tema com guia publicado e vídeo bom novo vira
proposta de ATUALIZAÇÃO (nunca post novo: o Google pune conteúdo em escala e canibalização).

"Bom" é relativo à própria rede: acima da mediana em views OU em engajamento por view. Salvar e compartilhar
pesam 3, comentário 2, curtida 1.

O mesmo vídeo postado em várias redes (grupos.py) é UM conteúdo: conta uma vez para o mínimo de vídeos, vale a soma
das métricas das redes, é bom se for bom em alguma delas e entra na proposta pelo representante (YouTube, senão o de
mais views).
"""
from __future__ import annotations

from datetime import datetime, timedelta
from statistics import median

from app.blog.avaliacao import serve_para_blog
from app.blog.grupos import grupos, representante
from app.blog.tipos import Guia, Proposta, Video

MIN_VIDEOS = 3
MAX_VIDEOS = 5
MAX_NOVOS_POR_MES = 4
QUARENTENA_DESCARTE = timedelta(days=60)


def _n(x):
    return x or 0


def _interacoes(v: Video) -> float:
    return 3 * _n(v.saves) + 3 * _n(v.shares) + 2 * _n(v.comentarios) + _n(v.curtidas)


def _taxa(v: Video) -> float | None:
    return _interacoes(v) / v.views if v.views else None


def _pontos(v: Video) -> float:
    return _interacoes(v) + _n(v.views) / 100


def _pontos_grupo(g: list[Video]) -> float:
    return sum(_pontos(v) for v in g)


def _dt(s: str | None) -> datetime | None:
    return datetime.fromisoformat(s.replace("Z", "+00:00")) if s else None


def videos_bons(videos: list[Video]) -> set[str]:
    bons: set[str] = set()
    por_rede: dict[str, list[Video]] = {}
    for v in videos:
        por_rede.setdefault(v.rede, []).append(v)
    for vs in por_rede.values():
        medidos = [v for v in vs if v.views is not None]
        if len(medidos) < 3:  # poucos para comparar: ninguém fica de fora por falta de régua
            bons |= {v.id for v in vs}
            continue
        m_views = median(v.views for v in medidos)
        taxas = [t for t in (_taxa(v) for v in medidos) if t is not None]
        m_taxa = median(taxas) if taxas else float("inf")
        for v in medidos:
            t = _taxa(v)
            if v.views >= m_views or (t is not None and t >= m_taxa):
                bons.add(v.id)
    return bons


def propor_guias(videos: list[Video], guias: list[Guia], agora: datetime, *, min_videos: int = MIN_VIDEOS,
                 max_videos: int = MAX_VIDEOS, max_por_mes: int = MAX_NOVOS_POR_MES) -> list[Proposta]:
    # Só vídeo avaliado como conteúdo de valor (educativo, dica, fazenda…) entra; afiliado/produto/promoção não.
    videos = [v for v in videos if serve_para_blog(v)]
    bons = videos_bons(videos)
    por_tema: dict[str, list[list[Video]]] = {}
    for gr in grupos(videos):
        tema = representante(gr).tema or next((v.tema for v in gr if v.tema), None)
        if tema and any(v.id in bons for v in gr):
            por_tema.setdefault(tema, []).append(gr)
    mes = agora.strftime("%Y-%m")
    novos_no_mes = sum(1 for g in guias if g.tipo == "novo" and g.estado != "descartado" and g.criado_em[:7] == mes)
    guias = [g for g in guias if g.tipo in ("novo", "atualizacao")]  # em alta e receita não bloqueiam tema de vídeo

    novos: list[tuple[float, Proposta]] = []
    atualizacoes: list[Proposta] = []
    for tema, vs in por_tema.items():
        do_tema = [g for g in guias if g.tema == tema]
        if any(g.estado not in ("descartado", "publicado") for g in do_tema):
            continue
        ordenados = sorted(vs, key=_pontos_grupo, reverse=True)
        publicados = sorted((g for g in do_tema if g.estado == "publicado"), key=lambda g: g.publicado_em or "", reverse=True)
        if publicados:
            pub = publicados[0]
            ja = {v for g in do_tema for v in g.videos}
            desde = _dt(pub.publicado_em or pub.criado_em)
            frescos = [representante(gr) for gr in ordenados if not any(v.id in ja for v in gr)]
            frescos = [v for v in frescos if _dt(v.publicado_em) and _dt(v.publicado_em) > desde]
            if frescos:
                atualizacoes.append(Proposta(tema, "atualizacao", [v.id for v in frescos[:max_videos]], pub.id))
            continue
        quarentena = any(g.estado == "descartado" and agora - _dt(g.atualizado_em) < QUARENTENA_DESCARTE for g in do_tema)
        if quarentena or len(ordenados) < min_videos:
            continue
        esc = ordenados[:max_videos]
        novos.append((sum(_pontos_grupo(gr) for gr in esc), Proposta(tema, "novo", [representante(gr).id for gr in esc])))

    r = list(atualizacoes)
    for _, p in sorted(novos, key=lambda x: x[0], reverse=True):
        if novos_no_mes >= max_por_mes:
            break
        novos_no_mes += 1
        r.append(p)
    return r


# ── post de um vídeo só (Rafael, 10/12/2026) ──
# Vídeo de curiosidade vira um post só dele, que explica o assunto e mostra o vídeo. Vídeo novo (até DIAS_NOVO dias)
# vira proposta na hora; o acervo sai um por dia, e só quando nenhuma proposta de post de vídeo está parada esperando o
# Rafael. Outro vídeo do MESMO assunto de um post de vídeo publicado vira proposta de atualizar aquele post.
DIAS_NOVO = 3
TIPOS_DE_VIDEO = ("video", "receita")


def _assunto(v: Video) -> str:
    return (v.assunto or v.titulo or (v.legenda or "").strip().split("\n")[0])[:80].strip() or "Vídeo da Canastra"


def propor_posts_de_video(videos: list[Video], guias: list[Guia], agora: datetime, *, dias_novo: int = DIAS_NOVO) -> list[Proposta]:
    from app.blog.em_alta import _parecido

    de_video = [g for g in guias if g.tipo in TIPOS_DE_VIDEO or (g.tipo == "atualizacao" and g.assunto)]
    usados = {v for g in de_video for v in g.videos}
    com_assunto = [g for g in de_video if g.assunto and g.tipo != "atualizacao"]
    acervo_parado = any(g.estado == "proposto" for g in de_video)
    limite = agora - timedelta(days=dias_novo)

    novos: list[Proposta] = []
    acervo: list[tuple[float, Proposta]] = []
    assuntos_da_volta: list[str] = []
    for gr in grupos(videos):
        if not any(serve_para_blog(v) for v in gr) or any(v.id in usados for v in gr):
            continue
        rep = representante(gr)
        assunto = _assunto(rep)
        if any(_parecido(assunto, a) for a in assuntos_da_volta):
            continue
        parecidos = [g for g in com_assunto if _parecido(assunto, g.assunto)]
        if parecidos:
            pub = next((g for g in parecidos if g.estado == "publicado"), None)
            if pub and not any(g.estado not in ("publicado", "descartado") for g in parecidos):
                novos.append(Proposta(pub.tema, "atualizacao", [rep.id], pub.id, assunto=pub.assunto))
                assuntos_da_volta.append(assunto)
            continue
        if rep.tipo_conteudo == "receita":
            p = Proposta("receitas", "receita", [rep.id], assunto=assunto)
        else:
            p = Proposta(rep.tema or next((v.tema for v in gr if v.tema), None) or "video", "video", [rep.id], assunto=assunto)
        quando = _dt(max((v.publicado_em for v in gr if v.publicado_em), default=None))
        if quando and quando >= limite:
            novos.append(p)
            assuntos_da_volta.append(assunto)
        else:
            acervo.append((_pontos_grupo(gr), p))
    acervo = [x for x in acervo if not any(_parecido(x[1].assunto, a) for a in assuntos_da_volta)]
    if acervo and not acervo_parado:
        novos.append(max(acervo, key=lambda x: x[0])[1])
    return novos
