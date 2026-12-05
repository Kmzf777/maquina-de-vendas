"""O Chromium do robô do blog (Playwright, sem tela, só no serviço `blog`).

Dois usos: ler uma página que a busca do Gemini não consegue ler (site que só monta o texto com JavaScript) e
tirar a foto da prévia do guia para mandar no WhatsApp.

Segurança: o modelo escolhe a URL, e o processo roda dentro da rede Docker da VPS. Só http(s) para endereço
público; nome sem ponto (`api`, `redis`, `supabase_kong`) e IP privado/loopback são recusados.
"""
from __future__ import annotations

import asyncio
import ipaddress
import socket
from urllib.parse import urlparse

LIMITE_TEXTO = 15_000


class UrlProibida(ValueError):
    pass


def conferir_url(url: str) -> str:
    u = urlparse(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        raise UrlProibida(f"só http(s): {url}")
    host = u.hostname
    if "." not in host or host.endswith((".local", ".internal", ".lan")):
        raise UrlProibida(f"endereço interno: {host}")
    try:
        ips = {i[4][0] for i in socket.getaddrinfo(host, None)}
    except socket.gaierror as e:
        raise UrlProibida(f"não resolve: {host}") from e
    for ip in ips:
        a = ipaddress.ip_address(ip)
        if a.is_private or a.is_loopback or a.is_link_local or a.is_reserved or a.is_multicast:
            raise UrlProibida(f"endereço interno: {host}")
    return url


class Navegador:
    """Abre o Chromium só quando precisa e fecha no fim de cada uso (memória da VPS é curta)."""

    async def _com_pagina(self, fn, largura: int = 1280, altura: int = 900):
        from playwright.async_api import async_playwright
        async with async_playwright() as pw:
            nav = await pw.chromium.launch(args=["--no-sandbox", "--disable-dev-shm-usage"])
            try:
                ctx = await nav.new_context(viewport={"width": largura, "height": altura}, locale="pt-BR",
                                            user_agent="Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36")
                pagina = await ctx.new_page()
                return await fn(pagina)
            finally:
                await nav.close()

    async def ler(self, url: str) -> str:
        conferir_url(url)

        permitidos: dict[str, bool] = {}

        async def _filtrar(rota):
            # Toda requisição da página (redirecionamento, script, imagem) passa pelo mesmo filtro da URL inicial.
            host = urlparse(rota.request.url).hostname or ""
            if host not in permitidos:
                try:
                    conferir_url(rota.request.url)
                    permitidos[host] = True
                except UrlProibida:
                    permitidos[host] = False
            await (rota.continue_() if permitidos[host] else rota.abort())

        async def _ler(p):
            await p.route("**/*", _filtrar)
            await p.goto(url, wait_until="domcontentloaded", timeout=45_000)
            await asyncio.sleep(2)
            titulo = await p.title()
            texto = await p.evaluate("() => document.body ? document.body.innerText : ''")
            return f"# {titulo}\n{url}\n\n{texto}"[:LIMITE_TEXTO]

        return await self._com_pagina(_ler)

    async def foto_html(self, html: str, largura: int = 480, altura_max: int = 3600) -> bytes:
        """Foto da prévia (HTML local, sem rede). Corta na altura máxima: o resto está no link do admin."""
        async def _foto(p):
            await p.route("**/*", lambda rota: rota.abort() if not rota.request.url.startswith("data:") and rota.request.url != "about:blank" else rota.continue_())
            await p.set_content(html, wait_until="load")
            altura = min(await p.evaluate("() => document.documentElement.scrollHeight"), altura_max)
            return await p.screenshot(clip={"x": 0, "y": 0, "width": largura, "height": altura}, type="png")

        return await self._com_pagina(_foto, largura=largura, altura=900)
