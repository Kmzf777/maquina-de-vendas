"""Custos do robô do blog (pedido do Rafael, 06/12/2026): quanto custou cada post e quanto o robô gastou no mês.

O que custa dinheiro a mais (o resto é fixo: VPS, Shopify):
- Gemini: tokens de entrada e de saída (o "thinking" entra como saída), por modelo e por data;
- busca no Google pelo Gemini: 5.000 grátis por mês, depois US$ 14 por 1.000;
- WhatsApp: a mensagem de serviço dentro da janela de 24 h é grátis até 1.000 por mês por número; o modelo de
  utilidade (quando a janela fecha) custa BLOG_PRECO_TEMPLATE_BRL, da tabela da Meta para o Brasil.
Preços lidos em 06/12/2026 em aistudio.google.com/docs/pricing e developers.facebook.com/docs/whatsapp/pricing.
Cada gasto vira uma linha em `blog_custos`; o cartão de revisão mostra o custo do post e o dia 1 traz o resumo do mês.
"""
from __future__ import annotations

import os
from datetime import date, datetime, timezone
from typing import Callable

# (modelo, vale a partir de) -> (US$ por 1M de entrada, US$ por 1M de saída)
PRECOS: dict[str, list[tuple[date, float, float]]] = {
    "gemini-3.8-flash": [(date(2026, 1, 1), 0.75, 3.75), (date(2027, 1, 1), 1.50, 7.50)],
    # Transcrição de áudio da central (settings.transcription_model). Preço de ENTRADA DE ÁUDIO (0,30) e saída (0,40), conferido em 11/12/2026 no blog do Google e em ai.google.dev/pricing.
    "gemini-2.5-flash-lite": [(date(2026, 1, 1), 0.30, 0.40)],
}
BUSCAS_GRATIS_MES = 5000
BUSCA_USD_POR_1000 = 14.0
MESES = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro", "novembro", "dezembro"]


def _preco(modelo: str, quando: datetime) -> tuple[float, float] | None:
    if os.environ.get("BLOG_PRECO_ENTRADA_USD") and os.environ.get("BLOG_PRECO_SAIDA_USD"):
        return float(os.environ["BLOG_PRECO_ENTRADA_USD"]), float(os.environ["BLOG_PRECO_SAIDA_USD"])
    vigentes = [(d, e, s) for d, e, s in PRECOS.get(modelo, []) if d <= quando.date()]
    return (vigentes[-1][1], vigentes[-1][2]) if vigentes else None


def custo_tokens(modelo: str, entrada: int, saida: int, quando: datetime) -> float | None:
    p = _preco(modelo, quando)
    if p is None:
        return None
    return entrada / 1_000_000 * p[0] + saida / 1_000_000 * p[1]


def custo_buscas(ja_no_mes: int, novas: int) -> float:
    pagas = max(0, ja_no_mes + novas - max(BUSCAS_GRATIS_MES, ja_no_mes))
    return round(pagas * BUSCA_USD_POR_1000 / 1000, 6)


def _brl(v: float) -> str:
    return f"R$ {v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _mil(n: int) -> str:
    return f"{n:,}".replace(",", ".")


def _usd(v: float) -> str:
    return f"US$ {v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


