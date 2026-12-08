"""Cadastro de representantes que chega do formulário "Seja nosso representante" do site.

Grava em `public.representantes` (supabase/migrations/20261208_representantes.sql). A aba
/representantes do CRM (só admin) lê a mesma tabela.
"""
import logging
import re
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.db.supabase import get_supabase

logger = logging.getLogger(__name__)

PATH = "/api/webhooks/representante"

# Origens do site que podem chamar o webhook pelo navegador. A loja migrou para
# cafecanastra.com em 08/12/2026 (lojateste redireciona para lá), por isso as duas entram.
ORIGENS_PERMITIDAS: frozenset[str] = frozenset({
    "https://lojateste.cafecanastra.com",
    "https://avzzvp-w1.myshopify.com",
    "https://cafecanastra.com",
    "https://www.cafecanastra.com",
})

TAMANHO_MAX = 8 * 1024  # bytes
LIMITE_POR_IP = 5       # cadastros por IP na janela
JANELA_S = 600          # 10 minutos

MARCAS = Literal["1", "2 a 5", "mais de 5"]
VENDE_POR_MES = Literal["até R$ 5 mil", "R$ 5 a 10 mil", "R$ 10 a 20 mil", "mais de R$ 20 mil"]

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _vazio_vira_nulo(v):
    if isinstance(v, str) and not v.strip():
        return None
    return v


class Cadastro(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    nome: str = Field(min_length=1, max_length=120)
    whatsapp: str = Field(min_length=1, max_length=40)
    email: Optional[str] = Field(default=None, max_length=200)
    atende_cafeterias: bool = False
    atende_emporios: bool = False
    atende_supermercados: bool = False
    atende_outros: bool = False
    outros_pontos: Optional[str] = Field(default=None, max_length=300)
    marcas_que_vende: Optional[MARCAS] = None
    vende_por_mes: Optional[VENDE_POR_MES] = None
    origem: str = Field(default="site", max_length=100)
    # Isca: campo escondido no formulário. Gente não preenche; robô sim.
    website: str = Field(default="", max_length=500)

    @field_validator("email", "outros_pontos", "marcas_que_vende", "vende_por_mes", mode="before")
    @classmethod
    def _opcionais(cls, v):
        return _vazio_vira_nulo(v)

    @field_validator("origem", mode="before")
    @classmethod
    def _origem(cls, v):
        return _vazio_vira_nulo(v) or "site"

    @field_validator("whatsapp")
    @classmethod
    def _whatsapp(cls, v: str) -> str:
        digitos = re.sub(r"\D", "", v)
        if len(digitos) in (12, 13) and digitos.startswith("55"):
            digitos = digitos[2:]
        if len(digitos) not in (10, 11) or digitos[0] == "0":
            raise ValueError("WhatsApp inválido: informe DDD + número")
        return digitos

    @field_validator("email")
    @classmethod
    def _email(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        v = v.lower()
        if not _EMAIL_RE.match(v):
            raise ValueError("e-mail inválido")
        return v


def gravar_representante(linha: dict) -> str:
    """Insere o cadastro e devolve o id (uuid). Síncrono: chamar via asyncio.to_thread."""
    res = get_supabase().table("representantes").insert(linha).execute()
    return res.data[0]["id"]


async def dentro_do_limite(redis, ip: str) -> bool:
    """Conta o cadastro do IP na janela. Redis fora do ar não barra ninguém."""
    if redis is None:
        return True
    chave = f"representante:rl:{ip}"
    try:
        n = await redis.incr(chave)
        if n == 1:
            await redis.expire(chave, JANELA_S)
        return n <= LIMITE_POR_IP
    except Exception:
        logger.warning("representante: limite por IP indisponível (Redis)", exc_info=True)
        return True
