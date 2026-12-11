"""O robô do blog ligado à central (11/12/2026): fila, o que ele espera do Rafael, pausa e ferramentas.

O worker do blog marca o que espera (ajuste de um guia, data para agendar) e a central decide para onde vai o texto.
Pausado: o robô não coleta, não propõe e não avança guias; agendados continuam saindo e os cliques continuam valendo.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone

from app.blog.tipos import ESTADOS_FINAIS
from app.blog.whatsapp import botao_id, ler_botao, nome_do_post
from app.central.registro import Agente, Ferramenta

FILA = "blog:eventos"
CHAVE_ESPERANDO = "blog:esperando"
CHAVE_PAUSADO = "blog:pausado"
TTL_ESPERANDO = 7 * 86400
BRT = timezone(timedelta(hours=-3))
ESPERANDO_OK = ("proposto", "esboco", "revisao", "erro")
ESTADO = {"proposto": "proposta esperando seu ok", "transcrevendo": "transcrevendo os vídeos", "pesquisando": "pesquisando",
          "esbocando": "escrevendo o esboço", "esboco": "esboço esperando seu ok", "redigindo": "escrevendo o texto",
          "revisao": "prévia esperando seu ok", "agendado": "agendado", "erro": "parado com erro"}
GUIA = {"type": "string", "description": "id do guia, como aparece nas listas (ex.: cafe-coado-k3x9)"}


def _repo():
    from app.blog.repo import RepoSupabase
    from app.db.supabase import get_supabase
    return RepoSupabase(get_supabase())


def _texto(x):
    return x.decode() if isinstance(x, bytes) else x


async def marcar_esperando(redis, tipo: str, guia: str | None) -> None:
    """O blog espera do Rafael: `ajuste` (texto sobre o esboço/prévia) ou `data` (quando publicar)."""
    await redis.set(CHAVE_ESPERANDO, json.dumps({"tipo": tipo, "guia": guia}), ex=TTL_ESPERANDO)


async def esperando_marcado(redis) -> dict | None:
    v = _texto(await redis.get(CHAVE_ESPERANDO))
    return json.loads(v) if v else None


async def limpar_esperando(redis) -> None:
    await redis.delete(CHAVE_ESPERANDO)


async def pausado(redis) -> bool:
    return bool(await redis.get(CHAVE_PAUSADO))


async def _nome(guia_id: str) -> str:
    g = next((x for x in await _repo().guias() if x.id == guia_id), None)
    return f"{nome_do_post(g)} (id {g.id})" if g else f"o guia {guia_id}"


async def _esperando(redis) -> list[str]:
    out = []
    e = await esperando_marcado(redis)
    if e:
        nome = await _nome(e["guia"]) if e.get("guia") else "o post"
        out.append(f"a data para agendar {nome}" if e["tipo"] == "data" else f"ajuste ou aprovação de {nome}")
    if await pausado(redis):
        out.append("o blog está pausado")
    return out


def _linha(g) -> str:
    return f"• {nome_do_post(g)}: {ESTADO.get(g.estado, g.estado)} (id {g.id})"


async def _em_andamento(redis) -> str:
    abertos = [g for g in await _repo().guias() if g.estado not in ESTADOS_FINAIS]
    linhas = [_linha(g) for g in abertos] or ["Nenhum post andando agora."]
    if await pausado(redis):
        linhas.append("⏸️ O blog está pausado.")
    return "\n".join(linhas)


async def _esperando_ok(redis) -> str:
    gs = [g for g in await _repo().guias() if g.estado in ESPERANDO_OK]
    return "\n".join(_linha(g) for g in gs) or "Nada esperando o seu ok."


async def _pausar(redis) -> str:
    await redis.set(CHAVE_PAUSADO, "1")
    return "Pausei. Não coleto, não proponho e não avanço posts até você pedir para retomar. Os agendados continuam saindo."


async def _retomar(redis) -> str:
    await redis.delete(CHAVE_PAUSADO)
    return "Retomei."


async def _ajustar(redis, guia: str, texto: str) -> str:
    await redis.rpush(FILA, json.dumps({"tipo": "ajuste", "op": None, "guia": guia, "texto": texto}))
    return f"Pedi o ajuste em {await _nome(guia)}: “{texto}”. Aviso quando a nova versão ficar pronta."


async def _agendar(redis, guia: str, data: str) -> str:
    await redis.rpush(FILA, json.dumps({"tipo": "data", "op": None, "guia": guia, "texto": data}))
    return f"Mandei agendar {await _nome(guia)} para {data}."


async def _publicar(redis, guia: str) -> tuple[str, list[tuple[str, str]]]:
    return f"Confirma publicar {await _nome(guia)}?", [(botao_id("publicar", guia), "Publicar agora")]


async def _descartar(redis, guia: str) -> tuple[str, list[tuple[str, str]]]:
    return f"Confirma descartar {await _nome(guia)}?", [(botao_id("descartar", guia), "Descartar")]


async def _custo_do_mes(redis, mes: str | None = None) -> str:
    from app.blog import custos
    mes = mes or datetime.now(BRT).strftime("%Y-%m")
    repo = _repo()
    r = await custos.Medidor(repo).resumo_mes(mes, central=False)
    publicados = sum(1 for g in await repo.guias() if g.estado == "publicado" and (g.publicado_em or "")[:7] == mes)
    return custos.texto_resumo_mes(mes, r, publicados, await custos.cotacao())


def _evento(payload: str) -> dict | None:
    b = ler_botao(payload)
    return {"tipo": "botao", "op": b[0], "guia": b[1], "texto": None} if b else None


def _ativo() -> bool:
    return (os.environ.get("BLOG_ATIVO") or "").strip().lower() == "true"


AGENTE = Agente(
    id="blog", nome="Blog", emoji="📝", prefixo_botao="blog:",
    descricao="Escreve e publica os posts do blog do Café Canastra a partir dos vídeos das redes; nada sai sem o clique do Rafael.",
    fila=FILA, esperando=_esperando, evento_do_botao=_evento, ativo=_ativo,
    ferramentas=[
        Ferramenta("blog_em_andamento", "Lista os posts do blog que estão andando e em que etapa estão.", "consulta", executar=_em_andamento),
        Ferramenta("blog_esperando_ok", "Lista os posts do blog que esperam o ok do Rafael.", "consulta", executar=_esperando_ok),
        Ferramenta("blog_pausar", "Pausa o robô do blog (não coleta, não propõe, não avança).", "reversivel", executar=_pausar),
        Ferramenta("blog_retomar", "Retoma o robô do blog depois de uma pausa.", "reversivel", executar=_retomar),
        Ferramenta("blog_ajustar", "Pede um ajuste no esboço ou na prévia de um post (também serve para pedir outra versão).",
                   "reversivel", executar=_ajustar,
                   parametros={"type": "object", "properties": {"guia": GUIA, "texto": {"type": "string", "description": "o ajuste pedido, nas palavras do Rafael"}},
                               "required": ["guia", "texto"]}),
        Ferramenta("blog_agendar", "Agenda a publicação de um post aprovado.", "reversivel", executar=_agendar,
                   parametros={"type": "object", "properties": {"guia": GUIA, "data": {"type": "string", "description": "DD/MM HH:MM no horário de Brasília"}},
                               "required": ["guia", "data"]}),
        Ferramenta("blog_publicar", "Publicar um post agora (pede confirmação com botão).", "sem_volta", botao=_publicar,
                   parametros={"type": "object", "properties": {"guia": GUIA}, "required": ["guia"]}),
        Ferramenta("blog_descartar", "Descartar um post (pede confirmação com botão).", "sem_volta", botao=_descartar,
                   parametros={"type": "object", "properties": {"guia": GUIA}, "required": ["guia"]}),
        Ferramenta("blog_custo_do_mes", "Quanto o robô do blog gastou num mês.", "consulta", executar=_custo_do_mes,
                   parametros={"type": "object", "properties": {"mes": {"type": "string", "description": "AAAA-MM; vazio = mês atual"}}}),
    ],
)
