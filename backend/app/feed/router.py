"""/api/agente-feed/* — consumido pelo estúdio de feed (PC do Rafael ou VPS). Toda rota exige `X-Agente-Token`.
Contrato: central-claude/docs/agente-feed-contrato-api.md.

POST /posts                   multipart: campo `meta` (JSON: id, titulo, tipo, linha, legenda, laudo, trabalho?) + arquivos
                              prancha.png e, por lâmina, NN.png (prévia) e NN.jpg (o que vai para o Instagram)
GET  /trabalhos?estado=       o que o estúdio tem a fazer (ajuste ou post novo), do mais antigo ao mais novo
POST /trabalhos/{id}/estado   o estúdio avisa que começou (em_andamento) ou que não conseguiu (erro + mensagem)
GET  /posts                   os posts e o estado de cada um
GET  /referencias             o leitor do PC pergunta que links de referência há para abrir (e bate o ponto)
POST /trabalhos/{id}/referencia  o leitor devolve as lâminas (01.jpg...) e `meta` {legenda, autor}, ou `meta` {erro}

A API e o robô rodam em contêineres diferentes: esta rota não fala no WhatsApp. Ela grava e põe um aviso na fila
Redis `feed:eventos`; quem manda a mensagem ao Rafael é o robô (app/feed/worker.py).
"""
import json
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request

from app.feed import referencia
from app.feed.auth import exigir_token
from app.feed.recebimento import ErroRecebimento, receber_post
from app.feed.trabalhos import ErroTrabalho, mudar_estado

router = APIRouter(prefix="/api/agente-feed", tags=["agente-feed"], dependencies=[Depends(exigir_token)])
LIMITE_ARQUIVO = 10 * 1024 * 1024


def _repo():
    from app.db.supabase import get_supabase
    from app.feed.repo import RepoSupabase
    return RepoSupabase(get_supabase())


def _agora() -> datetime:
    return datetime.now(timezone.utc)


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
    # Quem espera a referência (PC ou prints) ainda não é trabalho para estúdio nenhum.
    return [t.para_dict() for t in sorted(await _repo().trabalhos(), key=lambda t: t.criado_em)
            if t.estado == estado and not referencia.esperando(t)]


@router.post("/trabalhos/{trabalho_id}/estado")
async def mudar_estado_do_trabalho(trabalho_id: str, request: Request):
    try:
        corpo = await request.json()
    except ValueError:
        corpo = None
    if not isinstance(corpo, dict):
        raise _erro(422, "validacao", "o corpo precisa ser um objeto JSON com o campo estado")
    try:
        # A mesma função que o estúdio da VPS chama direto (app/feed/estudio/servico.py).
        t = await mudar_estado(_repo(), request.app.state.redis, trabalho_id, corpo.get("estado"), str(corpo.get("mensagem") or ""))
    except ErroTrabalho as exc:
        raise _erro(exc.status, exc.codigo, exc.mensagem)
    return t.para_dict()


@router.get("/posts")
async def listar_posts():
    return [{"id": p.id, "titulo": p.titulo, "estado": p.estado, "versao": p.versao, "agendado_para": p.agendado_para,
             "permalink": p.permalink} for p in await _repo().posts()]


@router.get("/referencias")
async def listar_referencias(request: Request):
    await referencia.bater_ponto(request.app.state.redis, _agora())
    return referencia.para_o_pc(await _repo().trabalhos())


@router.post("/trabalhos/{trabalho_id}/referencia")
async def receber_referencia(trabalho_id: str, request: Request):
    form = await request.form()
    try:
        meta = json.loads(form.get("meta") or "{}")
    except (TypeError, ValueError):
        raise _erro(422, "validacao", "campo meta não é JSON")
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
        t = await referencia.receber_do_pc(_repo(), request.app.state.redis, trabalho_id, meta, arquivos, _agora())
    except ErroTrabalho as exc:
        raise _erro(exc.status, exc.codigo, exc.mensagem)
    return {"trabalho": t.id, "estado": t.referencia["estado"], "imagens": len(t.referencia.get("arquivos") or [])}
