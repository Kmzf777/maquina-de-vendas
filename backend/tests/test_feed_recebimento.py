"""Agente de feed: o que chega do estúdio (PC) vira post esperando prévia."""
from datetime import datetime, timezone

import pytest

from app.feed.recebimento import ErroRecebimento, receber_post
from app.feed.repo import RepoMemoria
from app.feed.tipos import Trabalho

AGORA = datetime(2026, 12, 15, 15, 0, tzinfo=timezone.utc)
META = {"id": "endereco-a1", "titulo": "Este café tem endereço", "tipo": "origem", "linha": "consumo",
        "legenda": "Vira o pacote.", "laudo": {"reprovadas": [], "verificar": 0}}
ARQS = {"prancha.png": b"PRANCHA", "01.png": b"UM", "02.png": b"DOIS", "01.jpg": b"UM-J", "02.jpg": b"DOIS-J"}


async def test_post_novo_entra_como_recebido_com_os_arquivos_guardados():
    repo = RepoMemoria()
    p = await receber_post(repo, META, ARQS, AGORA)
    assert (p.estado, p.versao) == ("recebido", 1)
    assert p.laminas == ["endereco-a1/v1/01.png", "endereco-a1/v1/02.png"]
    assert p.capa == "endereco-a1/v1/01.png" and p.prancha == "endereco-a1/v1/prancha.png"
    assert p.laminas_jpg == ["endereco-a1/v1/01.jpg", "endereco-a1/v1/02.jpg"]
    assert await repo.baixar(p.prancha) == b"PRANCHA"
    assert await repo.baixar(p.laminas_jpg[1]) == b"DOIS-J"
    assert [x.id for x in await repo.posts()] == ["endereco-a1"]


async def test_reenvio_de_post_em_revisao_vira_versao_nova_e_fecha_o_ajuste_pendente():
    repo = RepoMemoria()
    await receber_post(repo, META, ARQS, AGORA)
    await repo.gravar_trabalho(Trabalho(id="t1", post="endereco-a1", tipo="ajuste", texto="número menor", criado_em=AGORA.isoformat()))
    p = await receber_post(repo, META, {**ARQS, "02.png": b"DOIS-B"}, AGORA)
    assert (p.estado, p.versao) == ("recebido", 2)
    assert await repo.baixar("endereco-a1/v2/02.png") == b"DOIS-B"
    assert [t.estado for t in await repo.trabalhos()] == ["feito"]


@pytest.mark.parametrize("meta,arqs,trecho", [
    ({**META, "titulo": ""}, ARQS, "titulo"),
    (META, {"01.png": b"UM", "01.jpg": b"J"}, "prancha"),
    (META, {"prancha.png": b"P"}, "lâmina"),
    (META, {"prancha.png": b"P", **{f"{i:02d}.{e}": b"x" for i in range(1, 12) for e in ("png", "jpg")}}, "10"),
    (META, {"prancha.png": b"P", "01.png": b"UM", "02.png": b"DOIS", "01.jpg": b"J"}, "02.jpg"),
    ({**META, "trabalho": "nao-existe"}, ARQS, "trabalho"),
    ({**META, "id": "tem espaço"}, ARQS, "id"),
])
async def test_recusa_o_que_veio_incompleto(meta, arqs, trecho):
    with pytest.raises(ErroRecebimento) as e:
        await receber_post(RepoMemoria(), meta, arqs, AGORA)
    assert trecho in str(e.value)


async def test_post_ja_aprovado_ou_descartado_nao_aceita_reenvio():
    repo = RepoMemoria()
    p = await receber_post(repo, META, ARQS, AGORA)
    p.estado = "descartado"
    await repo.gravar_post(p)
    with pytest.raises(ErroRecebimento):
        await receber_post(repo, META, ARQS, AGORA)


