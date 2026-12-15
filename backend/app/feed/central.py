"""O agente de feed ligado à central do WhatsApp (15/12/2026): fila, o que ele espera do Rafael e ferramentas.

Fatia 1: publicar e agendar só registram a decisão; nada vai ao Instagram.
"""
from __future__ import annotations

import json
import os

from app.central.registro import Agente, Ferramenta
from app.feed.tipos import FINAIS
from app.feed.whatsapp import botao_id, ler_botao, nome_do_post

FILA = "feed:eventos"
CHAVE_ESPERANDO = "feed:esperando"
TTL_ESPERANDO = 7 * 86400
ESTADO = {"recebido": "prévia saindo", "revisao": "prévia esperando seu ok", "ajuste": "ajuste pedido, o estúdio está refazendo",
          "aprovado": "aprovado", "agendado": "agendado", "descartado": "descartado", "erro": "parado com erro"}
POST = {"type": "string", "description": "id do post, como aparece nas listas (ex.: endereco-a1)"}


def _repo():
    from app.db.supabase import get_supabase
    from app.feed.repo import RepoSupabase
    return RepoSupabase(get_supabase())


def _texto(x):
    return x.decode() if isinstance(x, bytes) else x


async def marcar_esperando(redis, tipo: str, post: str | None) -> None:
    await redis.set(CHAVE_ESPERANDO, json.dumps({"tipo": tipo, "post": post}), ex=TTL_ESPERANDO)


async def esperando_marcado(redis) -> dict | None:
    v = _texto(await redis.get(CHAVE_ESPERANDO))
    return json.loads(v) if v else None


async def limpar_esperando(redis) -> None:
    await redis.delete(CHAVE_ESPERANDO)


async def _post(post_id: str):
    return next((p for p in await _repo().posts() if p.id == post_id), None)


async def _nome(post_id: str) -> str:
    p = await _post(post_id)
    return f"{nome_do_post(p)} (id {p.id})" if p else f"o post {post_id}"


def _linha(p) -> str:
    return f"• {p.titulo}: {ESTADO.get(p.estado, p.estado)} (id {p.id})"


async def _esperando(redis) -> list[str]:
    out = [f"aprovação ou ajuste de {nome_do_post(p)} (id {p.id})" for p in await _repo().posts() if p.estado == "revisao"]
    e = await esperando_marcado(redis)
    if e and e.get("tipo") == "data":
        out.append(f"a data para agendar {await _nome(e['post'])}")
    return out


async def _em_andamento(redis) -> str:
    abertos = [p for p in await _repo().posts() if p.estado not in FINAIS]
    return "\n".join(_linha(p) for p in abertos) or "Nenhum post de feed andando agora."


async def _esperando_ok(redis) -> str:
    ps = [p for p in await _repo().posts() if p.estado == "revisao"]
    return "\n".join(_linha(p) for p in ps) or "Nenhum post de feed esperando o seu ok."


async def _ajustar(redis, post: str, texto: str) -> str:
    await redis.rpush(FILA, json.dumps({"tipo": "ajuste", "op": None, "post": post, "texto": texto}))
    return f"Pedi o ajuste em {await _nome(post)}: “{texto}”. A nova prévia chega quando o estúdio refizer."


async def _agendar(redis, post: str, data: str) -> str:
    await redis.rpush(FILA, json.dumps({"tipo": "data", "op": None, "post": post, "texto": data}))
    return f"Mandei registrar o agendamento de {await _nome(post)} para {data}."


async def _publicar(redis, post: str) -> tuple[str, list[tuple[str, str]]]:
    return f"Confirma aprovar {await _nome(post)}?", [(botao_id("publicar", post), "Publicar")]


async def _descartar(redis, post: str) -> tuple[str, list[tuple[str, str]]]:
    return f"Confirma descartar {await _nome(post)}?", [(botao_id("descartar", post), "Descartar")]


def _evento(payload: str) -> dict | None:
    b = ler_botao(payload)
    return {"tipo": "botao", "op": b[0], "post": b[1], "texto": None} if b else None


def _ativo() -> bool:
    return (os.environ.get("FEED_ATIVO") or "").strip().lower() == "true"


AGENTE = Agente(
    id="feed", nome="Feed", emoji="🖼️", prefixo_botao="feed:",
    descricao="Cria os posts de feed do Instagram do Café Canastra (carrossel e imagem única); nada sai sem o clique do Rafael.",
    fila=FILA, esperando=_esperando, evento_do_botao=_evento, ativo=_ativo,
    ferramentas=[
        Ferramenta("feed_em_andamento", "Lista os posts de feed do Instagram que estão andando e em que etapa estão.", "consulta", executar=_em_andamento),
        Ferramenta("feed_esperando_ok", "Lista os posts de feed que esperam o ok do Rafael.", "consulta", executar=_esperando_ok),
        Ferramenta("feed_ajustar", "Pede um ajuste na prévia de um post de feed (texto, lâmina, foto, capa, legenda).", "reversivel", executar=_ajustar,
                   parametros={"type": "object", "properties": {"post": POST, "texto": {"type": "string", "description": "o ajuste pedido, nas palavras do Rafael"}},
                               "required": ["post", "texto"]}),
        Ferramenta("feed_agendar", "Registra o agendamento de um post de feed aprovado.", "reversivel", executar=_agendar,
                   parametros={"type": "object", "properties": {"post": POST, "data": {"type": "string", "description": "DD/MM HH:MM no horário de Brasília"}},
                               "required": ["post", "data"]}),
        Ferramenta("feed_publicar", "Aprovar um post de feed para publicar (pede confirmação com botão).", "sem_volta", botao=_publicar,
                   parametros={"type": "object", "properties": {"post": POST}, "required": ["post"]}),
        Ferramenta("feed_descartar", "Descartar um post de feed (pede confirmação com botão).", "sem_volta", botao=_descartar,
                   parametros={"type": "object", "properties": {"post": POST}, "required": ["post"]}),
    ],
)
