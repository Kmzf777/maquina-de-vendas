"""O fluxo de um guia, de proposta a publicado. Cada método grava o estado antes de devolver, então o worker que
cai no meio retoma da última etapa gravada (`avancar` é idempotente por estado).

  proposto ─Fazer guia→ transcrevendo → pesquisando → esbocando → esboco ─Aprovar→ redigindo → revisao
  revisao ─Publicar→ publicado · ─Agendar→ agendado → (hora chega) publicado
  esboco/revisao ─texto do Rafael (ajuste)→ esbocando/redigindo · Descartar → descartado

Nada é publicado sem o clique do Rafael, e nunca com [VERIFICAR], Medeiros, saúde, preço ou CMV no texto da loja.
"""
from __future__ import annotations

import logging
import secrets
from datetime import datetime, timezone
from typing import Callable, Protocol

from app.blog.coleta import reclassificar
from app.blog.grupos import grupos, representante
from app.blog.regras import contar_verificar, descrever, montar_corpo, problemas_do_texto, trechos_copiados, validar_rascunho
from app.blog.shopify import ErroShopify, entrada_artigo, url_admin_artigo, url_publica_artigo
from app.blog.temas import tema_por_id
from app.blog.tipos import AUTOMATICOS, ESTADOS_FINAIS, Briefing, Guia, Proposta, Rascunho, Resultado, Video

logger = logging.getLogger(__name__)
ORDEM_REDE = {"youtube": 0, "instagram": 1, "tiktok": 2}


class Redator(Protocol):
    async def briefing(self, g: Guia, videos: list[Video]) -> Briefing: ...
    async def rascunho(self, g: Guia, videos: list[Video], ajustes: list[str]) -> Rascunho: ...


class Pesquisador(Protocol):
    async def pesquisar(self, g: Guia, videos: list[Video]) -> str: ...


class Transcritor(Protocol):
    async def transcrever(self, v: Video) -> tuple[str, list]: ...


