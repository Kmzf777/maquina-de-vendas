"""Agente de feed: a rota que o estúdio (PC) chama, de ponta a ponta com o formato multipart que ele envia."""
import asyncio
import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.config import settings
from app.feed import router as rota
from app.feed.repo import RepoMemoria
from app.feed.tipos import Trabalho
from tests.central_fakes import Redis

META = {"id": "endereco-a1", "titulo": "Este café tem endereço", "tipo": "origem", "linha": "consumo", "legenda": "x", "laudo": {}}


@pytest.fixture
def cliente(monkeypatch):
    repo = RepoMemoria()
    monkeypatch.setattr(rota, "_repo", lambda: repo)
    monkeypatch.setattr(settings, "agente_feed_token", "segredo-de-teste", raising=False)
    app = FastAPI()
    app.state.redis = Redis()
    app.include_router(rota.router)
    return TestClient(app), repo


H = {"X-Agente-Token": "segredo-de-teste"}
COMPLETO = ("prancha.png", "01.png", "01.jpg")


def _eventos(c):
    return [json.loads(x) for x in dict.get(c.app.state.redis, "feed:eventos", [])]


def _enviar(c, meta=META, nomes=COMPLETO):
    return c.post("/api/agente-feed/posts", data={"meta": json.dumps(meta)}, files=_arquivos(*nomes), headers=H)


def _arquivos(*nomes):
    return [(n, (n, b"PNG-" + n.encode(), "image/jpeg" if n.endswith(".jpg") else "image/png")) for n in nomes]


def test_envio_completo_grava_o_post_e_as_imagens(cliente):
    c, repo = cliente
    r = c.post("/api/agente-feed/posts", data={"meta": json.dumps(META)}, files=_arquivos("prancha.png", "01.png", "02.png", "01.jpg", "02.jpg"),
               headers={"X-Agente-Token": "segredo-de-teste"})
    assert r.status_code == 200, r.text
    assert r.json() == {"id": "endereco-a1", "versao": 1, "estado": "recebido", "laminas": 2}
    assert repo.arquivos["endereco-a1/v1/02.png"] == b"PNG-02.png"
    assert repo.arquivos["endereco-a1/v1/02.jpg"] == b"PNG-02.jpg"
    lista = c.get("/api/agente-feed/posts", headers={"X-Agente-Token": "segredo-de-teste"}).json()
    assert [(p["id"], p["estado"]) for p in lista] == [("endereco-a1", "recebido")]
    assert set(lista[0]) == {"id", "titulo", "estado", "versao", "agendado_para", "permalink"}


def test_envio_sem_o_jpeg_de_uma_lamina_volta_422_e_nao_grava_nada(cliente):
    c, repo = cliente
    r = _enviar(c, nomes=("prancha.png", "01.png", "02.png", "01.jpg"))
    assert r.status_code == 422 and "02.jpg" in r.json()["detail"]["mensagem"]
    assert repo.arquivos == {}


def test_sem_token_nao_entra_e_envio_incompleto_volta_422(cliente):
    c, repo = cliente
    assert c.post("/api/agente-feed/posts", data={"meta": json.dumps(META)}, files=_arquivos(*COMPLETO)).status_code == 401
    r = c.post("/api/agente-feed/posts", data={"meta": json.dumps(META)}, files=_arquivos("01.png", "01.jpg"), headers={"X-Agente-Token": "segredo-de-teste"})
    assert r.status_code == 422 and "prancha" in r.text
    assert repo.arquivos == {}


def test_trabalhos_pendentes_aparecem_para_o_estudio(cliente):
    c, repo = cliente
    h = {"X-Agente-Token": "segredo-de-teste"}
    assert _enviar(c).status_code == 200
    asyncio.run(repo.gravar_trabalho(Trabalho(id="t1", post="endereco-a1", tipo="ajuste", texto="número menor")))
    assert [t["texto"] for t in c.get("/api/agente-feed/trabalhos", headers=h).json()] == ["número menor"]


def test_trabalhos_saem_do_mais_antigo_ao_mais_novo_no_formato_do_contrato(cliente):
    c, repo = cliente
    asyncio.run(repo.gravar_trabalho(Trabalho(id="novo", post=None, tipo="criar", texto="b", criado_em="2026-12-15T14:00:00+00:00")))
    asyncio.run(repo.gravar_trabalho(Trabalho(id="velho", post="endereco-a1", tipo="ajuste", texto="a", criado_em="2026-12-15T13:00:00+00:00")))
    asyncio.run(repo.gravar_trabalho(Trabalho(id="andando", post=None, tipo="criar", texto="c", estado="em_andamento", criado_em="2026-12-15T12:00:00+00:00")))
    lista = c.get("/api/agente-feed/trabalhos", headers=H).json()
    assert [t["id"] for t in lista] == ["velho", "novo"]
    assert lista[1] == {"id": "novo", "post": None, "tipo": "criar", "texto": "b", "estado": "pendente",
                        "criado_em": "2026-12-15T14:00:00+00:00", "feito_em": None, "erro": None, "custo": None, "referencia": None}
    assert [t["id"] for t in c.get("/api/agente-feed/trabalhos?estado=em_andamento", headers=H).json()] == ["andando"]


