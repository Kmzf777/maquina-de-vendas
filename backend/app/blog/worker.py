"""O robô do blog, autônomo, no serviço `blog` da VPS (python -m app.blog.worker).

A cada volta (20 s):
1. consome a fila `blog:eventos` (cliques e textos do Rafael desviados pelo webhook);
2. (a janela de 24 h, o pulso e as mensagens guardadas agora são da central: app/central/worker.py);
3. uma vez por dia, a partir das 7h (Brasília): coleta das três redes, avaliação dos vídeos novos (afiliado,
   produto e promoção não viram guia; desde 10/12/2026 o Gemini assiste cada vídeo), seleção → um post por vídeo de
   curiosidade (vídeo novo na hora, acervo um por dia) e uma proposta de guia por tema com 3+ vídeos; uma vez por semana, um "em alta" do mundo do
   café; e, se o blog está há 3 dias sem post, uma receita (decisões do Rafael, 06/12/2026; sem programação fixa);
4. avança UM guia em etapa automática (transcrição, pesquisa, esboço, redação) e manda o resultado no WhatsApp;
5. agendados cuja hora chegou viram publicados.
Liga com BLOG_ATIVO=true. Nada é publicado sem o clique do Rafael.
Pausado (app/blog/central.py): não coleta, não propõe e não avança; cliques e agendados continuam.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from datetime import datetime, timedelta, timezone

import redis.asyncio as aioredis

from app.blog import central as blog_central
from app.central import config as central_config, janela
from app.blog.avaliacao import LOTE as LOTE_AVALIACAO, aplicar_avaliacoes, aplicar_leitura, herdar_avaliacao, para_assistir, para_avaliar
from app.blog.coleta import coletar_videos
from app.blog.custos import Medidor, cotacao, texto_custo_guia, texto_resumo_mes
from app.blog.em_alta import filtrar_em_alta, precisa_em_alta
from app.blog.receitas import escolher_receita, precisa_receita
from app.blog.fluxo import FluxoBlog
from app.blog.previa import html_previa
from app.blog.regras import montar_corpo
from app.blog.selecao import propor_guias, propor_posts_de_video
from app.blog.temas import tema_por_id
from app.blog.tipos import AUTOMATICOS, Guia, Proposta
from app.blog.whatsapp import msg_aceito, msg_erro, msg_esboco, msg_proposta, msg_revisao, nome_do_post

logger = logging.getLogger(__name__)
BRT = timezone(timedelta(hours=-3))
VOLTA_S = 20
CHAVE_SELECAO = "blog:selecao:ultima"
ASSISTIR_POR_DIA = 60  # o acervo inteiro (43 vídeos em 10/12/2026) cabe num dia; o resto fica para o seguinte


def ler_data(texto: str, agora: datetime) -> datetime | None:
    """"DD/MM HH:MM" (ou DD/MM/AAAA HH:MM) no horário de Brasília. Sem ano: a próxima ocorrência."""
    m = re.fullmatch(r"\s*(\d{1,2})/(\d{1,2})(?:/(\d{4}))?\s+(\d{1,2})[:h](\d{2})\s*", texto or "")
    if not m:
        return None
    d, mes, ano, h, mi = (int(x) if x else None for x in m.groups())
    try:
        base = agora.astimezone(BRT)
        q = datetime(ano or base.year, mes, d, h, mi, tzinfo=BRT)
        if ano is None and q <= agora:
            q = q.replace(year=q.year + 1)
        return q
    except ValueError:
        return None


class Robo:
    def __init__(self, *, redis, fluxo: FluxoBlog, mensageiro: janela.Mensageiro, repo, fontes, navegador=None,
                 transcritor=None, autor: str = "Rafael", agora=None, agente=None):
        self.redis, self.fluxo, self.m, self.repo, self.fontes = redis, fluxo, mensageiro, repo, fontes
        self.navegador, self.transcritor, self.autor = navegador, transcritor, autor
        self.medidor = getattr(agente, "medidor", None)
        self.agente = agente  # avalia vídeos e busca o "em alta" (sem ele, essas duas etapas ficam paradas)
        self._agora = agora or (lambda: datetime.now(timezone.utc))

    # ── mensagens ──

    async def _mostrar(self, g: Guia) -> None:
        if g.estado == "esboco" and g.briefing:
            await self.m.botoes(*msg_esboco(g))
            await blog_central.marcar_esperando(self.redis, "ajuste", g.id)
        elif g.estado == "revisao" and g.rascunho:
            if self.navegador:
                try:
                    vs = await self.fluxo._videos_do(g)
                    corpo = montar_corpo(g.rascunho.corpo_html, self.autor, [(v.url, v.rede) for v in vs], self._agora().isoformat())
                    t = tema_por_id(g.tema)
                    png = await self.navegador.foto_html(html_previa(g.rascunho, corpo, self.autor, t.pilar if t else None))
                    await self.m.imagem(png, f"Prévia: {g.rascunho.titulo}")
                except Exception:  # noqa: BLE001 — sem foto, o link do admin basta
                    logger.exception("[BLOG] foto da prévia falhou")
            await self.m.botoes(*msg_revisao(g, custo=await self._texto_custo(g.id)))
            await blog_central.marcar_esperando(self.redis, "ajuste", g.id)
        elif g.estado == "erro":
            await self.m.botoes(*msg_erro(g))

    async def _cotacao(self) -> float:
        return await cotacao()

    async def _texto_custo(self, guia_id: str) -> str | None:
        if not self.medidor:
            return None
        return texto_custo_guia(await self.medidor.resumo_guia(guia_id), await self._cotacao())

    async def resumo_de_custos(self) -> None:
        """No dia 1, a partir das 8h, o resumo de custos do mês que fechou (uma vez)."""
        if not self.medidor:
            return
        agora = self._agora().astimezone(BRT)
        if agora.day != 1 or agora.hour < 8:
            return
        anterior = (agora.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
        chave = f"blog:custos:resumo:{anterior}"
        if await self.redis.get(chave):
            return
        await self.redis.set(chave, "1")
        publicados = sum(1 for g in await self.repo.guias() if g.estado == "publicado" and (g.publicado_em or "")[:7] == anterior)
        await self.m.texto(texto_resumo_mes(anterior, await self.medidor.resumo_mes(anterior, central=False), publicados, await self._cotacao()))

    # ── eventos do Rafael ──

    async def tratar(self, ev: dict) -> None:
        tipo, op, gid, texto = ev.get("tipo"), ev.get("op"), ev.get("guia"), ev.get("texto")
        f = self.fluxo
        if tipo == "pulso":
            return
        if tipo == "ajuste":
            await blog_central.limpar_esperando(self.redis)
            r = await f.ajustar(gid, texto or "")
            await self.m.texto(("↪️ " if r.ok else "⚠️ ") + r.texto)
            return
        if tipo == "data":
            quando = ler_data(texto or "", self._agora())
            if not quando:
                await blog_central.marcar_esperando(self.redis, "data", gid)
                await self.m.texto("Não entendi a data. Escreva assim: 10/12 09:00 (horário de Brasília).")
                return
            r = await f.agendar(gid, quando)
            if r.ok:
                await blog_central.limpar_esperando(self.redis)
            await self.m.texto(("📅 " if r.ok else "⚠️ ") + r.texto)
            if not r.ok:
                await blog_central.marcar_esperando(self.redis, "ajuste", gid)
            return
        if tipo != "botao":
            return
        if op == "agendar":
            await blog_central.marcar_esperando(self.redis, "data", gid)
            await self.m.texto("Quando publico? Escreva o dia e a hora, por exemplo: 10/12 09:00 (horário de Brasília).")
            return
        acoes = {"fazer": f.aceitar, "esboco": f.aprovar_esboco, "publicar": f.publicar, "descartar": f.descartar, "denovo": f.tentar_de_novo}
        if op == "nao":
            r = await f.descartar(gid)
            await self.m.texto("Ok, fica para depois (o tema volta em 60 dias)." if r.ok else "⚠️ " + r.texto)
            return
        if op in acoes:
            r = await acoes[op](gid)
            g = await f.guia(gid)
            if r.ok and op == "fazer" and g:
                await self.m.texto(msg_aceito(g))
            else:
                await self.m.texto(("✅ " if r.ok else "⚠️ ") + r.texto + (f" ({nome_do_post(g)})" if g else ""))
            if not r.ok and op == "publicar":
                await blog_central.marcar_esperando(self.redis, "ajuste", gid)

    async def consumir_eventos(self) -> int:
        n = 0
        while True:
            bruto = await self.redis.lpop(blog_central.FILA)
            if not bruto:
                return n
            n += 1
            try:
                await self.tratar(json.loads(bruto))
            except Exception:  # noqa: BLE001
                logger.exception("[BLOG] evento falhou: %s", bruto)
                await self.m.texto("⚠️ Não consegui fazer isso agora; tente de novo daqui a pouco.")

    # ── relógio ──

    async def selecao_diaria(self) -> None:
        agora_brt = self._agora().astimezone(BRT)
        hoje = agora_brt.date().isoformat()
        if agora_brt.hour < int(os.environ.get("BLOG_HORA_COLETA") or 7) or await self.redis.get(CHAVE_SELECAO) == hoje:
            return
        await self.redis.set(CHAVE_SELECAO, hoje)
        r = await coletar_videos(self.repo, self.fontes)
        logger.info("[BLOG] coleta: %s", r)
        await self.avaliar_novos()
        videos = await self.repo.videos()
        # Curiosidade vira post de um vídeo só (Rafael, 10/12/2026); os guias de 3+ vídeos continuam.
        for p in propor_posts_de_video(videos, await self.repo.guias(), self._agora()):
            await self._propor(p, videos)
        for p in propor_guias(videos, await self.repo.guias(), self._agora()):
            await self._propor(p, videos)
        await self.em_alta_da_semana()
        await self.receita_se_parado()

    async def _propor(self, p, videos) -> None:
        g = await self.fluxo.criar_guia(p)
        vs = [(v.url, v.rede, v.views) for v in videos if v.id in p.videos]
        await self.m.botoes(*msg_proposta(g, vs))

    async def avaliar_novos(self) -> int:
        """Cada vídeo novo ganha tipo e nota (só uma vez); afiliado/produto/promoção ficam fora dos guias. O mesmo vídeo
        em várias redes é avaliado uma vez só e a avaliação vai para os irmãos."""
        if not self.agente:
            return 0
        n = await self._herdar_avaliacoes()
        # O Gemini assiste o vídeo (Rafael, 10/12/2026); a legenda sozinha só para o que não deu para baixar.
        if hasattr(self.agente, "assistir"):
            for v in para_assistir(await self.repo.videos())[:ASSISTIR_POR_DIA]:
                try:
                    lido = aplicar_leitura(v, await self.agente.assistir(v))
                except Exception:  # noqa: BLE001 — sem o vídeo, fica a avaliação pela legenda
                    logger.exception("[BLOG] não consegui assistir %s", v.url)
                    continue
                await self.repo.gravar_videos([lido])
                n += 1 + await self._herdar_avaliacoes()
        pendentes = para_avaliar(await self.repo.videos())
        for i in range(0, len(pendentes), LOTE_AVALIACAO):
            lote = pendentes[i:i + LOTE_AVALIACAO]
            try:
                mudados = aplicar_avaliacoes(lote, await self.agente.avaliar_videos(lote))
            except Exception:  # noqa: BLE001 — sem avaliação, o vídeo só espera o próximo dia
                logger.exception("[BLOG] avaliação dos vídeos falhou")
                continue
            await self.repo.gravar_videos(mudados)
            n += len(mudados)
        return n + await self._herdar_avaliacoes()

    async def _herdar_avaliacoes(self) -> int:
        herdados = herdar_avaliacao(await self.repo.videos())
        if herdados:
            await self.repo.gravar_videos(herdados)
        return len(herdados)

    async def em_alta_da_semana(self) -> None:
        guias = await self.repo.guias()
        if not self.agente or not precisa_em_alta(guias, self._agora()):
            return
        try:
            candidatos = await self.agente.buscar_em_alta()
        except Exception:  # noqa: BLE001
            logger.exception("[BLOG] busca do em alta falhou")
            return
        cobertos = [g.assunto for g in guias if g.tipo == "em_alta" and g.assunto]
        bons = filtrar_em_alta(candidatos, cobertos)
        if bons:
            c = bons[0]
            await self._propor(Proposta(tema="em-alta", tipo="em_alta", videos=[], assunto=c.assunto, fontes=c.fontes), [])

    async def receita_se_parado(self) -> None:
        guias = await self.repo.guias()
        if not precisa_receita(guias, self._agora()):
            return
        videos = await self.repo.videos()
        p = escolher_receita(videos, guias)
        if p:
            await self._propor(p, videos)

    async def volta(self) -> None:
        await self.consumir_eventos()
        await self.resumo_de_custos()
        if not await blog_central.pausado(self.redis):
            await self.selecao_diaria()
            andando = next((g for g in await self.repo.guias() if g.estado in AUTOMATICOS), None)
            if andando:
                g = await self.fluxo.avancar(andando.id)
                if g.estado not in AUTOMATICOS:
                    if self.transcritor:
                        self.transcritor.soltar()
                    await self._mostrar(g)
        for gid in await self.fluxo.verificar_agendados():
            g = await self.fluxo.guia(gid)
            await self.m.texto(f"📣 Publicado como agendado: {g.artigo_url if g else gid}")


def montar(redis) -> Robo:
    """Monta tudo a partir do ambiente do serviço `blog`."""
    from app.blog.agente import Agente
    from app.blog.fontes import Instagram, YouTube, listar_tiktok
    from app.blog.navegador import Navegador
    from app.blog.repo import RepoSupabase
    from app.blog.shopify import ClienteShopify
    from app.blog.transcricao import TranscritorWhisper, baixar
    from app.channels.service import get_channel, get_active_channel
    from app.db.supabase import get_supabase
    from app.whatsapp.registry import get_provider

    e = os.environ.get
    canal = get_channel(e("BLOG_CHANNEL_ID")) if e("BLOG_CHANNEL_ID") else get_active_channel()
    if not canal:
        raise RuntimeError("nenhum canal ativo do WhatsApp para o robô do blog")
    provider = get_provider(canal)
    admin = central_config.admin()
    if not admin:
        raise RuntimeError("defina CENTRAL_ADMIN_PHONE (ou BLOG_ADMIN_PHONE)")
    repo = RepoSupabase(get_supabase())
    ig = Instagram(e("META_IG_TOKEN"), e("META_IG_USER_ID")) if e("META_IG_TOKEN") and e("META_IG_USER_ID") else None
    yt = YouTube(client_id=e("YOUTUBE_CLIENT_ID"), client_secret=e("YOUTUBE_CLIENT_SECRET"), refresh_token=e("YOUTUBE_REFRESH_TOKEN"),
                 api_key=e("YOUTUBE_API_KEY"), canal_id=e("YOUTUBE_CANAL_ID"))
    fontes = [("tiktok", listar_tiktok)]
    if ig:
        fontes.insert(0, ("instagram", ig.listar))
    if yt.pode_editar or (yt.api_key and yt.canal_id):
        fontes.insert(1, ("youtube", yt.listar))
    shopify = ClienteShopify(e("SHOPIFY_LOJA"), e("SHOPIFY_CLIENT_ID"), e("SHOPIFY_CLIENT_SECRET")) \
        if e("SHOPIFY_LOJA") and e("SHOPIFY_CLIENT_ID") and e("SHOPIFY_CLIENT_SECRET") else None
    navegador = Navegador()
    transcritor = TranscritorWhisper(ig.media_url if ig else None)
    agente = Agente(navegador, medidor=Medidor(repo), baixar=lambda v, pasta: baixar(v, pasta, ig.media_url if ig else None))
    autor = e("BLOG_AUTOR") or "Rafael"
    fluxo = FluxoBlog(repo=repo, shopify=shopify, youtube=yt if yt.pode_editar else None, redator=agente, transcritor=transcritor,
                      pesquisador=agente, loja=e("SHOPIFY_LOJA") or "", dominio=e("BLOG_DOMINIO") or "cafecanastra.com", autor=autor)
    template = e("CENTRAL_TEMPLATE_JANELA") or e("BLOG_TEMPLATE_JANELA")
    parametros = e("CENTRAL_TEMPLATE_PARAMETROS") or e("BLOG_TEMPLATE_PARAMETROS") or ""
    m = janela.Prefixado(janela.Mensageiro(redis, provider, admin, template, medidor=agente.medidor,
                                           parametros=[x.strip() for x in parametros.split(",") if x.strip()]),
                         blog_central.AGENTE.rotulo)
    faltando = [n for n, ok in [("Shopify", shopify), ("Instagram", ig), ("YouTube com OAuth", yt.pode_editar), ("modelo de mensagem", template)] if not ok]
    if faltando:
        logger.warning("[BLOG] subiu sem: %s", ", ".join(faltando))
    return Robo(redis=redis, fluxo=fluxo, mensageiro=m, repo=repo, fontes=fontes, navegador=navegador, transcritor=transcritor,
                autor=autor, agente=agente)


async def principal() -> None:
    from app.config import settings
    redis = aioredis.from_url(settings.redis_url, decode_responses=True)
    robo = montar(redis)
    logger.info("[BLOG] robô do blog no ar")
    # O agente de feed mora neste serviço (a VPS não tem memória para mais um): app/feed/worker.py.
    from app.feed import worker as feed_worker
    feed = None
    if feed_worker.ativo():
        try:
            feed = feed_worker.montar(redis)
            logger.info("[FEED] agente de feed no ar")
        except Exception:  # noqa: BLE001 — o feed nunca derruba o blog
            logger.exception("[FEED] não subiu")
    while True:
        try:
            await robo.volta()
        except Exception:  # noqa: BLE001 — o relógio nunca morre
            logger.exception("[BLOG] volta falhou")
        if feed:
            try:
                await feed.volta()
            except Exception:  # noqa: BLE001
                logger.exception("[FEED] volta falhou")
        await asyncio.sleep(VOLTA_S)


if __name__ == "__main__":
    from app.logging_setup import setup_logging
    from app.observability import init_sentry

    setup_logging()
    init_sentry()
    if (os.environ.get("BLOG_ATIVO") or "").lower() != "true":
        logger.warning("[BLOG] BLOG_ATIVO não é true: o robô do blog fica parado")
        asyncio.run(asyncio.Event().wait())  # parado, sem reiniciar em loop no Swarm
    asyncio.run(principal())
