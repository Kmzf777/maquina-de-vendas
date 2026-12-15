"""/api/agente-feed/* — consumido pelo estúdio de feed no PC do Rafael. Toda rota exige `X-Agente-Token`.
Contrato: central-claude/docs/agente-feed-contrato-api.md.

POST /posts                   multipart: campo `meta` (JSON: id, titulo, tipo, linha, legenda, laudo, trabalho?) + arquivos
                              prancha.png e, por lâmina, NN.png (prévia) e NN.jpg (o que vai para o Instagram)
GET  /trabalhos?estado=       o que o estúdio tem a fazer (ajuste ou post novo), do mais antigo ao mais novo
POST /trabalhos/{id}/estado   o estúdio avisa que começou (em_andamento) ou que não conseguiu (erro + mensagem)
GET  /posts                   os posts e o estado de cada um

A API e o robô rodam em contêineres diferentes: esta rota não fala no WhatsApp. Ela grava e põe um aviso na fila
Redis `feed:eventos`; quem manda a mensagem ao Rafael é o robô (app/feed/worker.py).
"""
import json
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request

from app.feed.auth import exigir_token
from app.feed.recebimento import ErroRecebimento, receber_post
from app.feed.whatsapp import msg_estudio_comecou, msg_estudio_erro

router = APIRouter(prefix="/api/agente-feed", tags=["agente-feed"], dependencies=[Depends(exigir_token)])
LIMITE_ARQUIVO = 10 * 1024 * 1024
FILA = "feed:eventos"                      # a mesma de app/feed/central.py
ESTADOS_DO_ESTUDIO = ("em_andamento", "erro")
FECHADOS = ("feito", "erro")


def _repo():
    from app.db.supabase import get_supabase
    from app.feed.repo import RepoSupabase
    return RepoSupabase(get_supabase())


def _erro(status: int, codigo: str, mensagem: str) -> HTTPException:
    return HTTPException(status, {"erro": codigo, "mensagem": mensagem})


@router.post("/posts")
async def enviar_post(request: Request):
    form = await request.form()
    try:
        meta = json.loads(form.get("meta") or "")
    except (TypeError, ValueError):
        raise _erro(422, "validacao", "campo meta ausente ou não é JSON")
    if not isinstance(meta, dict):
        raise _erro(422, "validacao", "campo meta precisa ser um objeto JSON")
    arquivos: dict[str, bytes] = {}
    for nome, valor in form.multi_items():
        if nome == "meta" or not hasattr(valor, "read"):
            continue
        dados = await valor.read()
        if len(dados) > LIMITE_ARQUIVO:
            raise _erro(413, "tamanho", f"{nome} passa de 10 MB")
        arquivos[nome] = dados
    try:
        p = await receber_post(_repo(), meta, arquivos, datetime.now(timezone.utc))
    except ErroRecebimento as exc:
        raise _erro(422, "validacao", str(exc))
    return {"id": p.id, "versao": p.versao, "estado": p.estado, "laminas": len(p.laminas)}


@router.get("/trabalhos")
async def listar_trabalhos(estado: str = "pendente"):
    return [t.para_dict() for t in sorted(await _repo().trabalhos(), key=lambda t: t.criado_em) if t.estado == estado]


@router.post("/trabalhos/{trabalho_id}/estado")
async def mudar_estado_do_trabalho(trabalho_id: str, request: Request):
    try:
        corpo = await request.json()
    except ValueError:
        corpo = None
    if not isinstance(corpo, dict):
        raise _erro(422, "validacao", "o corpo precisa ser um objeto JSON com o campo estado")
    estado, mensagem = corpo.get("estado"), str(corpo.get("mensagem") or "").strip()
    if estado not in ESTADOS_DO_ESTUDIO:
        raise _erro(422, "validacao", "estado precisa ser em_andamento ou erro (feito é automático, ao enviar o post)")
    if estado == "erro" and not mensagem:
        raise _erro(422, "validacao", "no estado erro a mensagem é obrigatória: ela vai para o Rafael")
    repo = _repo()
    t = next((x for x in await repo.trabalhos() if x.id == trabalho_id), None)
    if not t:
        raise _erro(404, "nao_encontrado", f"o trabalho {trabalho_id} não existe")
    if t.estado == estado:          # o estúdio repetiu a chamada: nada muda e o Rafael não recebe de novo
        return t.para_dict()
    if t.estado in FECHADOS:
        raise _erro(409, "estado", f"o trabalho {trabalho_id} já está como {t.estado}")
    post = next((p for p in await repo.posts() if p.id == t.post), None) if t.post else None
    agora = datetime.now(timezone.utc).isoformat()
    t.estado = estado
    if estado == "erro":
        t.erro, t.feito_em = mensagem, agora
    await repo.gravar_trabalho(t)
    if estado == "erro" and post and post.estado == "ajuste":
        # O ajuste não vai sair: a prévia anterior volta a valer e os botões dela funcionam.
        post.estado, post.atualizado_em = "revisao", agora
        await repo.gravar_post(post)
    texto = msg_estudio_comecou(t, post) if estado == "em_andamento" else msg_estudio_erro(t, post, mensagem)
    await request.app.state.redis.rpush(FILA, json.dumps({"tipo": "aviso", "op": None, "post": t.post, "texto": texto}))
    return t.para_dict()


@router.get("/posts")
async def listar_posts():
    return [{"id": p.id, "titulo": p.titulo, "estado": p.estado, "versao": p.versao, "agendado_para": p.agendado_para,
             "permalink": p.permalink} for p in await _repo().posts()]
