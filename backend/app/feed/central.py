"""O agente de feed ligado à central do WhatsApp (15/12/2026): fila, o que ele espera do Rafael e ferramentas.

Publicar e agendar só vão ao Instagram com FEED_PUBLICAR=true (app/feed/worker.py e app/feed/instagram.py);
desligado, só registram a decisão. Pedido de post novo (feed_criar) vira trabalho `criar` para o estúdio no PC.
"""
from __future__ import annotations

import json
import os
import uuid
from datetime import datetime, timedelta, timezone

from app.central.registro import Agente, Ferramenta
from app.feed import referencia
from app.feed.tipos import FINAIS, Trabalho
from app.feed.whatsapp import _prints, botao_id, ler_botao, nome_do_post, resumo

FILA = "feed:eventos"
CHAVE_ESPERANDO = "feed:esperando"
TTL_ESPERANDO = 7 * 86400
BRT = timezone(timedelta(hours=-3))
ESTADO = {"recebido": "prévia saindo", "revisao": "prévia esperando seu ok", "ajuste": "ajuste pedido, o estúdio está refazendo",
          "aprovado": "aprovado", "agendado": "agendado", "publicando": "publicando agora no Instagram", "publicado": "publicado",
          "descartado": "descartado", "erro": "parado com erro"}
ABERTOS = ("pendente", "em_andamento")   # trabalhos que o estúdio ainda tem a fazer
POST = {"type": "string", "description": "id do post, como aparece nas listas (ex.: endereco-a1)"}


def _repo():
    from app.db.supabase import get_supabase
    from app.feed.repo import RepoSupabase
    return RepoSupabase(get_supabase())


def _agora() -> datetime:
    return datetime.now(timezone.utc)


def _texto(x):
    return x.decode() if isinstance(x, bytes) else x


def publicacao_ligada() -> bool:
    return (os.environ.get("FEED_PUBLICAR") or "").strip().lower() == "true"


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


def quando(iso: str | None) -> str:
    """"18/12 às 19:00", no horário de Brasília."""
    try:
        return datetime.fromisoformat(iso).astimezone(BRT).strftime("%d/%m às %H:%M")
    except (TypeError, ValueError):
        return "data não lida"


