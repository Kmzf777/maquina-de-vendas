"""Geração de imagem para o estúdio de feed (18/12/2026): cena realista, pacote, ícone, selo.

Quem fala com o Gemini é o backend. A sessão do estúdio (Claude ou Gemini) nunca vê a chave: ela roda
`python instagram/feed/estudio.py imagem ...`, que chama `POST /api/agente-feed/imagens` com o token do agente.
As fotos da base e os pacotes do catálogo vão como REFERÊNCIA (o arquivo, não a descrição), que é o que segura a
fidelidade do rótulo. Cada imagem entra no custo do trabalho (`custo.imagens`, `custo.usd_imagens`) e há um teto por
trabalho (`FEED_IMAGENS_TETO`), para uma sessão em laço não gastar sem fim.

Preços (ai.google.dev/gemini-api/docs/pricing, lidos em 18/12/2026): a imagem sai em tokens de saída, a US$ 120 por
milhão no gemini-3-pro-image (cerca de US$ 0,134 por imagem em 1K ou 2K) e US$ 60 por milhão no gemini-3.1-flash-image
(cerca de US$ 0,10 em 2K). A entrada (prompt e referências) é centavo de centavo e não entra na conta.
"""
from __future__ import annotations

import asyncio
import os
from dataclasses import dataclass

MODELOS = {"alta": "gemini-3-pro-image", "rapida": "gemini-3.1-flash-image"}
PRECO_POR_MILHAO = {"gemini-3-pro-image": 120.0, "gemini-3.1-flash-image": 60.0}
PRECO_TABELA = {"gemini-3-pro-image": 0.134, "gemini-3.1-flash-image": 0.101}     # quando o uso não vem na resposta
PROPORCOES = ("4:5", "1:1", "3:4", "4:3", "16:9", "9:16")
TIPOS_REFERENCIA = ("image/png", "image/jpeg", "image/webp")
MAX_REFERENCIAS = 6
LIMITE_PROMPT = 6000
TETO_PADRAO = 30
TAMANHO = "2K"


class ErroImagem(Exception):
    """O modelo respondeu, mas não dá para usar (sem imagem, bloqueio de segurança). A frase vai para a sessão."""


@dataclass
class Imagem:
    dados: bytes
    mime: str
    usd: float
    modelo: str


def teto() -> int:
    try:
        n = int((os.environ.get("FEED_IMAGENS_TETO") or "").strip())
    except ValueError:
        return TETO_PADRAO
    return n if n > 0 else TETO_PADRAO


def preco(modelo: str, tokens_saida: int) -> float:
    if tokens_saida > 0 and modelo in PRECO_POR_MILHAO:
        return round(tokens_saida * PRECO_POR_MILHAO[modelo] / 1_000_000, 6)
    return PRECO_TABELA.get(modelo, 0.134)


def _gerar(prompt: str, referencias: list[tuple[bytes, str]], modelo: str, proporcao: str) -> Imagem:
    from google.genai import types

    from app.agent.gemini_client import get_genai_client

    partes = [types.Part.from_bytes(data=d, mime_type=m) for d, m in referencias] + [prompt]
    try:
        formato = types.ImageConfig(aspect_ratio=proporcao, image_size=TAMANHO)
    except Exception:  # noqa: BLE001 — SDK sem `image_size`: sai no tamanho padrão do modelo
        formato = types.ImageConfig(aspect_ratio=proporcao)
    r = get_genai_client().models.generate_content(
        model=modelo, contents=partes, config=types.GenerateContentConfig(response_modalities=["IMAGE"], image_config=formato))
    candidato = (r.candidates or [None])[0]
    for parte in (getattr(getattr(candidato, "content", None), "parts", None) or []):
        dado = getattr(parte, "inline_data", None)
        if dado is not None and dado.data:          # só a primeira: o modelo às vezes devolve mais de uma
            uso = getattr(r, "usage_metadata", None)
            return Imagem(dados=dado.data, mime=dado.mime_type or "image/png", modelo=modelo,
                          usd=preco(modelo, int(getattr(uso, "candidates_token_count", 0) or 0)))
    motivo = getattr(candidato, "finish_reason", None) or getattr(getattr(r, "prompt_feedback", None), "block_reason", None)
    raise ErroImagem(f"o modelo não devolveu imagem{f' ({motivo})' if motivo else ''}; mude o pedido e tente de novo")


async def gerar_padrao(prompt: str, referencias: list[tuple[bytes, str]], modelo: str, proporcao: str) -> Imagem:
    return await asyncio.to_thread(_gerar, prompt, referencias, modelo, proporcao)


async def contar(repo, trabalho_id: str, usd: float) -> int:
    """Soma a imagem ao custo do trabalho, sem mexer no que o motor já gravou. Devolve quantas o trabalho já tem."""
    t = next((x for x in await repo.trabalhos() if x.id == trabalho_id), None)
    if t is None:
        return 0
    c = dict(t.custo or {})
    c["imagens"] = int(c.get("imagens") or 0) + 1
    c["usd_imagens"] = round(float(c.get("usd_imagens") or 0) + usd, 6)
    t.custo = c
    await repo.gravar_trabalho(t)
    return c["imagens"]
