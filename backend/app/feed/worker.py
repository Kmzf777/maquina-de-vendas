"""O robô do feed: roda dentro do serviço `blog` (a VPS não tem memória para mais um serviço).

A cada volta: consome a fila `feed:eventos` (cliques e pedidos do Rafael desviados pela central, e os avisos do
estúdio que a API põe ali), manda a prévia dos posts que o estúdio acabou de enviar e publica os agendados cuja
hora chegou. Liga com FEED_ATIVO=true.

Publicação (fatia 3, 15/12/2026): só com FEED_PUBLICAR=true (`publicador` presente). Desligado, publicar e agendar
só registram a decisão e nada vai ao Instagram.
Trava contra publicar duas vezes: o post vira `publicando` ANTES de o pedido ir para a Meta, e nenhum caminho publica
um post que está em `publicando` ou `publicado`. Um post encontrado em `publicando` quando o robô sobe (reinício no
meio) não é republicado: vira `erro` e o Rafael é avisado para conferir o perfil.
"""
from __future__ import annotations

import json
import logging
import os
import re
import uuid
from datetime import datetime, timedelta, timezone

from app.central import config as central_config, janela
from app.feed import central as feed_central, referencia, trabalhos
from app.feed.instagram import ErroInstagram
from app.feed.tipos import FINAIS, Post, Trabalho
from app.feed.whatsapp import (bloqueio_de_publicacao, msg_pede_prints, msg_previa, msg_prints_prontos, msg_prints_soltos,
                               msg_resultado, nome_do_post)

logger = logging.getLogger(__name__)
BRT = timezone(timedelta(hours=-3))
SEM_PUBLICACAO = "A publicação no Instagram ainda não está ligada: nada foi postado."
PEDE_DATA = "Responda com o dia e a hora no formato DD/MM HH:MM (horário de Brasília), por exemplo 18/12 19:00."
MEDICAO_HORAS, MEDICAO_TENTATIVAS = 48, 6
CONFIRA = "Confira o perfil do Instagram antes de qualquer nova tentativa. O post ficou parado com erro para não sair duas vezes."
_FOI = {"aprovado": "aprovado", "descartado": "descartado", "publicado": "publicado"}
VIRADA_DE_ANO = timedelta(days=180)


def ler_data(texto: str, agora: datetime) -> datetime | None:
    """"DD/MM HH:MM" (ou DD/MM/AAAA HH:MM) no horário de Brasília.

    Sem ano vale o ano corrente; só pula para o ano seguinte quando a data ficou mais de seis meses para trás
    ("05/01" dito em dezembro). Uma hora de hoje que já passou volta no passado, e o robô recusa o agendamento.
    """
    m = re.fullmatch(r"\s*(\d{1,2})/(\d{1,2})(?:/(\d{4}))?\s+(\d{1,2})[:h](\d{2})\s*", texto or "")
    if not m:
        return None
    d, mes, ano, h, mi = (int(x) if x else None for x in m.groups())
    try:
        base = agora.astimezone(BRT)
        q = datetime(ano or base.year, mes, d, h, mi, tzinfo=BRT)
        if ano is None and q < agora - VIRADA_DE_ANO:
            q = q.replace(year=q.year + 1)
        return q
    except ValueError:
        return None


def _frase(nome: str) -> str:
    """Maiúscula só na primeira letra (str.capitalize apagaria as maiúsculas do título)."""
    return nome[:1].upper() + nome[1:]


