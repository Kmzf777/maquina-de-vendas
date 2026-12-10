"""Etapa 1: junta os vídeos das três redes em `blog_videos`. Cada fonte que falha é registrada e não derruba as
outras. Métricas são sobrescritas a cada coleta; tema, transcrição, avaliação e leitura já decididos ficam."""
from __future__ import annotations

import logging
from typing import Awaitable, Callable

from app.blog.temas import classificar_tema
from app.blog.tipos import Video

logger = logging.getLogger(__name__)


def mesclar_videos(existentes: list[Video], novos: list[Video]) -> list[Video]:
    por_id = {v.id: v for v in existentes}
    r = []
    for n in novos:
        velho = por_id.get(n.id)
        r.append(n.copiar(
            tema=(velho.tema if velho else None) or n.tema or classificar_tema(f"{n.titulo or ''} {n.legenda}"),
            transcricao=(velho.transcricao if velho else None) or n.transcricao,
            segmentos=(velho.segmentos if velho else None) or n.segmentos,
            transcrito_em=(velho.transcrito_em if velho else None) or n.transcrito_em,
            duracao_s=n.duracao_s if n.duracao_s is not None else (velho.duracao_s if velho else None),
            # A avaliação e a leitura do vídeo ficam (antes a coleta as apagava e o robô reavaliava tudo todo dia).
            **{k: getattr(velho, k) if velho and getattr(velho, k) is not None else getattr(n, k)
               for k in ("tipo_conteudo", "valor_blog", "avaliacao", "assunto", "leitura")},
        ))
    return r


def reclassificar(v: Video) -> Video:
    """Depois de transcrever, um vídeo sem tema pode ganhar um pela fala."""
    if v.tema or not v.transcricao:
        return v
    return v.copiar(tema=classificar_tema(f"{v.titulo or ''} {v.legenda} {v.transcricao}"))


async def coletar_videos(repo, fontes: list[tuple[str, Callable[[], Awaitable[list[Video]]]]]) -> dict:
    existentes = await repo.videos()
    r: dict = {"por_rede": {}, "erros": {}}
    for rede, listar in fontes:
        try:
            linhas = mesclar_videos(existentes, await listar())
            await repo.gravar_videos(linhas)
            r["por_rede"][rede] = len(linhas)
        except Exception as e:  # noqa: BLE001
            logger.warning("[BLOG] coleta %s falhou: %s", rede, e)
            r["erros"][rede] = str(e)
    return r
