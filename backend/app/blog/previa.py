"""O HTML da prévia que o Chromium fotografa para o WhatsApp (largura de celular, sem rede)."""
from __future__ import annotations

import html as _html
import re

from app.blog.tipos import Rascunho

_CSS = """
body{margin:0;font-family:Georgia,serif;color:#2b2118;background:#fbf7f0}
main{padding:24px 22px 40px;max-width:436px}
.tag{font:600 12px system-ui,sans-serif;letter-spacing:.08em;text-transform:uppercase;color:#8a5a2b}
h1{font-size:26px;line-height:1.2;margin:8px 0 6px}
.autor{font:13px system-ui,sans-serif;color:#6b5d50;margin-bottom:18px}
h2{font-size:20px;margin:26px 0 8px}h3{font-size:17px;margin:18px 0 6px}
p,li{font-size:16px;line-height:1.55}
.em-resumo{background:#efe4d2;border-left:4px solid #8a5a2b;padding:10px 14px;border-radius:6px}
table{border-collapse:collapse;width:100%;font:14px system-ui,sans-serif}td,th{border:1px solid #d8c9b2;padding:6px}
a{color:#8a5a2b}
.verificar{background:#ffe28a;font-weight:700}
"""


def html_previa(r: Rascunho, corpo: str, autor: str, pilar: str | None) -> str:
    # [VERIFICAR] aparece amarelo na foto, para o Rafael achar de olho.
    marcado = re.sub(r"\[\s*verificar\b[^\]]*\]", lambda m: f'<span class="verificar">{m.group(0)}</span>', corpo, flags=re.I)
    return (f"<!doctype html><html lang='pt-BR'><head><meta charset='utf-8'><style>{_CSS}</style></head><body><main>"
            f"<div class='tag'>{_html.escape(pilar or 'guia')}</div><h1>{_html.escape(r.titulo)}</h1>"
            f"<div class='autor'>Por {_html.escape(autor)} · Café Canastra</div>{marcado}</main></body></html>")
