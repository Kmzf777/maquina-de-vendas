"""Agente de feed: token do estúdio (PC). Sem token configurado, a rota fica fechada."""
import pytest
from fastapi import HTTPException

from app.config import settings
from app.feed.auth import exigir_token


def test_sem_token_configurado_responde_503(monkeypatch):
    monkeypatch.setattr(settings, "agente_feed_token", None, raising=False)
    with pytest.raises(HTTPException) as e:
        exigir_token("qualquer")
    assert e.value.status_code == 503


def test_token_errado_ou_ausente_responde_401_e_o_certo_passa(monkeypatch):
    monkeypatch.setattr(settings, "agente_feed_token", "segredo-de-teste", raising=False)
    for ruim in (None, "", "outro"):
        with pytest.raises(HTTPException) as e:
            exigir_token(ruim)
        assert e.value.status_code == 401
    assert exigir_token("segredo-de-teste") is None