def ha_quanto(iso: str, agora: datetime) -> str:
    try:
        minutos = max(int((agora - datetime.fromisoformat(iso)).total_seconds() // 60), 0)
    except (TypeError, ValueError):
        return "há pouco"
    if minutos < 1:
        return "agora há pouco"
    if minutos < 60:
        return f"há {minutos} min"
    if minutos < 48 * 60:
        return f"há {minutos // 60} h"
    return f"há {minutos // 1440} dias"


def _linha(p) -> str:
    estado = ESTADO.get(p.estado, p.estado)
    if p.estado == "agendado" and p.agendado_para:
        estado = f"agendado para {quando(p.agendado_para)}"
    return f"• {p.titulo}: {estado} (id {p.id})"


def _linha_trabalho(t, posts: dict, agora: datetime) -> str:
    p = posts.get(t.post)
    oque = f"ajuste em {nome_do_post(p)}" if t.tipo == "ajuste" and p else "post novo" if t.tipo == "criar" else f"ajuste no post {t.post}"
    espera = (t.referencia or {}).get("estado") if referencia.esperando(t) else None
    etapa = ("o estúdio já começou" if t.estado == "em_andamento" else "esperando o seu PC abrir o link de referência"
             if espera == "esperando_pc" else "esperando os prints do post de referência" if espera else "esperando o estúdio")
    return f"• {oque}: “{resumo(t.texto, 90)}”, {etapa}, pedido {ha_quanto(t.criado_em, agora)}"


async def _esperando(redis) -> list[str]:
    posts = await _repo().posts()
    out = [f"aprovação ou ajuste de {nome_do_post(p)} (id {p.id})" for p in posts if p.estado == "revisao"]
    if any(referencia.esperando(t) and (t.referencia or {}).get("estado") == "esperando_prints" for t in await _repo().trabalhos()):
        out.append("os prints do post de referência do post novo que ele pediu")
    e = await esperando_marcado(redis)
    if e and e.get("tipo") == "data":
        p = next((x for x in posts if x.id == e.get("post")), None)
        # Post que já saiu, foi descartado ou está indo ao ar não espera data nenhuma.
        if p and p.estado not in FINAIS and p.estado != "publicando":
            out.append(f"a data para agendar {nome_do_post(p)} (id {p.id})")
    return out


async def _em_andamento(redis) -> str:
    repo = _repo()
    posts = await repo.posts()
    partes = []
    abertos = [p for p in posts if p.estado not in FINAIS]
    if abertos:
        partes.append("\n".join(_linha(p) for p in abertos))
    fila = sorted((t for t in await repo.trabalhos() if t.estado in ABERTOS), key=lambda t: t.criado_em)
    if fila:
        por_id, agora = {p.id: p for p in posts}, _agora()
        partes.append("Na fila do estúdio:\n" + "\n".join(_linha_trabalho(t, por_id, agora) for t in fila))
    return "\n\n".join(partes) or "Nenhum post de feed andando agora."


async def _esperando_ok(redis) -> str:
    ps = [p for p in await _repo().posts() if p.estado == "revisao"]
    return "\n".join(_linha(p) for p in ps) or "Nenhum post de feed esperando o seu ok."


async def _criar(redis, pedido: str) -> str:
    pedido = (pedido or "").strip()
    if not pedido:
        return "Qual post de feed você quer? Diga o assunto ou mande o link de referência."
    repo, agora = _repo(), _agora()
    # Pedido antigo que ainda esperava prints e não recebeu nenhum: o pedido novo toma o lugar dele, sem aviso.
    for velho in await repo.trabalhos():
        r = velho.referencia or {}
        if referencia.esperando(velho) and not r.get("arquivos") and not r.get("midias"):
            velho.estado, velho.erro, velho.feito_em = "erro", "trocado por um pedido novo antes de a referência chegar", agora.isoformat()
            await repo.gravar_trabalho(velho)
    link = referencia.link_do_instagram(pedido)
    prints = await referencia.tirar_prints(redis, agora)
    ref = referencia.nova(link, prints, bool(link) and not prints and await referencia.leitor_ligado(redis, agora), agora)
    herdou = False
    if ref is None:
        ref = referencia.herdada(pedido, await repo.trabalhos(), agora)
        herdou = ref is not None
    # Grava direto (sem passar pela fila do robô): o estúdio enxerga o pedido mesmo com o robô ocupado com o blog.
    await repo.gravar_trabalho(Trabalho(id=uuid.uuid4().hex[:12], post=None, tipo="criar", texto=pedido, criado_em=agora.isoformat(), referencia=ref))
    anotado = f"Pedido de post novo anotado: “{resumo(pedido)}”."
    if herdou:
        return f"{anotado} Vou usar a mesma referência do seu pedido anterior; o estúdio desenha e a prévia chega aqui."
    if prints:
        return f"{anotado} Vou usar {'o print' if len(prints) == 1 else f'os {_prints(len(prints))}'} que você mandou como referência; o estúdio desenha e a prévia chega aqui."
    if ref and ref["estado"] == "esperando_pc":
        return f"{anotado} Vou abrir o post de referência pelo seu PC; se não der, peço os prints. Depois o estúdio desenha e a prévia chega aqui."
    if ref:
        return (f"{anotado} O seu PC está desligado, então não consigo abrir o link: me manda os prints das lâminas, na ordem. "
                "Quando parar de chegar print, o estúdio começa e a prévia chega aqui.")
    return f"{anotado} O estúdio vai desenhar e a prévia chega aqui."


async def _ajustar(redis, post: str, texto: str) -> str:
    await redis.rpush(FILA, json.dumps({"tipo": "ajuste", "op": None, "post": post, "texto": texto}))
    return f"Pedi o ajuste em {await _nome(post)}: “{texto}”. A nova prévia chega quando o estúdio refizer."


async def _agendar(redis, post: str, data: str) -> str:
    await redis.rpush(FILA, json.dumps({"tipo": "data", "op": None, "post": post, "texto": data}))
    return f"Mandei agendar {await _nome(post)} para {data}. A confirmação chega em seguida."


async def _publicar(redis, post: str) -> tuple[str, list[tuple[str, str]]]:
    pergunta = f"Confirma publicar {await _nome(post)} no Instagram agora?" if publicacao_ligada() else f"Confirma aprovar {await _nome(post)}?"
    return pergunta, [(botao_id("publicar", post), "Publicar")]


async def _descartar(redis, post: str) -> tuple[str, list[tuple[str, str]]]:
    return f"Confirma descartar {await _nome(post)}?", [(botao_id("descartar", post), "Descartar")]


def _evento(payload: str) -> dict | None:
    b = ler_botao(payload)
    return {"tipo": "botao", "op": b[0], "post": b[1], "texto": None} if b else None


async def _imagem(redis, media: str, mime: str | None) -> bool:
    """Imagem que o Rafael mandou: é print de referência. Fica guardada até entrar num pedido (o robô cuida do resto)."""
    await referencia.guardar_print(redis, media, mime, _agora())
    return True


def _ativo() -> bool:
    return (os.environ.get("FEED_ATIVO") or "").strip().lower() == "true"


AGENTE = Agente(
    id="feed", nome="Feed", emoji="🖼️", prefixo_botao="feed:",
    descricao="Cria e publica os posts de feed do Instagram do Café Canastra (carrossel e imagem única); nada sai sem o clique do Rafael.",
    fila=FILA, esperando=_esperando, evento_do_botao=_evento, ativo=_ativo, imagem=_imagem,
    ferramentas=[
        Ferramenta("feed_em_andamento", "Lista os posts de feed do Instagram que estão andando, em que etapa estão e o que está na fila "
                   "do estúdio (pedidos de post novo e de ajuste, com há quanto tempo esperam).", "consulta", executar=_em_andamento),
        Ferramenta("feed_esperando_ok", "Lista os posts de feed que esperam o ok do Rafael.", "consulta", executar=_esperando_ok),
        Ferramenta("feed_criar", "Pede um post de feed NOVO (carrossel ou imagem única) ao estúdio: um assunto, uma ideia ou um link de "
                   "referência para refazer do nosso jeito (\"faz um post sobre...\", \"faz um desse\"). Os prints que ele mandou antes entram sozinhos como referência. Use quando o pedido não "
                   "é sobre um post que já está nas listas. Para mudar um post que já existe, use feed_ajustar.", "reversivel", executar=_criar,
                   parametros={"type": "object", "properties": {"pedido": {"type": "string", "description": "o que o Rafael pediu, com as palavras dele, inteiro, incluindo o link se ele mandou um"}},
                               "required": ["pedido"]}),
        Ferramenta("feed_ajustar", "Pede um ajuste num post de feed que JÁ EXISTE e está nas listas (texto, lâmina, foto, capa, legenda "
                   "da prévia). Não cria post: para um post novo, use feed_criar.", "reversivel", executar=_ajustar,
                   parametros={"type": "object", "properties": {"post": POST, "texto": {"type": "string", "description": "o ajuste pedido, nas palavras do Rafael"}},
                               "required": ["post", "texto"]}),
        Ferramenta("feed_agendar", "Agenda a publicação de um post de feed para um dia e hora (precisa ser no futuro).", "reversivel", executar=_agendar,
                   parametros={"type": "object", "properties": {"post": POST, "data": {"type": "string", "description": "DD/MM HH:MM no horário de Brasília"}},
                               "required": ["post", "data"]}),
        Ferramenta("feed_publicar", "Publicar um post de feed no Instagram (pede confirmação com botão).", "sem_volta", botao=_publicar,
                   parametros={"type": "object", "properties": {"post": POST}, "required": ["post"]}),
        Ferramenta("feed_descartar", "Descartar um post de feed (pede confirmação com botão).", "sem_volta", botao=_descartar,
                   parametros={"type": "object", "properties": {"post": POST}, "required": ["post"]}),
    ],
)
