"""/api/agente-feed/* — consumido pelo estúdio de feed no PC do Rafael. Toda rota exige `X-Agente-Token`.

POST /posts       multipart: campo `meta` (JSON: id, titulo, tipo, linha, legenda, laudo) + arquivos prancha.png, 01.png...
GET  /trabalhos   os pedidos de ajuste pendentes, para o estúdio refazer
GET  /posts       os posts e o estado de cada um
"""
import json
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request

from app.feed.auth import exigir_token
from app.feed.recebimento import ErroRecebimento, receber_post

router = APIRouter(prefix="/api/agente-feed", tags=["agente-feed"], dependencies=[Depends(exigir_token)])
LIMITE_ARQUIVO = 10 * 1024 * 1024


def _repo():
    from app.db.supabase import get_supabase
    from app.feed.repo import RepoSupabase
    return RepoSupabase(get_supabase())


@router.post("/posts")
async def enviar_post(request: Request):
    form = await request.form()
    try:
        meta = json.loads(form.get("meta") or "")
    except (TypeError, ValueError):
        raise HTTPException(422, {"erro": "validacao", "mensagem": "campo meta ausente ou não é JSON"})
    arquivos: dict[str, bytes] = {}
    for nome, valor in form.multi_items():
        if nome == "meta" or not hasattr(valor, "read"):
            continue
        dados = await valor.read()
        if len(dados) > LIMITE_ARQUIVO:
            raise HTTPException(413, {"erro": "tamanho", "mensagem": f"{nome} passa de 10 MB"})
        arquivos[nome] = dados
    try:
        p = await receber_post(_repo(), meta, arquivos, datetime.now(timezone.utc))
    except ErroRecebimento as exc:
        raise HTTPException(422, {"erro": "validacao", "mensagem": str(exc)})
    return {"id": p.id, "versao": p.versao, "estado": p.estado, "laminas": len(p.laminas)}


@router.get("/trabalhos")
async def listar_trabalhos(estado: str = "pendente"):
    return [t.para_dict() for t in await _repo().trabalhos() if t.estado == estado]


@router.get("/posts")
async def listar_posts():
    return [{"id": p.id, "titulo": p.titulo, "estado": p.estado, "versao": p.versao, "agendado_para": p.agendado_para}
            for p in await _repo().posts()]