def test_estudio_avisa_que_comecou_o_ajuste_e_o_aviso_vai_para_a_fila_do_robo(cliente):
    c, repo = cliente
    _enviar(c)
    asyncio.run(repo.gravar_trabalho(Trabalho(id="t1", post="endereco-a1", tipo="ajuste", texto="número menor", criado_em="2026-12-15T13:00:00+00:00")))
    r = c.post("/api/agente-feed/trabalhos/t1/estado", json={"estado": "em_andamento"}, headers=H)
    assert r.status_code == 200 and r.json()["estado"] == "em_andamento" and r.json()["id"] == "t1"
    assert asyncio.run(repo.trabalhos())[0].estado == "em_andamento"
    ev = _eventos(c)
    assert len(ev) == 1 and ev[0]["tipo"] == "aviso"
    assert "começou" in ev[0]["texto"] and "Este café tem endereço" in ev[0]["texto"]
    # repetir a chamada (o estúdio tentou de novo) não manda segundo aviso
    assert c.post("/api/agente-feed/trabalhos/t1/estado", json={"estado": "em_andamento"}, headers=H).status_code == 200
    assert len(_eventos(c)) == 1


def test_estudio_avisa_que_comecou_um_post_novo_citando_o_pedido(cliente):
    c, repo = cliente
    asyncio.run(repo.gravar_trabalho(Trabalho(id="c1", post=None, tipo="criar", texto="post sobre a florada", criado_em="2026-12-15T13:00:00+00:00")))
    assert c.post("/api/agente-feed/trabalhos/c1/estado", json={"estado": "em_andamento"}, headers=H).status_code == 200
    texto = _eventos(c)[0]["texto"]
    assert "começou" in texto and "post sobre a florada" in texto and "—" not in texto


def test_erro_do_estudio_guarda_o_motivo_avisa_e_devolve_o_post_para_revisao(cliente):
    c, repo = cliente
    _enviar(c)
    p = asyncio.run(repo.posts())[0]
    p.estado = "ajuste"
    asyncio.run(repo.gravar_post(p))
    asyncio.run(repo.gravar_trabalho(Trabalho(id="t1", post="endereco-a1", tipo="ajuste", texto="número menor", estado="em_andamento")))
    r = c.post("/api/agente-feed/trabalhos/t1/estado", json={"estado": "erro", "mensagem": "o Chrome do estúdio está desconectado"}, headers=H)
    assert r.status_code == 200 and r.json()["estado"] == "erro" and r.json()["erro"] == "o Chrome do estúdio está desconectado"
    assert asyncio.run(repo.posts())[0].estado == "revisao"
    texto = _eventos(c)[0]["texto"]
    assert "o Chrome do estúdio está desconectado" in texto and "Este café tem endereço" in texto


def test_erro_do_estudio_nao_mexe_em_post_que_nao_esta_em_ajuste(cliente):
    c, repo = cliente
    _enviar(c)
    p = asyncio.run(repo.posts())[0]
    p.estado = "publicado"
    asyncio.run(repo.gravar_post(p))
    asyncio.run(repo.gravar_trabalho(Trabalho(id="t1", post="endereco-a1", tipo="ajuste", texto="x")))
    assert c.post("/api/agente-feed/trabalhos/t1/estado", json={"estado": "erro", "mensagem": "falhou"}, headers=H).status_code == 200
    assert asyncio.run(repo.posts())[0].estado == "publicado"


def test_mudanca_de_estado_invalida_e_recusada_no_formato_de_erro_do_contrato(cliente):
    c, repo = cliente
    asyncio.run(repo.gravar_trabalho(Trabalho(id="t1", post=None, tipo="criar", texto="x")))
    asyncio.run(repo.gravar_trabalho(Trabalho(id="t2", post=None, tipo="criar", texto="y", estado="feito")))
    casos = [("nao-existe", {"estado": "em_andamento"}, 404), ("t1", {"estado": "feito"}, 422), ("t1", {"estado": "erro"}, 422),
             ("t1", {"estado": "erro", "mensagem": "  "}, 422), ("t1", {}, 422), ("t2", {"estado": "em_andamento"}, 409)]
    for tid, corpo, status in casos:
        r = c.post(f"/api/agente-feed/trabalhos/{tid}/estado", json=corpo, headers=H)
        assert r.status_code == status, (tid, corpo, r.text)
        assert set(r.json()["detail"]) == {"erro", "mensagem"}
    assert _eventos(c) == []
    assert c.post("/api/agente-feed/trabalhos/t1/estado", json={"estado": "em_andamento"}).status_code == 401


def test_envio_com_meta_trabalho_fecha_o_pedido_de_post_novo(cliente):
    c, repo = cliente
    asyncio.run(repo.gravar_trabalho(Trabalho(id="c1", post=None, tipo="criar", texto="post sobre a florada", estado="em_andamento")))
    assert _enviar(c, meta={**META, "trabalho": "c1"}).status_code == 200
    assert asyncio.run(repo.trabalhos())[0].estado == "feito"