class Robo:
    def __init__(self, *, redis, mensageiro, repo, agora=None, publicador=None, baixar_midia=None):
        self.redis, self.m, self.repo = redis, mensageiro, repo
        self.baixar_midia = baixar_midia    # (media_id) -> (bytes, mime): os prints que o Rafael manda pelo WhatsApp
        self._depois: list[str] = []        # avisos que saem depois das prévias da volta (o gasto do post)
        self.pub = publicador           # None = publicação desligada (FEED_PUBLICAR diferente de true)
        self._agora = agora or (lambda: datetime.now(timezone.utc))
        self._recuperado = False

    async def _post(self, post_id: str | None) -> Post | None:
        return next((p for p in await self.repo.posts() if p.id == post_id), None)

    async def _gravar(self, p: Post, estado: str) -> None:
        p.estado, p.atualizado_em = estado, self._agora().isoformat()
        await self.repo.gravar_post(p)

    # ── publicação ──

    async def _bloqueado(self, p: Post, verbo: str) -> bool:
        """Portões antes de publicar ou agendar de verdade. Recusou: explica e devolve True."""
        if p.estado == "erro":
            await self.m.texto(f"🚫 Não dá para {verbo} {nome_do_post(p)}: ele está parado com erro"
                               f"{' (' + p.erro + ')' if p.erro else ''}. Confira o perfil e, se for o caso, reenvie o post pelo estúdio.")
            return True
        motivos = bloqueio_de_publicacao(p)
        if motivos:
            await self.m.texto(f"🚫 Não dá para {verbo} {nome_do_post(p)}: {'; '.join(motivos)}. Peça o ajuste e use o botão da nova prévia.")
        return bool(motivos)

    async def _nao_publicou(self, p: Post, motivo: str) -> None:
        """Falha certa (nada foi ao ar): volta para a revisão com o motivo guardado."""
        p.erro, p.agendado_para = motivo, None
        await self._gravar(p, "revisao")
        await self.m.texto(f"❌ Não publiquei {nome_do_post(p)}: {motivo}. Nada foi postado e ele voltou para a revisão.")

    async def _nao_sei_se_publicou(self, p: Post, motivo: str) -> None:
        p.erro = f"publicação sem confirmação: {motivo}"
        await self._gravar(p, "erro")
        await self.m.texto(f"⚠️ Não sei se {nome_do_post(p)} foi publicado: {motivo}. {CONFIRA}")

    async def _publicar(self, p: Post, *, agendado: bool = False) -> None:
        if p.estado in ("publicando", "publicado"):     # a trava: quem já foi (ou está indo) não vai de novo
            return
        if agendado and (p.estado == "erro" or bloqueio_de_publicacao(p)):
            motivos = bloqueio_de_publicacao(p) or [p.erro or "parado com erro"]
            await self._nao_publicou(p, f"chegou a hora marcada, mas {'; '.join(motivos)}")
            return
        if not agendado and await self._bloqueado(p, "publicar"):
            return
        try:
            jpegs = [await self.repo.baixar(c) for c in p.laminas_jpg]
        except Exception:  # noqa: BLE001
            logger.exception("[FEED] JPEGs de %s indisponíveis", p.id)
            await self._nao_publicou(p, "não consegui ler as imagens guardadas; reenvie o post pelo estúdio")
            return
        p.erro = None
        await self._gravar(p, "publicando")
        await feed_central.limpar_esperando(self.redis)
        try:
            r = await self.pub.publicar(jpegs, p.legenda)
        except ErroInstagram as exc:
            logger.warning("[FEED] publicação de %s falhou: %s", p.id, exc)
            await (self._nao_sei_se_publicou if exc.incerto else self._nao_publicou)(p, str(exc))
            return
        except Exception as exc:  # noqa: BLE001 — erro que ninguém previu: não dá para saber em que ponto parou
            logger.exception("[FEED] publicação de %s quebrou", p.id)
            await self._nao_sei_se_publicou(p, f"erro inesperado ({type(exc).__name__})")
            return
        p.permalink, p.midia_id, p.publicado_em, p.erro = r.get("permalink"), r.get("id"), self._agora().isoformat(), None
        try:
            await self._gravar(p, "publicado")
        except Exception:  # noqa: BLE001 — já está no ar: o Rafael precisa do link mesmo se o banco falhou agora
            logger.exception("[FEED] %s publicado, mas não consegui gravar o estado", p.id)
        link = p.permalink or "O link não veio da Meta; ele já está no perfil."
        await self.m.texto(f"✅ Publicado no Instagram: {nome_do_post(p)}. {link}")

    async def publicar_agendados(self) -> None:
        if not self.pub:
            return
        agora = self._agora()
        for p in await self.repo.posts():
            if p.estado != "agendado" or not p.agendado_para:
                continue
            try:
                vencido = datetime.fromisoformat(p.agendado_para) <= agora
            except ValueError:
                continue
            if vencido:
                try:
                    await self._publicar(p, agendado=True)
                except Exception:  # noqa: BLE001 — um post ruim não segura os outros
                    logger.exception("[FEED] agendado %s falhou", p.id)

    # ── resultado de 48 h ──

    async def medir_publicados(self) -> None:
        """Post publicado há 48 h ou mais e ainda sem resultado: lê as métricas na Meta, guarda e manda ao Rafael.
        Leitura que falha é tentada de novo de hora em hora, até MEDICAO_TENTATIVAS; depois avisa uma vez e para."""
        if not self.pub or not hasattr(self.pub, "medir"):
            return
        agora = self._agora()
        for p in await self.repo.posts():
            if p.estado != "publicado" or p.resultado is not None or not p.midia_id or not p.publicado_em \
                    or p.medicao_tentativas >= MEDICAO_TENTATIVAS:
                continue
            try:
                if datetime.fromisoformat(p.publicado_em) + timedelta(hours=MEDICAO_HORAS) > agora:
                    continue
                if p.medicao_proxima and datetime.fromisoformat(p.medicao_proxima) > agora:
                    continue
            except ValueError:
                continue
            try:
                numeros = await self.pub.medir(p.midia_id)
            except Exception as exc:  # noqa: BLE001 — a Meta fora do ar não pode segurar a volta do robô
                logger.warning("[FEED] medição de %s falhou: %s", p.id, exc)
                p.medicao_tentativas += 1
                p.medicao_proxima = (agora + timedelta(hours=1)).isoformat()
                await self.repo.gravar_post(p)
                if p.medicao_tentativas >= MEDICAO_TENTATIVAS:
                    await self.m.texto(f"⚠️ Não consegui ler o resultado de 48 h de {nome_do_post(p)} na Meta "
                                       f"({MEDICAO_TENTATIVAS} tentativas). {p.permalink or ''}".strip())
                continue
            p.resultado, p.medido_em = numeros, agora.isoformat()
            await self.repo.gravar_post(p)
            await self.m.texto(msg_resultado(p))

    async def recuperar_interrompidos(self) -> None:
        """Ao subir: post em `publicando` ficou de um robô que caiu no meio. Não republica; avisa e para."""
        for p in await self.repo.posts():
            if p.estado != "publicando":
                continue
            p.erro = "o robô reiniciou no meio da publicação"
            await self._gravar(p, "erro")
            await self.m.texto(f"⚠️ O robô reiniciou no meio da publicação de {nome_do_post(p)} e não sei se ele saiu. {CONFIRA}")

    # ── eventos do Rafael e avisos do estúdio ──

    async def _evento(self, e: dict) -> None:
        tipo, op = e.get("tipo"), e.get("op")
        if tipo == "aviso":         # o estúdio começou ou não conseguiu: a API escreveu o texto, o robô entrega
            texto = (e.get("texto") or "").strip()
            if texto and e.get("depois"):
                self._depois.append(texto)
            elif texto:
                await self.m.texto(texto)
            return
        p = await self._post(e.get("post"))
        if not p:
            await self.m.texto(f"Não encontrei o post {e.get('post')}.")
            return
        if p.estado in FINAIS:
            link = f": {p.permalink}" if p.estado == "publicado" and p.permalink else ""
            await self.m.texto(f"{_frase(nome_do_post(p))} já foi {_FOI[p.estado]}{link}; nada mudou.")
            return
        if p.estado == "publicando":
            await self.m.texto(f"{_frase(nome_do_post(p))} já está sendo publicado; nada mudou.")
            return
        if tipo == "botao" and op == "publicar":
            if self.pub:
                await self._publicar(p)
                return
            await self._gravar(p, "aprovado")
            await feed_central.limpar_esperando(self.redis)
            await self.m.texto(f"✅ Aprovação registrada: {nome_do_post(p)}. {SEM_PUBLICACAO}")
        elif tipo == "botao" and op == "descartar":
            await self._gravar(p, "descartado")
            await feed_central.limpar_esperando(self.redis)
            await self.m.texto(f"🗑️ Descartado: {nome_do_post(p)}.")
        elif tipo == "botao" and op == "agendar":
            if self.pub and await self._bloqueado(p, "agendar"):
                return
            await feed_central.marcar_esperando(self.redis, "data", p.id)
            await self.m.texto(f"🗓️ Para quando fica {nome_do_post(p)}? {PEDE_DATA}")
        elif tipo == "data":
            q = ler_data(e.get("texto") or "", self._agora())
            if not q:
                await feed_central.marcar_esperando(self.redis, "data", p.id)
                await self.m.texto(f"Não entendi a data de {nome_do_post(p)}. {PEDE_DATA}")
                return
            if q <= self._agora():
                await feed_central.marcar_esperando(self.redis, "data", p.id)
                await self.m.texto(f"Essa data já passou ({q.strftime('%d/%m às %H:%M')}); não agendei {nome_do_post(p)}. {PEDE_DATA}")
                return
            if self.pub and await self._bloqueado(p, "agendar"):
                await feed_central.limpar_esperando(self.redis)
                return
            p.agendado_para = q.isoformat()
            await self._gravar(p, "agendado")
            await feed_central.limpar_esperando(self.redis)
            dia = q.strftime('%d/%m às %H:%M')
            if self.pub:
                await self.m.texto(f"🗓️ Agendado: {nome_do_post(p)} sai no Instagram em {dia}. Eu aviso com o link quando publicar.")
            else:
                await self.m.texto(f"🗓️ Agendamento registrado: {nome_do_post(p)} em {dia}. {SEM_PUBLICACAO}")
        elif tipo == "ajuste":
            agora = self._agora().isoformat()
            await self.repo.gravar_trabalho(Trabalho(id=uuid.uuid4().hex[:12], post=p.id, tipo="ajuste",
                                                     texto=(e.get("texto") or "").strip(), criado_em=agora))
            p.agendado_para = None      # ajuste em post agendado tira ele da agenda: a nova prévia pede o ok de novo
            await self._gravar(p, "ajuste")

    async def consumir_eventos(self) -> None:
        while True:
            bruto = await self.redis.lpop(feed_central.FILA)
            if bruto is None:
                return
            try:
                await self._evento(json.loads(bruto.decode() if isinstance(bruto, bytes) else bruto))
            except Exception:  # noqa: BLE001 — um evento ruim não trava a fila
                logger.exception("[FEED] evento falhou: %s", bruto)

    # ── prévia ──

    async def mostrar_recebidos(self) -> None:
        for p in await self.repo.posts():
            if p.estado != "recebido":
                continue
            try:
                prancha, capa = await self.repo.baixar(p.prancha), await self.repo.baixar(p.capa)
            except Exception as exc:  # noqa: BLE001
                logger.exception("[FEED] arquivos de %s indisponíveis", p.id)
                p.erro = f"não consegui ler as imagens: {exc}"
                await self._gravar(p, "erro")
                await self.m.texto(f"❌ Parou: {nome_do_post(p)}. Não consegui ler as imagens enviadas pelo estúdio; reenvie do PC.")
                continue
            corpo, botoes = msg_previa(p)
            await self.m.imagem(prancha, f"Prancha de {nome_do_post(p)}")
            await self.m.imagem(capa, f"Capa em tamanho real de {nome_do_post(p)}")
            await self.m.botoes(corpo, botoes)
            await self._gravar(p, "revisao")

    # ── referência do "faz um desse": o PC que não respondeu e os prints do WhatsApp ──

    async def _baixar_prints(self, trabalho_id: str, ref: dict) -> None:
        """Baixa os prints pendentes do WhatsApp e guarda na ordem em que chegaram (01, 02...)."""
        arquivos = list(ref.get("arquivos") or [])
        for m in ref.get("midias") or []:
            if len(arquivos) >= referencia.MAX_IMAGENS or not self.baixar_midia:
                break
            try:
                dados, mime = await self.baixar_midia(m["media"])
                tipo = (mime or m.get("mime") or "").split(";")[0].strip().lower()
                caminho = f"referencias/{trabalho_id}/{len(arquivos) + 1:02d}.{referencia.EXTENSAO.get(tipo, 'jpg')}"
                await self.repo.guardar_arquivo(caminho, dados)
                arquivos.append(caminho)
            except Exception:  # noqa: BLE001 — um print que não baixou não segura os outros
                logger.exception("[FEED] print %s do trabalho %s não baixou", m.get("media"), trabalho_id)
        ref.update(arquivos=arquivos, midias=[], origem="prints")

    async def cuidar_das_referencias(self) -> None:
        agora = self._agora()
        fila = sorted((t for t in await self.repo.trabalhos() if referencia.esperando(t)), key=lambda t: t.criado_em)
        if not fila:
            # Prints sem pedido: quando param de chegar, pergunta uma vez o que fazer com eles.
            soltos = await referencia.prints_guardados(self.redis, agora)
            if soltos and not await self.redis.get(referencia.CHAVE_AVISO) \
                    and referencia.passou(referencia.ultimo_print(soltos), agora) >= referencia.SILENCIO_S:
                await self.redis.set(referencia.CHAVE_AVISO, "1", ex=referencia.VALIDADE_PRINT_S)
                await self.m.texto(msg_prints_soltos(len(soltos)))
            return
        novos = await referencia.tirar_prints(self.redis, agora)     # print que chega com pedido esperando é dele
        for t in fila:
            ref, mudou = dict(t.referencia), False
            if t is fila[-1] and novos:
                ref["midias"] = [*(ref.get("midias") or []), *novos]
                ref["ultimo_print_em"] = referencia.ultimo_print(novos) or agora.isoformat()
            if ref.get("midias"):
                await self._baixar_prints(t.id, ref)
                mudou = True
            tem = bool(ref.get("arquivos"))
            if tem and ref.get("origem") == "prints" and referencia.passou(ref.get("ultimo_print_em"), agora) >= referencia.SILENCIO_S:
                ref["estado"], mudou = "pronta", True
                if ref.get("avisar_pronta"):
                    await self.m.texto(msg_prints_prontos(len(ref["arquivos"])))
            elif not tem and ref["estado"] == "esperando_pc" and referencia.passou(ref.get("pedida_em"), agora) >= referencia.ESPERA_PC_S:
                ref.update(estado="esperando_prints", prints_desde=agora.isoformat())
                mudou = True
                await self.m.texto(msg_pede_prints("Não consegui abrir o link de referência pelo seu PC (desligado ou sem resposta)."))
            elif not tem and ref["estado"] == "esperando_prints" and referencia.passou(ref.get("prints_desde"), agora) >= referencia.ESPERA_PRINTS_S:
                await trabalhos.mudar_estado(self.repo, self.redis, t.id, "erro", "os prints do post de referência não chegaram. "
                                             "Mande o pedido de novo com os prints, ou descrevendo a estrutura do post.", agora=agora)
                continue
            if mudou:
                t.referencia = ref
                await self.repo.gravar_trabalho(t)

    async def volta(self) -> None:
        if not self._recuperado:
            await self.recuperar_interrompidos()
            self._recuperado = True
        try:
            await self.cuidar_das_referencias()
        except Exception:  # noqa: BLE001 — a referência de um pedido não segura as prévias nem a publicação
            logger.exception("[FEED] cuidar das referências falhou")
        await self.consumir_eventos()
        await self.mostrar_recebidos()
        depois, self._depois = self._depois, []
        for texto in depois:
            await self.m.texto(texto)
        await self.publicar_agendados()
        await self.medir_publicados()


