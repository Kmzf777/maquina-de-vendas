"""O que o estúdio (PC) envia vira um post esperando prévia. Usado pela rota /api/agente-feed/posts."""
from __future__ import annotations

import re
from datetime import datetime

from app.feed.tipos import ACEITA_REENVIO, Post

MAX_LAMINAS = 10            # limite de carrossel pela API da Meta
_ID = re.compile(r"[a-z0-9][a-z0-9-]{1,60}")
_LAMINA = re.compile(r"\d{2}\.png")
ABERTOS = ("pendente", "em_andamento")   # trabalhos que o estúdio ainda tem a fazer


class ErroRecebimento(ValueError):
    pass


async def receber_post(repo, meta: dict, arquivos: dict[str, bytes], agora: datetime) -> Post:
    pid = str(meta.get("id") or "").strip()
    titulo = str(meta.get("titulo") or "").strip()
    if not _ID.fullmatch(pid):
        raise ErroRecebimento("id do post inválido: use letras minúsculas, números e hífen")
    if not titulo:
        raise ErroRecebimento("falta o titulo do post")
    if not arquivos.get("prancha.png"):
        raise ErroRecebimento("falta a prancha (prancha.png)")
    laminas = sorted(n for n in arquivos if _LAMINA.fullmatch(n) and arquivos[n])
    if not laminas:
        raise ErroRecebimento("falta pelo menos uma lâmina (01.png, 02.png...)")
    if len(laminas) > MAX_LAMINAS:
        raise ErroRecebimento(f"lâminas demais: {len(laminas)}; o limite é {MAX_LAMINAS}")
    # O PNG é a prévia; o que vai para o Instagram é o JPEG de cada lâmina.
    jpgs = [n[:-4] + ".jpg" for n in laminas]
    faltam = [n for n in jpgs if not arquivos.get(n)]
    if faltam:
        raise ErroRecebimento(f"falta o JPEG de publicação de cada lâmina: {', '.join(faltam)}")
    trabalhos = await repo.trabalhos()
    citado = str(meta.get("trabalho") or "").strip()
    if citado and not any(t.id == citado for t in trabalhos):
        raise ErroRecebimento(f"o trabalho {citado} citado em meta.trabalho não existe")

    antigo = next((p for p in await repo.posts() if p.id == pid), None)
    if antigo and antigo.estado not in ACEITA_REENVIO:
        raise ErroRecebimento(f"o post {pid} já foi {antigo.estado} e não aceita versão nova")
    versao = antigo.versao + 1 if antigo else 1
    base = f"{pid}/v{versao}"
    for nome in ["prancha.png", *laminas, *jpgs]:
        await repo.guardar_arquivo(f"{base}/{nome}", arquivos[nome])
    quando = agora.isoformat()
    p = Post(id=pid, titulo=titulo, tipo=str(meta.get("tipo") or ""), linha=str(meta.get("linha") or "consumo"),
             estado="recebido", legenda=str(meta.get("legenda") or ""), laminas=[f"{base}/{n}" for n in laminas],
             laminas_jpg=[f"{base}/{n}" for n in jpgs],
             prancha=f"{base}/prancha.png", capa=f"{base}/{laminas[0]}", laudo=dict(meta.get("laudo") or {}),
             versao=versao, criado_em=antigo.criado_em if antigo else quando, atualizado_em=quando)
    await repo.gravar_post(p)
    # A versão nova responde aos ajustes pedidos e ao pedido de post novo que ela cita: saem da fila do estúdio.
    for t in trabalhos:
        if t.estado in ABERTOS and (t.post == pid or t.id == citado):
            t.estado, t.feito_em = "feito", quando
            t.post = t.post or pid      # o pedido de post novo passa a apontar para o post (custo por post)
            await repo.gravar_trabalho(t)
    return p
