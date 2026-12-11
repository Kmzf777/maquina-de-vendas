"""Quem é o dono e se a central está ligada. CENTRAL_* com BLOG_* como valor padrão na transição."""
from __future__ import annotations

import os


def admin() -> str | None:
    bruto = os.environ.get("CENTRAL_ADMIN_PHONE") or os.environ.get("BLOG_ADMIN_PHONE") or ""
    return "".join(c for c in bruto if c.isdigit()) or None


def ligada() -> bool:
    return (os.environ.get("CENTRAL_ATIVO") or "").strip().lower() == "true"


def so_digitos(x: str | None) -> str:
    return "".join(c for c in (x or "") if c.isdigit())