def ativo() -> bool:
    return (os.environ.get("FEED_ATIVO") or "").strip().lower() == "true"


def montar(redis) -> Robo:
    """Monta a partir do ambiente do serviço `blog` (mesmo canal, número e modelo de mensagem da central)."""
    from app.channels.service import get_active_channel, get_channel
    from app.db.supabase import get_supabase
    from app.feed.repo import RepoSupabase
    from app.whatsapp.registry import get_provider

    e = os.environ.get
    canal_id = e("FEED_CHANNEL_ID") or e("CENTRAL_CHANNEL_ID") or e("BLOG_CHANNEL_ID")
    canal = get_channel(canal_id) if canal_id else get_active_channel()
    if not canal:
        raise RuntimeError("nenhum canal ativo do WhatsApp para o agente de feed")
    admin = central_config.admin()
    if not admin:
        raise RuntimeError("defina CENTRAL_ADMIN_PHONE (ou BLOG_ADMIN_PHONE)")
    template = e("CENTRAL_TEMPLATE_JANELA") or e("BLOG_TEMPLATE_JANELA")
    parametros = e("CENTRAL_TEMPLATE_PARAMETROS") or e("BLOG_TEMPLATE_PARAMETROS") or ""
    provedor = get_provider(canal)
    m = janela.Prefixado(janela.Mensageiro(redis, provedor, admin, template,
                                           parametros=[x.strip() for x in parametros.split(",") if x.strip()]),
                         feed_central.AGENTE.rotulo)
    publicador = None
    if feed_central.publicacao_ligada():
        from app.feed import instagram
        publicador = instagram.do_ambiente()
        if not (e("META_IG_TOKEN") and e("META_IG_USER_ID")):
            logger.warning("[FEED] FEED_PUBLICAR=true sem META_IG_TOKEN/META_IG_USER_ID: todo clique em Publicar vai ser recusado")
        logger.info("[FEED] publicação no Instagram LIGADA")
    return Robo(redis=redis, mensageiro=m, repo=RepoSupabase(get_supabase()), publicador=publicador, baixar_midia=provedor.download_media)
