"""Token do estúdio de feed (PC do Rafael). Comparação em tempo constante."""
import hmac
from typing import Annotated

from fastapi import Header, HTTPException

from app.config import settings


def exigir_token(x_agente_token: Annotated[str | None, Header()] = None) -> None:
    esperado = getattr(settings, "agente_feed_token", None)
    if not esperado:
        raise HTTPException(503, {"erro": "nao_configurado", "mensagem": "agente de feed desligado no backend"})
    if not x_agente_token or not hmac.compare_digest(x_agente_token.encode("utf-8"), esperado.encode("utf-8")):
        raise HTTPException(401, {"erro": "token", "mensagem": "token inválido"})
