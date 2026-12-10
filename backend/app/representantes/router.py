"""POST /api/webhooks/representante: rota pública do formulário de representantes do site.

Sem login (o formulário é público), então a proteção é: Origin do site ou nenhum (curl),
corpo de até 8 KB, validação estrita dos campos, limite por IP e campo isca. O CORS desta rota
é do `RepresentanteCorsMiddleware` (abaixo), e não do CORS global do CRM.
"""
import asyncio
import json
import logging

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response
from pydantic import ValidationError
from starlette.datastructures import Headers, MutableHeaders

from app.representantes.service import (
    ORIGENS_PERMITIDAS,
    PATH,
    TAMANHO_MAX,
    Cadastro,
    dentro_do_limite,
    gravar_representante,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["representantes"])


def _erro(status: int, mensagem: str) -> JSONResponse:
    return JSONResponse({"ok": False, "error": mensagem}, status_code=status)


def _ip(request: Request) -> str:
    # O Traefik acrescenta o IP que viu ao fim do X-Forwarded-For; o começo vem do cliente.
    xff = request.headers.get("x-forwarded-for", "")
    partes = [p.strip() for p in xff.split(",") if p.strip()]
    if partes:
        return partes[-1]
    return request.client.host if request.client else "desconhecido"


async def _ler_corpo(request: Request) -> bytes | None:
    """Lê o corpo até TAMANHO_MAX; None se passar."""
    declarado = request.headers.get("content-length")
    if declarado and declarado.isdigit() and int(declarado) > TAMANHO_MAX:
        return None
    corpo = bytearray()
    async for pedaco in request.stream():
        corpo.extend(pedaco)
        if len(corpo) > TAMANHO_MAX:
            return None
    return bytes(corpo)


def _mensagem(erro: ValidationError) -> str:
    primeiro = erro.errors()[0]
    campo = ".".join(str(p) for p in primeiro.get("loc", ())) or "corpo"
    msg = str(primeiro.get("msg", "inválido")).removeprefix("Value error, ")
    return f"{campo}: {msg}"


@router.post(PATH)
async def receber_representante(request: Request):
    origem = request.headers.get("origin")
    if origem and origem not in ORIGENS_PERMITIDAS:
        return _erro(403, "Origem não permitida")

    corpo = await _ler_corpo(request)
    if corpo is None:
        return _erro(413, "Cadastro grande demais")

    if not await dentro_do_limite(getattr(request.app.state, "redis", None), _ip(request)):
        return _erro(429, "Muitos envios. Tente de novo em alguns minutos.")

    try:
        dados = json.loads(corpo)
    except (ValueError, UnicodeDecodeError):
        return _erro(400, "JSON inválido")
    if not isinstance(dados, dict):
        return _erro(400, "JSON inválido")

    try:
        cadastro = Cadastro.model_validate(dados)
    except ValidationError as e:
        return _erro(400, _mensagem(e))

    if cadastro.website:
        logger.info("representante: isca preenchida, descartado (ip=%s)", _ip(request))
        return {"ok": True, "id": None}

    linha = cadastro.model_dump(exclude={"website"})
    try:
        novo_id = await asyncio.to_thread(gravar_representante, linha)
    except Exception:
        logger.exception("representante: falha ao gravar")
        return _erro(500, "Não foi possível salvar agora. Tente de novo.")

    logger.info("representante: cadastro %s gravado (origem=%s)", novo_id, cadastro.origem)
    return {"ok": True, "id": novo_id}


class RepresentanteCorsMiddleware:
    """CORS só desta rota, para as origens do site.

    Fica por FORA do CORSMiddleware global (adicionado depois dele em main.py), porque o
    global responde o preflight sozinho e recusaria a origem do site. As demais rotas não
    passam por aqui, então o site nunca ganha acesso ao resto da API.
    """

    def __init__(self, app, path: str = PATH, origens: frozenset[str] = ORIGENS_PERMITIDAS):
        self.app = app
        self.path = path
        self.origens = origens

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["path"].rstrip("/") != self.path:
            await self.app(scope, receive, send)
            return

        headers = Headers(scope=scope)
        origem = headers.get("origin")
        permitida = origem in self.origens

        if scope["method"] == "OPTIONS":
            if permitida and "access-control-request-method" in headers:
                resposta = Response(status_code=204, headers={
                    "Access-Control-Allow-Origin": origem,
                    "Access-Control-Allow-Methods": "POST, OPTIONS",
                    "Access-Control-Allow-Headers": "Content-Type",
                    "Access-Control-Max-Age": "86400",
                    "Vary": "Origin",
                })
            else:
                resposta = Response("CORS não permitido", status_code=403, headers={"Vary": "Origin"})
            await resposta(scope, receive, send)
            return

        if not permitida:
            await self.app(scope, receive, send)
            return

        async def send_com_cors(mensagem):
            if mensagem["type"] == "http.response.start":
                h = MutableHeaders(scope=mensagem)
                h["Access-Control-Allow-Origin"] = origem
                # O CORS global marca credentials=true; aqui não há cookie nem sessão.
                if "access-control-allow-credentials" in h:
                    del h["access-control-allow-credentials"]
                h.add_vary_header("Origin")
            await send(mensagem)

        await self.app(scope, receive, send_com_cors)