async def test_versao_nova_fecha_tambem_o_ajuste_em_andamento_e_nao_mexe_no_de_outro_post():
    repo = RepoMemoria()
    await receber_post(repo, META, ARQS, AGORA)
    await repo.gravar_trabalho(Trabalho(id="t1", post="endereco-a1", tipo="ajuste", texto="a", estado="em_andamento", criado_em=AGORA.isoformat()))
    await repo.gravar_trabalho(Trabalho(id="t2", post="outro", tipo="ajuste", texto="b", criado_em=AGORA.isoformat()))
    await repo.gravar_trabalho(Trabalho(id="t3", post=None, tipo="criar", texto="c", criado_em=AGORA.isoformat()))
    await receber_post(repo, META, ARQS, AGORA)
    assert {t.id: t.estado for t in await repo.trabalhos()} == {"t1": "feito", "t2": "pendente", "t3": "pendente"}


async def test_meta_trabalho_fecha_o_pedido_de_post_novo_que_este_post_atende():
    repo = RepoMemoria()
    await repo.gravar_trabalho(Trabalho(id="c1", post=None, tipo="criar", texto="faz um post sobre a florada", estado="em_andamento",
                                        criado_em=AGORA.isoformat()))
    await receber_post(repo, {**META, "trabalho": "c1"}, ARQS, AGORA)
    t = (await repo.trabalhos())[0]
    assert (t.estado, t.feito_em) == ("feito", AGORA.isoformat())


async def test_recusa_de_envio_nao_guarda_arquivo_nenhum():
    repo = RepoMemoria()
    with pytest.raises(ErroRecebimento):
        await receber_post(repo, META, {"prancha.png": b"P", "01.png": b"UM"}, AGORA)
    assert repo.arquivos == {} and await repo.posts() == []


async def test_post_publicando_ou_publicado_nao_aceita_versao_nova():
    for estado in ("publicando", "publicado"):
        repo = RepoMemoria()
        p = await receber_post(repo, META, ARQS, AGORA)
        p.estado = estado
        await repo.gravar_post(p)
        with pytest.raises(ErroRecebimento):
            await receber_post(repo, META, ARQS, AGORA)


async def test_o_bucket_recebe_o_tipo_certo_de_cada_arquivo():
    from app.feed.repo import RepoSupabase

    class Balde:
        def __init__(self): self.subidos = []
        def upload(self, caminho, dados, opcoes): self.subidos.append((caminho, opcoes["content-type"]))

    class Sb:
        def __init__(self): self.balde = Balde(); self.storage = self
        def from_(self, nome): return self.balde

    sb = Sb()
    r = RepoSupabase(sb)
    await r.guardar_arquivo("x/v1/01.png", b"a")
    await r.guardar_arquivo("x/v1/01.jpg", b"b")
    assert sb.balde.subidos == [("x/v1/01.png", "image/png"), ("x/v1/01.jpg", "image/jpeg")]


def test_trabalho_antigo_sem_os_campos_novos_ainda_carrega_e_post_pode_ser_nulo():
    t = Trabalho.de_dict({"id": "t1", "post": "x", "tipo": "ajuste", "texto": "y", "estado": "pendente", "criado_em": "", "feito_em": None})
    assert t.erro is None
    novo = Trabalho(id="c1", post=None, tipo="criar", texto="pedido")
    assert novo.para_dict()["post"] is None and novo.para_dict()["erro"] is None


async def test_o_pedido_de_post_novo_atendido_passa_a_apontar_para_o_post_que_nasceu_dele():
    """É por aí que o custo do estúdio (gravado no trabalho) se soma por post."""
    repo = RepoMemoria()
    await repo.gravar_trabalho(Trabalho(id="c9", post=None, tipo="criar", texto="post sobre a florada", criado_em=AGORA.isoformat()))
    await receber_post(repo, {**META, "trabalho": "c9"}, ARQS, AGORA)
    t = (await repo.trabalhos())[0]
    assert (t.estado, t.post) == ("feito", "endereco-a1")
