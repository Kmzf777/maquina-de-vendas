"""Agente de feed: o que chega do estúdio (PC) vira post esperando prévia."""
from datetime import datetime, timezone

import pytest

from app.feed.recebimento import ErroRecebimento, receber_post
from app.feed.repo import RepoMemoria
from app.feed.tipos import Trabalho

AGORA = datetime(2026, 12, 15, 15, 0, tzinfo=timezone.utc)
META = {"id": "endereco-a1", "titulo": "Este café tem endereço", "tipo": "origem", "linha": "consumo",
        "legenda": "Vira o pacote.", "laudo": {"reprovadas": [], "verificar": 0}}
ARQS = {"prancha.png": b"PRANCHA", "01.png": b"UM", "02.png": b"DOIS"}


async def test_post_novo_entra_como_recebido_com_os_arquivos_guardados():
    repo = RepoMemoria()
    p = await receber_post(repo, META, ARQS, AGORA)
    assert (p.estado, p.versao) == ("recebido", 1)
    assert p.laminas == ["endereco-a1/v1/01.png", "endereco-a1/v1/02.png"]
    assert p.capa == "endereco-a1/v1/01.png" and p.prancha == "endereco-a1/v1/prancha.png"
    assert await repo.baixar(p.prancha) == b"PRANCHA"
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
    (META, {"01.png": b"UM"}, "prancha"),
    (META, {"prancha.png": b"P"}, "lâmina"),
    (META, {"prancha.png": b"P", **{f"{i:02d}.png": b"x" for i in range(1, 12)}}, "10"),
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
