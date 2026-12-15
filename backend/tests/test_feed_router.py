"""Agente de feed: a rota que o estúdio (PC) chama, de ponta a ponta com o formato multipart que ele envia."""
import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.config import settings
from app.feed import router as rota
from app.feed.repo import RepoMemoria

META = {"id": "endereco-a1", "titulo": "Este café tem endereço", "tipo": "origem", "linha": "consumo", "legenda": "x", "laudo": {}}


@pytest.fixture
def cliente(monkeypatch):
    repo = RepoMemoria()
    monkeypatch.setattr(rota, "_repo", lambda: repo)
    monkeypatch.setattr(settings, "agente_feed_token", "segredo-de-teste", raising=False)
    app = FastAPI()
    app.include_router(rota.router)
    return TestClient(app), repo


def _arquivos(*nomes):
    return [(n, (n, b"PNG-" + n.encode(), "image/png")) for n in nomes]


def test_envio_completo_grava_o_post_e_as_imagens(cliente):
    c, repo = cliente
    r = c.post("/api/agente-feed/posts", data={"meta": json.dumps(META)}, files=_arquivos("prancha.png", "01.png", "02.png"),
               headers={"X-Agente-Token": "segredo-de-teste"})
    assert r.status_code == 200, r.text
    assert r.json() == {"id": "endereco-a1", "versao": 1, "estado": "recebido", "laminas": 2}
    assert repo.arquivos["endereco-a1/v1/02.png"] == b"PNG-02.png"
    lista = c.get("/api/agente-feed/posts", headers={"X-Agente-Token": "segredo-de-teste"}).json()
    assert [(p["id"], p["estado"]) for p in lista] == [("endereco-a1", "recebido")]


def test_sem_token_nao_entra_e_envio_incompleto_volta_422(cliente):
    c, repo = cliente
    assert c.post("/api/agente-feed/posts", data={"meta": json.dumps(META)}, files=_arquivos("prancha.png", "01.png")).status_code == 401
    r = c.post("/api/agente-feed/posts", data={"meta": json.dumps(META)}, files=_arquivos("01.png"), headers={"X-Agente-Token": "segredo-de-teste"})
    assert r.status_code == 422 and "prancha" in r.text
    assert repo.arquivos == {}


def test_trabalhos_pendentes_aparecem_para_o_estudio(cliente):
    c, repo = cliente
    h = {"X-Agente-Token": "segredo-de-teste"}
    c.post("/api/agente-feed/posts", data={"meta": json.dumps(META)}, files=_arquivos("prancha.png", "01.png"), headers=h)
    import asyncio
    from app.feed.tipos import Trabalho
    asyncio.run(repo.gravar_trabalho(Trabalho(id="t1", post="endereco-a1", tipo="ajuste", texto="número menor")))
    assert [t["texto"] for t in c.get("/api/agente-feed/trabalhos", headers=h).json()] == ["número menor"]
