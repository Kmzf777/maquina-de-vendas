"""O estúdio do agente de feed na VPS, no serviço `estudio` (python -m app.feed.estudio.worker).

Liga com FEED_ESTUDIO_ATIVO=true. Sem isso o processo fica parado, sem reiniciar em laço no Swarm (como o blog faz
sem BLOG_ATIVO). Variáveis (docs/agente-feed.md):

  FEED_API_URL                 a API pela rede interna (o docker-compose define); o `estudio.py enviar` manda para ela
  FEED_API_TOKEN               opcional: sem ele vale o AGENTE_FEED_TOKEN do próprio backend
  FEED_ESTUDIO_MOTOR           `gemini` (padrão: laço próprio com a GEMINI_API_KEY do backend) ou `claude` (Claude Code
                               CLI; com ANTHROPIC_API_KEY é pago por uso, sem ela usa o login feito no contêiner)
  FEED_ESTUDIO_MODELO          opcional, o modelo da sessão (padrão do Gemini: gemini-3.8-flash)
  FEED_ESTUDIO_TETO_USD        opcional, teto de gasto por trabalho no motor Gemini, em dólar (padrão 1.5)
  FEED_ESTUDIO_TETO_MIN        opcional, teto de tempo por trabalho (padrão 20)
  FEED_ESTUDIO_TETO_VOLTAS     opcional, teto de chamadas de ferramenta por trabalho (padrão 400)
  FEED_ESTUDIO_INTERVALO_S     opcional, espera entre consultas à fila vazia (padrão 30)
  FEED_ESTUDIO_WORKSPACE       opcional, a pasta do conteúdo (padrão /workspace)
"""
from __future__ import annotations

import asyncio
import logging
import os
import signal
from dataclasses import dataclass
from typing import Mapping

from app.feed.estudio.pedido import ESTUDIO_MD, ESTUDIO_PY
from app.feed.estudio.motor_gemini import TETO_USD, criar_executor_gemini
from app.feed.estudio.servico import INTERVALO_S, TETO_S, TETO_VOLTAS, Estudio
from app.feed.estudio.sessao import criar_executor

MOTORES = {"gemini": "Gemini", "claude": "Claude"}

logger = logging.getLogger(__name__)


class ConfigIncompleta(RuntimeError):
    pass


@dataclass
class Config:
    url: str
    token: str
    workspace: str
    modelo: str | None
    teto_s: float
    teto_voltas: int
    intervalo_s: float
    motor: str = "gemini"
    teto_usd: float = TETO_USD


def ativo(env: Mapping[str, str] | None = None) -> bool:
    env = os.environ if env is None else env
    return (env.get("FEED_ESTUDIO_ATIVO") or "").strip().lower() == "true"


def _positivo(bruto: str | None, padrao: float) -> float:
    try:
        n = float((bruto or "").strip())
    except ValueError:
        return padrao
    return n if 0 < n < float("inf") else padrao


def ler_config(env: Mapping[str, str]) -> Config:
    url = (env.get("FEED_API_URL") or "").strip()
    token = (env.get("FEED_API_TOKEN") or env.get("AGENTE_FEED_TOKEN") or "").strip()
    faltam = [nome for nome, valor in (("FEED_API_URL (o endereço interno da API)", url),
                                       ("AGENTE_FEED_TOKEN (o token do agente de feed)", token)) if not valor]
    if faltam:
        raise ConfigIncompleta(f"o estúdio não subiu: falta no ambiente {' e '.join(faltam)}")
    motor = (env.get("FEED_ESTUDIO_MOTOR") or "").strip().lower() or "gemini"
    if motor not in MOTORES:
        raise ConfigIncompleta(f"o estúdio não subiu: FEED_ESTUDIO_MOTOR tem de ser {' ou '.join(MOTORES)}")
    return Config(
        motor=motor, teto_usd=_positivo(env.get("FEED_ESTUDIO_TETO_USD"), TETO_USD),
        url=url, token=token,
        workspace=(env.get("FEED_ESTUDIO_WORKSPACE") or "").strip() or "/workspace",
        modelo=(env.get("FEED_ESTUDIO_MODELO") or "").strip() or None,
        teto_s=_positivo(env.get("FEED_ESTUDIO_TETO_MIN"), TETO_S / 60) * 60,
        teto_voltas=round(_positivo(env.get("FEED_ESTUDIO_TETO_VOLTAS"), TETO_VOLTAS)),
        intervalo_s=_positivo(env.get("FEED_ESTUDIO_INTERVALO_S"), INTERVALO_S),
    )