class Medidor:
    def __init__(self, repo, *, agora: Callable[[], datetime] | None = None):
        self.repo = repo
        self._agora = agora or (lambda: datetime.now(timezone.utc))

    async def _gravar(self, guia_id: str | None, item: str, *, entrada=0, saida=0, buscas=0, mensagens=0, usd=0.0, brl=0.0, modelo=None):
        await self.repo.gravar_custo({
            "quando": self._agora().isoformat(), "guia_id": guia_id, "item": item, "modelo": modelo,
            "tokens_entrada": int(entrada), "tokens_saida": int(saida), "buscas": int(buscas), "mensagens": int(mensagens),
            "usd": round(float(usd), 6), "brl": round(float(brl), 4),
        })

    async def tokens(self, guia_id: str | None, modelo: str, entrada: int, saida: int, item: str = "gemini") -> None:
        usd = custo_tokens(modelo, entrada, saida, self._agora())
        await self._gravar(guia_id, item, entrada=entrada, saida=saida, usd=usd or 0.0, modelo=modelo)

    async def buscas(self, guia_id: str | None, n: int) -> None:
        mes = self._agora().strftime("%Y-%m")
        ja = sum(c["buscas"] for c in await self.repo.custos() if c["quando"][:7] == mes)
        await self._gravar(guia_id, "busca", buscas=n, usd=custo_buscas(ja, n))

    async def whatsapp(self, guia_id: str | None, tipo: str) -> None:
        if tipo == "template":
            await self._gravar(guia_id, "whatsapp_template", mensagens=1, brl=float(os.environ.get("BLOG_PRECO_TEMPLATE_BRL") or 0))
        else:
            await self._gravar(guia_id, "whatsapp", mensagens=1)

    @staticmethod
    def _somar(linhas: list[dict]) -> dict:
        return {
            "usd": sum(float(c["usd"] or 0) for c in linhas), "brl_extra": sum(float(c["brl"] or 0) for c in linhas),
            "buscas": sum(c["buscas"] for c in linhas), "mensagens": sum(c["mensagens"] for c in linhas if c["item"] == "whatsapp"),
            "templates": sum(c["mensagens"] for c in linhas if c["item"] == "whatsapp_template"),
            "tokens_entrada": sum(c["tokens_entrada"] for c in linhas), "tokens_saida": sum(c["tokens_saida"] for c in linhas),
        }

    async def resumo_guia(self, guia_id: str) -> dict:
        return self._somar([c for c in await self.repo.custos() if c["guia_id"] == guia_id])

    async def resumo_mes(self, ano_mes: str, *, central: bool | None = None) -> dict:
        """central=None: tudo; True: só a central (item central_*); False: tudo menos a central."""
        linhas = [c for c in await self.repo.custos() if c["quando"][:7] == ano_mes]
        if central is not None:
            linhas = [c for c in linhas if str(c["item"]).startswith("central_") == central]
        return self._somar(linhas)


def texto_custo_guia(r: dict, cotacao: float) -> str:
    total = r["usd"] * cotacao + r["brl_extra"]
    return f"💰 Custo deste post até aqui: {_brl(total)} ({_usd(r['usd'])} de IA, {r['buscas']} buscas, {r['mensagens']} mensagens)"


def texto_resumo_mes(ano_mes: str, r: dict, publicados: int, cotacao: float) -> str:
    total = r["usd"] * cotacao + r["brl_extra"]
    ano, mes = ano_mes.split("-")
    medio = f"; custo médio por post publicado: {_brl(total / publicados)}" if publicados else ""
    return (f"📊 Custos do robô do blog em {MESES[int(mes) - 1]} de {ano}: {_brl(total)}\n"
            f"• IA (Gemini): {_usd(r['usd'])} ({_mil(r['tokens_entrada'])} tokens de entrada, {_mil(r['tokens_saida'])} de saída)\n"
            f"• Buscas no Google: {r['buscas']} (5.000 grátis por mês)\n"
            f"• WhatsApp: {r['mensagens']} mensagens na janela (grátis até 1.000/mês) e {r['templates']} modelos de utilidade ({_brl(r['brl_extra'])})\n"
            f"• {publicados} posts publicados{medio}\n"
            f"Câmbio usado: {_brl(cotacao)} por dólar. VPS e Shopify são custo fixo e ficam fora.")


async def cotacao() -> float:
    """Dólar do dia; sem câmbio, o valor de referência (BLOG_COTACAO_REFERENCIA, padrão 5,5)."""
    try:
        from app.fx.service import get_usd_brl
        return (await get_usd_brl()).rate
    except Exception:  # noqa: BLE001
        return float(os.environ.get("BLOG_COTACAO_REFERENCIA") or 5.5)
