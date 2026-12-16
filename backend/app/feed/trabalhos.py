"""A mudança de estado de um trabalho do estúdio e o aviso que ela gera para o Rafael.

Dois caminhos chegam aqui: a rota `POST /api/agente-feed/trabalhos/{id}/estado` (o estúdio do PC, por HTTP) e o
estúdio da VPS (app/feed/estudio/servico.py), que grava direto no repositório. Nenhum dos dois fala no WhatsApp:
o aviso vai para a fila Redis `feed:eventos` e quem entrega é o robô (app/feed/worker.py).
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

from app.feed.tipos import Trabalho
from app.feed.whatsapp import msg_estudio_comecou, msg_estudio_erro

FILA = "feed:eventos"                      # a mesma de app/feed/central.py
ESTADOS_DO_ESTUDIO = ("em_andamento", "erro")
FECHADOS = ("feito", "erro")


class ErroTrabalho(Exception):
    """Recusa no formato do contrato: `status` HTTP, `codigo` e `mensagem`."""

    def __init__(self, status: int, codigo: str, mensagem: str):
        super().__init__(mensagem)
        self.status, self.codigo, self.mensagem = status, codigo, mensagem


async def por_aviso(redis, texto: str, post: str | None = None, *, depois: bool = False) -> None:
    """Uma linha para o Rafael, entregue pelo robô do feed na próxima volta. `depois`: sai depois das prévias daquela
    volta (o gasto de um post chega depois da prévia dele, não antes)."""
    ev = {"tipo": "aviso", "op": None, "post": post, "texto": texto}
    await redis.rpush(FILA, json.dumps({**ev, "depois": True} if depois else ev))


async def mudar_estado(repo, redis, trabalho_id: str, estado: str, mensagem: str = "", *, agora: datetime | None = None,
                       com_aviso: bool = True) -> Trabalho:
    """`em_andamento` (o Rafael recebe "o estúdio começou...") ou `erro` com `mensagem` (ele recebe o motivo, e o post
    em ajuste volta para a revisão). Repetir o estado atual não muda nada nem avisa de novo."""
    mensagem = str(mensagem or "").strip()
    if estado not in ESTADOS_DO_ESTUDIO:
        raise ErroTrabalho(422, "validacao", "estado precisa ser em_andamento ou erro (feito é automático, ao enviar o post)")
    if estado == "erro" and not mensagem:
        raise ErroTrabalho(422, "validacao", "no estado erro a mensagem é obrigatória: ela vai para o Rafael")
    t = next((x for x in await repo.trabalhos() if x.id == trabalho_id), None)
    if not t:
        raise ErroTrabalho(404, "nao_encontrado", f"o trabalho {trabalho_id} não existe")
    if t.estado == estado:          # o estúdio repetiu a chamada: nada muda e o Rafael não recebe de novo
        return t
    if t.estado in FECHADOS:
        raise ErroTrabalho(409, "estado", f"o trabalho {trabalho_id} já está como {t.estado}")
    post = next((p for p in await repo.posts() if p.id == t.post), None) if t.post else None
    quando = (agora or datetime.now(timezone.utc)).isoformat()
    t.estado = estado
    if estado == "erro":
        t.erro, t.feito_em = mensagem, quando
    await repo.gravar_trabalho(t)
    if estado == "erro" and post and post.estado == "ajuste":
        # O ajuste não vai sair: a prévia anterior volta a valer e os botões dela funcionam.
        post.estado, post.atualizado_em = "revisao", quando
        await repo.gravar_post(post)
    if com_aviso:
        await por_aviso(redis, msg_estudio_comecou(t, post) if estado == "em_andamento" else msg_estudio_erro(t, post, mensagem), t.post)
    return t
