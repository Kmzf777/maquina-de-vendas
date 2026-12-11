"""Registro de agentes da central: busca por botão e por ferramenta, e validação do contrato."""
import pytest

from app.central import registro
from app.central.registro import Agente, Ferramenta


async def _ok(redis, **_): return "ok"
async def _botao(redis, **_): return "Confirma?", [("x:sim:1", "Sim")]
async def _nada(redis): return []


def agente(id_="x", ferramentas=None):
    return Agente(id=id_, nome=id_.title(), emoji="🧪", prefixo_botao=f"{id_}:", descricao="teste",
                  ferramentas=ferramentas if ferramentas is not None else [Ferramenta(f"{id_}_status", "status", "consulta", executar=_ok)],
                  esperando=_nada, fila=f"{id_}:eventos", evento_do_botao=lambda p: {"tipo": "botao", "id": p})


def test_por_botao_acha_pelo_prefixo():
    lista = [agente("blog"), agente("repost")]
    assert registro.por_botao("repost:sim:1", lista).id == "repost"
    assert registro.por_botao("outra:coisa", lista) is None
    assert registro.por_botao(None, lista) is None


def test_ferramenta_acha_o_agente_dono():
    a = agente("blog")
    dono, f = registro.ferramenta("blog_status", [a])
    assert dono is a and f.nome == "blog_status"
    assert registro.ferramenta("nao_existe", [a]) is None


def test_validar_recusa_nome_repetido_e_contrato_errado():
    with pytest.raises(ValueError, match="mesmo nome"):
        registro.validar([agente("a", [Ferramenta("dup", "d", "consulta", executar=_ok)]),
                          agente("b", [Ferramenta("dup", "d", "consulta", executar=_ok)])])
    with pytest.raises(ValueError, match="botao"):
        registro.validar([agente("a", [Ferramenta("a_pub", "d", "sem_volta", executar=_ok)])])
    with pytest.raises(ValueError, match="tipo"):
        registro.validar([agente("a", [Ferramenta("a_x", "d", "talvez", executar=_ok)])])
    registro.validar([agente("a", [Ferramenta("a_pub", "d", "sem_volta", botao=_botao)])])


def test_rotulo():
    assert agente("blog").rotulo == "🧪 Blog"


def test_agentes_so_os_ativos(monkeypatch):
    ligado, desligado = agente("a"), agente("b")
    desligado.ativo = lambda: False
    monkeypatch.setattr(registro, "_carregar", lambda: [ligado, desligado])
    assert registro.agentes() == [ligado]
