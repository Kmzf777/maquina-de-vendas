"""O laço do estúdio de feed na VPS: lê a fila de trabalhos e roda uma sessão do Claude por trabalho.

Porte de `central-claude/src/agentes/feed/servico.ts` (o estúdio do PC). Aqui o laço mora no backend: lê e grava os
trabalhos direto pelo repositório do feed e põe os avisos para o Rafael na fila `feed:eventos` pela mesma função da
rota `POST /trabalhos/{id}/estado` (app/feed/trabalhos.py).

Regras que o laço garante (tests/test_feed_estudio_servico.py cobra):
 - um trabalho por vez, do mais antigo; `ciclo()` chamado no meio de outro não faz nada;
 - o trabalho vira `em_andamento` ANTES de a sessão abrir (o Rafael recebe "o estúdio começou");
 - quem fecha o trabalho como `feito` é o envio (`estudio.py enviar` -> POST /posts). O laço não confia no
   "terminei" da sessão: confere no repositório se o envio aconteceu;
 - sessão que falha, passa do teto de tempo ou de chamadas, ou termina sem enviar vira `erro` com uma frase para o
   Rafael (a linha `ERRO:` da sessão entra nela), e a fila segue;
 - como só existe um estúdio, trabalho `em_andamento` visto com o laço livre é órfão (o processo morreu no meio):
   vira `erro` no ciclo seguinte;
 - login do Claude vencido ou ausente (ou o `claude` que nem abre) NÃO queima trabalho: o trabalho volta para
   `pendente`, a fila pausa, o Rafael é avisado uma vez e o laço tenta de novo, calado, a cada `intervalo_pausa_s`;
 - o token do backend nunca vai ao log nem a mensagem nenhuma.
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
import shutil
from datetime import datetime, timezone
from typing import Callable, Sequence

from app.feed import referencia, trabalhos
from app.feed.estudio.pedido import PASTA_REFERENCIAS, montar_pedido
from app.feed.estudio.sessao import ExecutorSessao, PedidoSessao, ResultadoSessao
from app.feed.tipos import Trabalho
from app.feed.whatsapp import msg_custo

logger = logging.getLogger(__name__)

INTERVALO_S = 30
TETO_S = 20 * 60
TETO_VOLTAS = 400
INTERVALO_PAUSA_S = 5 * 60
LIMITE_MENSAGEM = 400
CHAVE_PAUSA = "feed:estudio:pausa"      # no Redis, para um reinício (todo deploy reinicia) não avisar de novo

AVISO_PAUSA = {
    "login": "⚠️ O estúdio está sem login do Claude na VPS. Os pedidos de post ficam guardados na fila e ele retoma "
             "sozinho quando o login for refeito.",
    "chave": "⚠️ O estúdio está sem a chave do {motor} na VPS, ou ela foi recusada. Os pedidos de post ficam guardados "
             "na fila e ele retoma sozinho quando a chave for consertada.",
    "limite": "⚠️ O estúdio atingiu o limite de uso do {motor}. Os pedidos de post ficam guardados na fila e ele retoma "
              "sozinho quando o limite voltar.",
    "ambiente": "⚠️ O estúdio não está conseguindo rodar na VPS{detalhe}. Os pedidos de post ficam guardados na fila "
                "e ele retoma sozinho quando isso for consertado.",
}
AVISO_VOLTOU = "✅ O estúdio voltou a funcionar na VPS e retomou a fila de posts."


def ocultar(texto: str, segredos: Sequence[str]) -> str:
    """Troca cada segredo por `***`. Segredo vazio é ignorado (senão trocaria o texto inteiro)."""
    for s in segredos:
        if s:
            texto = texto.replace(s, "***")
    return texto


def linha_de_erro(texto: str | None) -> str | None:
    """A última linha `ERRO: ...` que a sessão escreveu (combinado no ESTUDIO.md), sem o prefixo."""
    if not texto:
        return None
    for linha in reversed(texto.splitlines()):
        limpa = re.sub(r"^[\s*`>_-]+", "", linha).strip()
        if re.match(r"ERRO:", limpa, re.I):
            return re.sub(r"[`*]+$", "", re.sub(r"^ERRO:\s*", "", limpa, flags=re.I)).strip() or None
    return None


def mensagem_de_erro(desfecho: str, detalhe: str | None, teto_s: float) -> str:
    """Frase para o Rafael, curta e sem jargão. O `detalhe` vem da sessão e entra cortado."""
    minutos = max(1, round(teto_s / 60))
    base = {
        "falha": "O estúdio não conseguiu terminar este pedido.",
        "tempo": f"O estúdio passou do tempo neste pedido ({minutos} minutos) e parou sem enviar a prévia.",
        "voltas": "O estúdio deu voltas demais neste pedido sem chegar a uma prévia e parou.",
        "sem-envio": "O estúdio terminou este pedido sem enviar a prévia.",
        "desligado": "O estúdio foi desligado no meio deste pedido.",
        "orfao": "O estúdio foi reiniciado e este pedido parou no meio.",
    }[desfecho]
    d = " ".join((detalhe or "").split())
    meio = f" Motivo: {d[:217] + '...' if len(d) > 220 else d}" if d else ""
    ponto = "" if not meio or meio[-1] in ".!?" else "."
    return f"{base}{meio}{ponto} Mande o pedido de novo para tentar outra vez."[:LIMITE_MENSAGEM]


def _log_padrao(evento: str, **campos) -> None:
    partes = [f"{k}={v!r}" if isinstance(v, str) and (not v or re.search(r'[\s="]', v)) else f"{k}={v}"
              for k, v in campos.items() if v is not None]
    logger.info("[ESTUDIO] %s", " ".join([evento, *partes]))


def _quando(t: Trabalho) -> tuple:
    try:
        d = datetime.fromisoformat(t.criado_em)
        return (0, (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).timestamp(), t.id)
    except (TypeError, ValueError):
        return (1, 0.0, t.id)


class Estudio:
    def __init__(self, *, repo, redis, executar: ExecutorSessao, log: Callable[..., None] | None = None,
                 workspace: str = "/workspace", segredos: Sequence[str] = (), intervalo_s: float = INTERVALO_S,
                 teto_s: float = TETO_S, teto_voltas: int = TETO_VOLTAS, pausa_conferencia_s: float = 3.0,
                 graca_s: float = 10.0, intervalo_pausa_s: float = INTERVALO_PAUSA_S,
                 agora: Callable[[], datetime] | None = None, nome_motor: str = "Claude"):
        self.repo, self.redis, self.executar = repo, redis, executar
        self.nome_motor = nome_motor        # "Gemini" ou "Claude": entra nos avisos de pausa e no custo do trabalho
        self.workspace, self.segredos = workspace, [s for s in segredos if s]
        self.intervalo_s, self.teto_s, self.teto_voltas = intervalo_s, teto_s, teto_voltas
        self.pausa_conferencia_s, self.graca_s, self.intervalo_pausa_s = pausa_conferencia_s, graca_s, intervalo_pausa_s
        self._agora = agora or (lambda: datetime.now(timezone.utc))
        self._log_de_fora = log or _log_padrao
        self._ocupado = False
        self._parando = False
        self._sessao: asyncio.Future | None = None
        self._parada = asyncio.Event()
        self._ultima_tentativa: datetime | None = None

    # ── log e segredos ──

    def _limpo(self, texto: str) -> str:
        return ocultar(texto, self.segredos)

    def _log(self, evento: str, **campos) -> None:
        # Daqui o token não sai, mesmo que venha dentro de uma mensagem de erro ou da saída da sessão.
        self._log_de_fora(evento, **{k: self._limpo(v) if isinstance(v, str) else v for k, v in campos.items()})

    def _motivo(self, exc: BaseException) -> str:
        return self._limpo(f"{type(exc).__name__}: {exc}")[:200]

    async def _dormir(self, segundos: float) -> None:
        """Espera `segundos`, ou menos se o laço for desligado."""
        try:
            await asyncio.wait_for(self._parada.wait(), timeout=segundos)
        except asyncio.TimeoutError:
            pass

    # ── pausa (login do Claude, cota, ambiente) ──

    async def _pausa_atual(self) -> str | None:
        v = await self.redis.get(CHAVE_PAUSA)
        return (v.decode() if isinstance(v, bytes) else v) or None

    async def _pausar(self, t: Trabalho, r: ResultadoSessao, ja_pausado: str | None) -> None:
        motivo = r.pausa or ja_pausado or "ambiente"
        try:
            # O trabalho não foi tentado de verdade: volta para a fila em vez de virar erro.
            atual = next((x for x in await self.repo.trabalhos() if x.id == t.id), None)
            if atual and atual.estado == "em_andamento":
                atual.estado = "pendente"
                await self.repo.gravar_trabalho(atual)
            if not ja_pausado:
                await self.redis.set(CHAVE_PAUSA, motivo)
                detalhe = f" ({' '.join((r.erro or '').split())[:160]})" if motivo == "ambiente" and r.erro else ""
                await trabalhos.por_aviso(self.redis, self._limpo(AVISO_PAUSA[motivo].format(detalhe=detalhe, motor=self.nome_motor)))
        except Exception as exc:  # noqa: BLE001 — ficou em_andamento: o próximo ciclo o fecha como órfão
            self._log("backend-erro", ao="pausar a fila", id=t.id, motivo=self._motivo(exc))
            return
        self._log("pausado", id=t.id, motivo=motivo, novo=not ja_pausado, erro=(r.erro or "")[:200])

    async def _despausar(self) -> None:
        try:
            await self.redis.delete(CHAVE_PAUSA)
            await trabalhos.por_aviso(self.redis, AVISO_VOLTOU)
        except Exception as exc:  # noqa: BLE001
            self._log("backend-erro", ao="tirar a pausa", motivo=self._motivo(exc))
            return
        self._log("retomado")

    # ── a fila ──

    async def recuperar_orfaos(self) -> int:
        """Marca como `erro` todo trabalho `em_andamento`. Só pode rodar com o laço livre."""
        n = 0
        for t in await self.repo.trabalhos():
            if t.estado == "em_andamento" and await self._marcar_erro(t, "orfao"):
                n += 1
        return n

    async def ciclo(self) -> bool:
        """Uma passada: fecha órfãos e faz o trabalho pendente mais antigo. Devolve True se rodou uma sessão de
        verdade (o laço então olha a fila de novo sem esperar)."""
        if self._ocupado or self._parando:
            return False
        self._ocupado = True
        try:
            try:
                await self.recuperar_orfaos()
                # Pedido com link de referência só entra quando as lâminas dela chegaram (pelo PC do Rafael ou por prints).
                pendentes = sorted((t for t in await self.repo.trabalhos() if t.estado == "pendente" and not referencia.esperando(t)), key=_quando)
                pausa = await self._pausa_atual()
            except Exception as exc:  # noqa: BLE001
                self._log("backend-erro", ao="ler a fila", motivo=self._motivo(exc))
                return False
            if pausa and self._ultima_tentativa is not None \
                    and (self._agora() - self._ultima_tentativa).total_seconds() < self.intervalo_pausa_s:
                return False
            for t in pendentes:
                try:
                    # Em pausa a tentativa é calada: o Rafael já sabe, e "o estúdio começou" seria mentira.
                    await trabalhos.mudar_estado(self.repo, self.redis, t.id, "em_andamento", agora=self._agora(), com_aviso=not pausa)
                except trabalhos.ErroTrabalho as exc:
                    # O trabalho sumiu ou mudou de estado: este fica para trás e o próximo da fila tem a vez.
                    self._log("backend-erro", ao="marcar em_andamento", id=t.id, motivo=self._motivo(exc))
                    continue
                except Exception as exc:  # noqa: BLE001 — banco ou Redis fora: não adianta tentar os outros
                    self._log("backend-erro", ao="marcar em_andamento", id=t.id, motivo=self._motivo(exc))
                    return False
                return await self._trabalhar(t, pausa)
            return False
        finally:
            self._ocupado = False

    async def _versao(self, post_id: str | None) -> int | None:
        if not post_id:
            return None
        return next((p.versao for p in await self.repo.posts() if p.id == post_id), None)

    async def _trabalhar(self, t: Trabalho, pausa: str | None) -> bool:
        self._log("trabalho-inicio", id=t.id, tipo=t.tipo, post=t.post, pedido=t.texto[:120])
        # Versão do post antes do ajuste: se subir, o envio aconteceu mesmo que o trabalho não tenha fechado.
        try:
            versao_antes = await self._versao(t.post)
        except Exception:  # noqa: BLE001 — confere só pelo trabalho
            versao_antes = None

        inicio = self._agora()
        self._ultima_tentativa = inicio
        r, estourou_tempo = await self._rodar_sessao(t)
        self._log("sessao-fim", id=t.id, ok=r.ok, segundos=round((self._agora() - inicio).total_seconds()), voltas=r.voltas,
                  custo_usd=r.custo_usd, motor=self.nome_motor, modelo=r.modelo, tokens_entrada=r.tokens_entrada or None, tokens_cache=r.tokens_cache or None,
                  tokens_saida=r.tokens_saida or None, buscas=r.buscas or None, pausa=r.pausa, erro=(r.erro or "")[:200] or None)

        if r.pausa:
            await self._pausar(t, r, pausa)
            return False
        envio = await self._conferir_envio(t, versao_antes)
        if pausa:
            if not (r.ok or r.voltas > 0 or envio == "enviado"):
                # Falhou de novo sem fazer nada (ou foi interrompida): ainda não dá para dizer que voltou.
                await self._pausar(t, r, pausa)
                return False
            await self._despausar()
        try:
            return await self._fechar(t, r, envio, estourou_tempo)
        finally:
            # Por último, com o estado final já gravado: o custo entra no trabalho sem brigar com quem o fechou.
            await self._gravar_custo(t, r, round((self._agora() - inicio).total_seconds()))

    async def _fechar(self, t: Trabalho, r: ResultadoSessao, envio: str, estourou_tempo: bool) -> bool:
        if envio == "enviado":
            self._log("trabalho-feito", id=t.id, post=t.post)
            return True
        if envio == "desconhecido":
            # Marcar erro aqui mandaria "deu erro" ao Rafael, talvez com a prévia nova já no WhatsApp. Se o envio não
            # chegou, o trabalho segue em_andamento e o próximo ciclo o fecha como órfão.
            self._log("envio-nao-conferido", id=t.id)
            return True
        desfecho = ("desligado" if self._parando else "tempo" if estourou_tempo else "voltas" if r.estourou_voltas
                    else "sem-envio" if r.ok else "falha")
        await self._marcar_erro(t, desfecho, linha_de_erro(r.ultimo_texto) or (None if r.ok else r.erro))
        return True

    async def _gravar_custo(self, t: Trabalho, r: ResultadoSessao, segundos: int) -> None:
        """Soma o que esta sessão gastou ao `custo` do trabalho. Sessão sem medida (custo e tokens vazios) não grava.
        Falhar aqui não muda o desfecho do trabalho."""
        medido = r.custo_usd is not None or bool(r.tokens_entrada or r.tokens_saida)
        try:
            atual = next((x for x in await self.repo.trabalhos() if x.id == t.id), None)
            if atual is None or not (medido or (atual.custo or {}).get("imagens")):
                return
            c = dict(atual.custo or {})
            atual.custo = {
                **c,        # o que a rota de imagens somou no meio da sessão (imagens, usd_imagens) fica
                "motor": self.nome_motor, "modelo": r.modelo or c.get("modelo"),
                "usd": round(float(c.get("usd") or 0) + float(r.custo_usd or 0), 6),
                "tokens_entrada": int(c.get("tokens_entrada") or 0) + r.tokens_entrada,
                "tokens_cache": int(c.get("tokens_cache") or 0) + r.tokens_cache,
                "tokens_saida": int(c.get("tokens_saida") or 0) + r.tokens_saida,
                "buscas": int(c.get("buscas") or 0) + r.buscas, "voltas": int(c.get("voltas") or 0) + r.voltas,
                "segundos": int(c.get("segundos") or 0) + segundos, "sessoes": int(c.get("sessoes") or 0) + 1,
            }
            await self.repo.gravar_trabalho(atual)
        except Exception as exc:  # noqa: BLE001
            self._log("backend-erro", ao="gravar o custo", id=t.id, motivo=self._motivo(exc))
            return
        try:
            # O Rafael vê o gasto no fim de cada trabalho (pedido dele, 16/12/2026). Sai depois da prévia.
            post = next((p for p in await self.repo.posts() if p.id == atual.post), None) if atual.post else None
            irmaos = [x for x in await self.repo.trabalhos() if atual.post and x.post == atual.post and x.custo]
            total = round(sum(float(x.custo.get("usd") or 0) for x in irmaos), 6) if len(irmaos) > 1 else None
            await trabalhos.por_aviso(self.redis, self._limpo(msg_custo(atual, post, total)), atual.post, depois=True)
        except Exception as exc:  # noqa: BLE001
            self._log("backend-erro", ao="avisar o custo", id=t.id, motivo=self._motivo(exc))

    # ── a referência do "faz um desse" ──

    def _pasta_da_referencia(self, t: Trabalho) -> str:
        return os.path.join(self.workspace, *PASTA_REFERENCIAS.split("/"), t.id)

    async def _por_referencia(self, t: Trabalho) -> dict | None:
        """Baixa as lâminas da referência para a pasta do conteúdo, onde a sessão consegue olhar. Devolve o que entra
        no pedido; None quando o trabalho não tem referência ou ela não pôde ser lida (a sessão segue sem ela)."""
        ref = t.referencia or {}
        if not ref.get("arquivos"):
            return None
        try:
            pasta = self._pasta_da_referencia(t)
            await asyncio.to_thread(os.makedirs, pasta, exist_ok=True)
            caminhos = []
            for caminho in ref["arquivos"][:referencia.MAX_IMAGENS]:
                dados = await self.repo.baixar(caminho)
                nome = os.path.basename(caminho)
                await asyncio.to_thread(lambda n=nome, d=dados: open(os.path.join(pasta, n), "wb").write(d))
                caminhos.append(f"{PASTA_REFERENCIAS}/{t.id}/{nome}")
            self._log("referencia-pronta", id=t.id, imagens=len(caminhos), origem=ref.get("origem"))
            return {"arquivos": caminhos, "origem": ref.get("origem"), "legenda": ref.get("legenda") or ""}
        except Exception as exc:  # noqa: BLE001
            self._log("backend-erro", ao="trazer a referência", id=t.id, motivo=self._motivo(exc))
            return None

    async def _rodar_sessao(self, t: Trabalho) -> tuple[ResultadoSessao, bool]:
        pedido = PedidoSessao(prompt=montar_pedido(t, await self._por_referencia(t)), cwd=self.workspace, teto_voltas=self.teto_voltas)
        tarefa = asyncio.ensure_future(self.executar(pedido))
        self._sessao = tarefa
        estourou_tempo = False
        try:
            prontas, _ = await asyncio.wait({tarefa}, timeout=self.teto_s)
            if not prontas:
                estourou_tempo = not self._parando
                # O executor mata o processo ao ser cancelado. Se não devolver dentro da graça, o laço segue sem
                # ele: um executor preso não pode travar a fila.
                tarefa.cancel()
                prontas, _ = await asyncio.wait({tarefa}, timeout=self.graca_s)
            if not prontas or tarefa.cancelled():
                return ResultadoSessao(ok=False, erro="interrompido"), estourou_tempo
            if tarefa.exception() is not None:
                return ResultadoSessao(ok=False, erro=str(tarefa.exception())), estourou_tempo
            return tarefa.result(), estourou_tempo
        finally:
            self._sessao = None
            if (t.referencia or {}).get("arquivos"):
                await asyncio.to_thread(shutil.rmtree, self._pasta_da_referencia(t), True)

    async def _conferir_envio(self, t: Trabalho, versao_antes: int | None) -> str:
        """O envio aconteceu? O trabalho saiu de `em_andamento`, ou o post ganhou versão. "enviado" | "nao" | "desconhecido"."""
        for tentativa in range(3):
            try:
                atual = next((x for x in await self.repo.trabalhos() if x.id == t.id), None)
                if not atual or atual.estado != "em_andamento":
                    return "enviado"
                if versao_antes is not None:
                    agora = await self._versao(t.post)
                    if agora is not None and agora > versao_antes:
                        return "enviado"
                return "nao"
            except Exception as exc:  # noqa: BLE001
                self._log("backend-erro", ao="conferir o envio", id=t.id, tentativa=tentativa + 1, motivo=self._motivo(exc))
                await asyncio.sleep(self.pausa_conferencia_s)
        return "desconhecido"

    async def _marcar_erro(self, t: Trabalho, desfecho: str, detalhe: str | None = None) -> bool:
        mensagem = self._limpo(mensagem_de_erro(desfecho, self._limpo(detalhe) if detalhe else None, self.teto_s))
        try:
            await trabalhos.mudar_estado(self.repo, self.redis, t.id, "erro", mensagem, agora=self._agora())
        except Exception as exc:  # noqa: BLE001
            # Não conseguiu avisar: o trabalho segue em_andamento e o próximo ciclo tenta de novo como órfão.
            self._log("backend-erro", ao="marcar erro", id=t.id, desfecho=desfecho, motivo=self._motivo(exc))
            return False
        self._log("orfao-erro" if desfecho == "orfao" else "trabalho-erro", id=t.id, desfecho=desfecho, mensagem=mensagem)
        return True

    # ── o laço ──

    async def rodar(self) -> None:
        """Só devolve depois de `parar()`, com a sessão em curso já encerrada e o trabalho fechado."""
        self._log("subiu", intervalo_s=self.intervalo_s, teto_min=round(self.teto_s / 60), teto_voltas=self.teto_voltas,
                  workspace=self.workspace)
        while not self._parando:
            fez = False
            try:
                fez = await self.ciclo()
            except Exception as exc:  # noqa: BLE001 — o laço nunca morre
                self._log("erro-do-laco", motivo=self._motivo(exc))
            if self._parando:
                break
            if not fez:
                await self._dormir(self.intervalo_s)
        self._log("parado")

    def parar(self) -> None:
        """Desligamento limpo: interrompe a sessão em curso (o trabalho vira `erro` com aviso) e solta o laço."""
        if self._parando:
            return
        self._parando = True
        self._log("parando", no_meio_de_trabalho=self._sessao is not None)
        if self._sessao is not None:
            self._sessao.cancel()
        self._parada.set()