class FluxoBlog:
    def __init__(self, *, repo, shopify, youtube, redator: Redator, transcritor: Transcritor, pesquisador: Pesquisador,
                 loja: str, dominio: str, autor: str, agora: Callable[[], datetime] | None = None):
        self.repo, self.shopify, self.youtube = repo, shopify, youtube
        self.redator, self.transcritor, self.pesquisador = redator, transcritor, pesquisador
        self.loja, self.dominio, self.autor = loja, dominio, autor
        self._agora = agora or (lambda: datetime.now(timezone.utc))

    def _iso(self) -> str:
        return self._agora().isoformat()

    async def guia(self, id_: str) -> Guia | None:
        return next((g for g in await self.repo.guias() if g.id == id_), None)

    async def _salvar(self, g: Guia, **mud) -> Guia:
        novo = g.copiar(**mud, atualizado_em=self._iso())
        await self.repo.gravar_guia(novo)
        return novo

    async def _videos_do(self, g: Guia) -> list[Video]:
        """Os vídeos do guia, um por conteúdo: irmãos do mesmo vídeo em outra rede (grupos.py) viram o representante
        (YouTube, senão o de mais views), mesmo em guia antigo que listou os dois."""
        todos = await self.repo.videos()
        do_grupo = {v.id: gr for gr in grupos(todos) for v in gr}
        r: list[Video] = []
        for i in g.videos:
            if i in do_grupo:
                rep = representante(do_grupo[i])
                if rep not in r:
                    r.append(rep)
        return r

    async def criar_guia(self, p: Proposta) -> Guia:
        id_ = f"{p.tema[:28]}-{secrets.token_hex(3)}"
        # tema de em alta e de receita: "em-alta" / "receitas" (o pilar); o assunto vai em `assunto`.
        orig = await self.guia(p.guia_id) if p.tipo == "atualizacao" and p.guia_id else None
        agora = self._iso()
        g = Guia(
            id=id_, tema=p.tema, tipo=p.tipo, estado="proposto",
            videos=[*orig.videos, *[v for v in p.videos if v not in orig.videos]] if orig else list(p.videos),
            criado_em=agora, atualizado_em=agora,
            briefing=orig.briefing if orig else None,
            artigo_id=orig.artigo_id if orig else None, artigo_url=orig.artigo_url if orig else None,
            admin_url=orig.admin_url if orig else None, youtube_ok=list(orig.youtube_ok) if orig else [],
            assunto=p.assunto, fontes=list(p.fontes),
        )
        await self.repo.gravar_guia(g)
        return g

    async def _exigir(self, id_: str, estados: tuple[str, ...]) -> Guia | Resultado:
        g = await self.guia(id_)
        if not g:
            return Resultado(False, "Guia não encontrado.")
        if g.estado not in estados:
            return Resultado(False, f'O guia está em "{g.estado}"; isso não vale agora.')
        return g

    async def aceitar(self, id_: str) -> Resultado:
        g = await self._exigir(id_, ("proposto",))
        if isinstance(g, Resultado):
            return g
        await self._salvar(g, estado="transcrevendo")
        return Resultado(True, "Guia aceito: vou transcrever os vídeos e pesquisar o tema.")

    async def avancar(self, id_: str) -> Guia:
        """Roda as etapas automáticas até parar numa que espera o Rafael (esboco, revisao) ou dar erro."""
        g = await self.guia(id_)
        if not g:
            raise ValueError(f"guia {id_} não existe")
        try:
            if g.estado == "transcrevendo":
                g = await self._transcrever(g)
            if g.estado == "pesquisando":
                g = await self._salvar(g, estado="esbocando", pesquisa=await self.pesquisador.pesquisar(g, await self._videos_do(g)))
            if g.estado == "esbocando":
                g = await self._salvar(g, estado="esboco", briefing=await self.redator.briefing(g, await self._videos_do(g)))
            if g.estado == "redigindo":
                g = await self._redigir(g)
        except Exception as e:  # noqa: BLE001 — qualquer falha vira estado de erro com a etapa
            logger.exception("[BLOG] guia %s parou em %s", id_, g.estado)
            g = await self._salvar(g, estado="erro", erro=f"{g.estado}: {e}")
        return g

    async def tentar_de_novo(self, id_: str) -> Resultado:
        g = await self._exigir(id_, ("erro",))
        if isinstance(g, Resultado):
            return g
        etapa = (g.erro or "").split(":", 1)[0]
        volta = etapa if etapa in AUTOMATICOS else "transcrevendo"
        await self._salvar(g, estado=volta, erro=None)
        return Resultado(True, f'Tentando de novo a partir de "{volta}".')

    async def _transcrever(self, g: Guia) -> Guia:
        """Uma transcrição por conteúdo: se um irmão em outra rede já tem a fala, ela é copiada; a nova vai para todos."""
        do_grupo = {v.id: gr for gr in grupos(await self.repo.videos()) for v in gr}
        for v in await self._videos_do(g):
            gr = do_grupo.get(v.id, [v])
            feito = next((x for x in gr if x.transcricao), None)
            if feito:
                texto, segs, quando = feito.transcricao, feito.segmentos, feito.transcrito_em
            else:
                texto, segs = await self.transcritor.transcrever(v)
                quando = self._iso()
            faltam = [x for x in gr if not x.transcricao]
            if faltam:
                await self.repo.gravar_videos([reclassificar(x.copiar(transcricao=texto, segmentos=segs, transcrito_em=quando)) for x in faltam])
        return await self._salvar(g, estado="pesquisando")

    async def aprovar_esboco(self, id_: str) -> Resultado:
        g = await self._exigir(id_, ("esboco",))
        if isinstance(g, Resultado):
            return g
        await self._salvar(g, estado="redigindo")
        return Resultado(True, "Esboço aprovado: escrevendo o guia.")

    def _bloqueios(self, g: Guia, r: Rascunho) -> list[str]:
        """As regras do texto e, se o pesquisador guardou as páginas que leu, nenhuma frase copiada delas."""
        bloq, _ = validar_rascunho(r)
        lidas = getattr(self.pesquisador, "textos_lidos", None)
        return bloq + (trechos_copiados(r.corpo_html, lidas(g.id) or []) if lidas else [])

    async def _redigir(self, g: Guia) -> Guia:
        vs = await self._videos_do(g)
        r = await self.redator.rascunho(g, vs, g.ajustes)
        bloq = self._bloqueios(g, r)
        if bloq:
            r = await self.redator.rascunho(g, vs, [*g.ajustes, f"Corrija, sem exceção: {'; '.join(bloq)}"])
            bloq = self._bloqueios(g, r)
            if bloq:
                return await self._salvar(g, estado="erro", rascunho=r, erro=f"redigindo: o texto insistiu em {'; '.join(bloq)}")
        pilar = tema_por_id(g.tema).pilar if tema_por_id(g.tema) else None
        r = r.copiar(tags=list(dict.fromkeys([*([pilar] if pilar else []), *r.tags])),
                     produtos=[h.removeprefix("/products/").removeprefix("products/").strip() for h in r.produtos if h.strip()])
        if g.tipo == "atualizacao":
            return await self._salvar(g, estado="revisao", rascunho=r, erro=None)
        if not self.shopify:
            return await self._salvar(g, estado="erro", rascunho=r, erro="redigindo: faltam SHOPIFY_LOJA, SHOPIFY_CLIENT_ID e SHOPIFY_CLIENT_SECRET")
        e = await self._entrada(r, vs)
        if g.artigo_id:
            art = await self.shopify.atualizar_artigo(g.artigo_id, {**e, "isPublished": False})
        else:
            blog = await self.shopify.blog_id()
            base = r.handle
            for n in range(1, 11):
                # Endereço ocupado na loja (1º teste real, 06/12/2026): tenta -2, -3… em vez de parar o guia.
                handle = base if n == 1 else f"{base}-{n}"
                try:
                    art = await self.shopify.criar_artigo({**e, "handle": handle, "blogId": blog})
                    break
                except ErroShopify as erro:
                    if "already been taken" not in str(erro) or n == 10:
                        raise
            r = r.copiar(handle=handle)
        return await self._salvar(g, estado="revisao", rascunho=r, erro=None, artigo_id=art["id"],
                                  admin_url=url_admin_artigo(self.loja, art["id"]), artigo_url=url_publica_artigo(self.dominio, art["handle"]))

    async def _entrada(self, r: Rascunho, vs: list[Video], publicado: bool = False) -> dict:
        ordem = sorted(vs, key=lambda v: ORDEM_REDE.get(v.rede, 9))
        produtos = await self.shopify.produtos_por_handle(r.produtos) if self.shopify else []
        capa = next((v for v in ordem if v.thumbnail_url and v.rede == "youtube"), None) or next((v for v in ordem if v.thumbnail_url), None)
        return entrada_artigo(
            blog_id=None, rascunho=r, autor=self.autor, videos=[v.url for v in ordem], produtos_ids=[p["id"] for p in produtos],
            corpo=montar_corpo(r.corpo_html, self.autor, [(v.url, v.rede) for v in ordem], self._iso()),
            imagem={"url": capa.thumbnail_url, "altText": r.alt_imagem} if capa else None, publicado=publicado,
        )

    async def ajustar(self, id_: str, texto: str) -> Resultado:
        g = await self._exigir(id_, ("esboco", "revisao", "erro"))
        if isinstance(g, Resultado):
            return g
        volta = "esbocando" if g.estado == "esboco" or (g.estado == "erro" and not g.rascunho) else "redigindo"
        await self._salvar(g, estado=volta, ajustes=[*g.ajustes, texto.strip()], erro=None)
        return Resultado(True, "Refazendo o esboço com o seu pedido." if volta == "esbocando" else "Refazendo o guia com o seu pedido.")

    async def _barrar_na_loja(self, g: Guia) -> str | None:
        art = await self.shopify.ler_artigo(g.artigo_id)
        n = contar_verificar(art.get("body") or "")
        if n:
            return f"Ainda há {n} {'trecho' if n == 1 else 'trechos'} [VERIFICAR] no texto da loja. Confira e apague a marca no admin antes de publicar."
        ps = problemas_do_texto(art.get("body") or "")
        if ps:
            return f"O texto da loja {'; '.join(descrever(p) for p in ps)}. Corrija no admin antes de publicar."
        return None

    async def publicar(self, id_: str) -> Resultado:
        g = await self._exigir(id_, ("revisao",))
        if isinstance(g, Resultado):
            return g
        if not self.shopify or not g.artigo_id:
            return Resultado(False, "Este guia não tem artigo na Shopify.")
        if g.tipo == "atualizacao":
            n = contar_verificar(g.rascunho.corpo_html if g.rascunho else "")
            if n:
                return Resultado(False, f"A atualização tem {n} trecho(s) [VERIFICAR]. Escreva o dado certo para eu ajustar.")
            await self.shopify.atualizar_artigo(g.artigo_id, await self._entrada(g.rascunho, await self._videos_do(g), publicado=True))
        else:
            barrar = await self._barrar_na_loja(g)
            if barrar:
                return Resultado(False, barrar)
            await self.shopify.atualizar_artigo(g.artigo_id, {"isPublished": True})
        pub = await self._salvar(g, estado="publicado", publicado_em=self._iso())
        _, texto_yt = await self._link_no_youtube(pub)
        return Resultado(True, f"Publicado: {pub.artigo_url}{texto_yt}")

    async def agendar(self, id_: str, quando: datetime) -> Resultado:
        g = await self._exigir(id_, ("revisao",))
        if isinstance(g, Resultado):
            return g
        if quando <= self._agora():
            return Resultado(False, "A data do agendamento precisa estar no futuro.")
        if not self.shopify or not g.artigo_id:
            return Resultado(False, "Este guia não tem artigo na Shopify.")
        if g.tipo == "atualizacao":
            return Resultado(False, "Atualização de guia publicado não se agenda: publique quando quiser.")
        barrar = await self._barrar_na_loja(g)
        if barrar:
            return Resultado(False, barrar)
        await self.shopify.atualizar_artigo(g.artigo_id, {"isPublished": True, "publishDate": quando.isoformat()})
        await self._salvar(g, estado="agendado", publicar_em=quando.isoformat())
        return Resultado(True, f"Agendado para {quando.astimezone().strftime('%d/%m %H:%M')}.")

    async def verificar_agendados(self) -> list[str]:
        feitos = []
        agora = self._agora()
        for g in await self.repo.guias():
            if g.estado == "agendado" and g.publicar_em and datetime.fromisoformat(g.publicar_em) <= agora:
                pub = await self._salvar(g, estado="publicado", publicado_em=g.publicar_em)
                await self._link_no_youtube(pub)
                feitos.append(g.id)
        return feitos

    async def _link_no_youtube(self, g: Guia) -> tuple[Guia, str]:
        vs = [v for v in await self._videos_do(g) if v.rede == "youtube" and v.id not in g.youtube_ok]
        if not vs or not g.artigo_url:
            return g, ""
        if not self.youtube:
            return g, "\n⚠️ O link não foi para o YouTube: falta a autorização do canal."
        ok, falhas = [], []
        for v in vs:
            try:
                await self.youtube.acrescentar_link(v.id_rede, g.artigo_url)
                ok.append(v.id)
            except Exception as e:  # noqa: BLE001
                falhas.append(f"{v.id_rede}: {e}")
        novo = await self._salvar(g, youtube_ok=[*g.youtube_ok, *ok])
        texto = (f"\nLink posto na descrição de {len(ok)} vídeo(s) do YouTube." if ok else "") + (f"\n⚠️ YouTube falhou: {'; '.join(falhas)}" if falhas else "")
        return novo, texto

    async def descartar(self, id_: str) -> Resultado:
        g = await self.guia(id_)
        if not g:
            return Resultado(False, "Guia não encontrado.")
        if g.estado in ESTADOS_FINAIS or g.estado == "agendado":
            return Resultado(False, f'O guia está em "{g.estado}"; não dá para descartar daqui.')
        await self._salvar(g, estado="descartado")
        if g.artigo_id and g.tipo == "novo":
            return Resultado(True, f"Descartado. O rascunho continua oculto na Shopify ({g.admin_url}); apague lá se quiser.")
        return Resultado(True, "Descartado.")