def nome_do_motor(c: Config, env: Mapping[str, str]) -> str:
    """Como o motor aparece nos avisos e no gasto. Claude sem chave de API roda pelo login da assinatura do Rafael."""
    if c.motor == "claude" and not (env.get("ANTHROPIC_API_KEY") or "").strip():
        return "Claude (assinatura)"
    return MOTORES[c.motor]


def extras_da_sessao(c: Config, env: Mapping[str, str]) -> dict[str, str]:
    """O que entra no ambiente fechado da sessão além da lista de `sessao.ENV_PASSA`. A chave da Anthropic só passa
    quando o motor é o Claude (com ela o CLI cobra por uso e dispensa o login); a do Gemini nunca passa: quem fala
    com o Gemini é o processo do estúdio, não o comando que a sessão roda."""
    extras = {"FEED_API_URL": c.url, "FEED_API_TOKEN": c.token}
    chave = (env.get("ANTHROPIC_API_KEY") or "").strip()
    if c.motor == "claude" and chave:
        extras["ANTHROPIC_API_KEY"] = chave
    return extras


def montar(redis, repo, env: Mapping[str, str] | None = None) -> Estudio:
    env = os.environ if env is None else env
    c = ler_config(env)
    extras = extras_da_sessao(c, env)
    gemini = (env.get("GEMINI_API_KEY") or "").strip()
    if c.motor == "claude":
        executar = criar_executor(modelo=c.modelo, env=env, extras=extras, exigir=(ESTUDIO_MD, ESTUDIO_PY))
    else:
        executar = criar_executor_gemini(modelo=c.modelo, chave=gemini, env=env, extras=extras, exigir=(ESTUDIO_MD, ESTUDIO_PY),
                                         teto_usd=c.teto_usd)
    segredos = [c.token, gemini, (env.get("ANTHROPIC_API_KEY") or "").strip()]
    return Estudio(repo=repo, redis=redis, executar=executar, workspace=c.workspace, segredos=segredos,
                   intervalo_s=c.intervalo_s, teto_s=c.teto_s, teto_voltas=c.teto_voltas, nome_motor=nome_do_motor(c, env))


async def _parado() -> None:
    await asyncio.Event().wait()    # parado, sem reiniciar em laço no Swarm


async def principal() -> None:
    import redis.asyncio as aioredis

    from app.config import settings
    from app.db.supabase import get_supabase
    from app.feed.repo import RepoSupabase

    try:
        estudio = montar(aioredis.from_url(settings.redis_url, decode_responses=True), RepoSupabase(get_supabase()))
    except ConfigIncompleta as exc:
        logger.error("[ESTUDIO] %s", exc)
        await _parado()
        return
    laco = asyncio.get_running_loop()
    for sinal in (signal.SIGTERM, signal.SIGINT):
        try:
            # O Swarm manda SIGTERM a cada deploy: a sessão em curso é encerrada e o trabalho fechado com aviso.
            laco.add_signal_handler(sinal, estudio.parar)
        except NotImplementedError:     # Windows
            pass
    logger.info("[ESTUDIO] estúdio de feed no ar (motor %s)", estudio.nome_motor)
    await estudio.rodar()


if __name__ == "__main__":
    from app.logging_setup import setup_logging
    from app.observability import init_sentry

    setup_logging()
    init_sentry()
    if not ativo():
        logger.warning("[ESTUDIO] FEED_ESTUDIO_ATIVO não é true: o estúdio de feed fica parado")
        asyncio.run(_parado())
    asyncio.run(principal())
