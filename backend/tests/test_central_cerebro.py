"""O cérebro: escolhe a ferramenta, responde com o texto dela, botão para o sem volta, perguntas e falhas."""
from app.central import cerebro
from app.central.registro import Agente, Ferramenta
from tests.central_fakes import Gemini, Redis, chamada, texto

EXECUTADAS = []


async def _status(redis, **_): return "2 posts andando"
async def _pausar(redis, **_): EXECUTADAS.append("pausar"); return "Pausei."
async def _publicar(redis, guia): return f"Confirma publicar {guia}?", [(f"x:publicar:{guia}", "Publicar agora")]
async def _quebra(redis, **_): raise RuntimeError("banco fora")
async def _esperando(redis): return ["ajuste do guia g1"]


A = Agente(id="x", nome="Blog", emoji="📝", prefixo_botao="x:", descricao="escreve posts", esperando=_esperando,
           fila="x:eventos", evento_do_botao=lambda p: None, ferramentas=[
               Ferramenta("x_status", "status", "consulta", executar=_status),
               Ferramenta("x_pausar", "pausa", "reversivel", executar=_pausar),
               Ferramenta("x_publicar", "publica", "sem_volta", botao=_publicar,
                          parametros={"type": "object", "properties": {"guia": {"type": "string"}}, "required": ["guia"]}),
               Ferramenta("x_quebra", "quebra", "consulta", executar=_quebra),
           ])


async def responder(*respostas, texto_="como está o blog?"):
    g = Gemini(*respostas)
    r = await cerebro.responder(Redis(), texto_, lista=[A], historico=[], gerar=g, tentativas=3)
    return r, g


async def test_consulta_responde_com_o_texto_da_ferramenta():
    r, g = await responder(chamada("x_status"))
    assert (r.rotulo, r.texto, r.botoes) == ("📝 Blog", "2 posts andando", [])
    assert "ajuste do guia g1" in g.chamadas[0]["system_instruction"]  # o contexto leva o que o agente espera
    nomes = [d.name for d in g.chamadas[0]["tools"][0].function_declarations]
    assert "x_status" in nomes and "central_perguntar" in nomes


async def test_reversivel_executa():
    EXECUTADAS.clear()
    r, _ = await responder(chamada("x_pausar"))
    assert r.texto == "Pausei." and EXECUTADAS == ["pausar"]


async def test_sem_volta_so_manda_botao():
    r, _ = await responder(chamada("x_publicar", guia="g1"))
    assert r.botoes == [("x:publicar:g1", "Publicar agora")] and "Confirma" in r.texto


async def test_pergunta_vira_botoes_da_central():
    r, _ = await responder(chamada("central_perguntar", pergunta="Pausar qual?", opcoes=["Pausar o blog", "Pausar o repost de stories"]))
    assert r.rotulo == "🤖 Central" and r.texto == "Pausar qual?"
    assert r.botoes == [("central:Pausar o blog", "Pausar o blog"), ("central:Pausar o repost de stories", "Pausar o repost de s")]


async def test_sem_ferramenta_responde_o_texto_do_modelo():
    r, _ = await responder(texto("Ainda não tenho um agente para isso."))
    assert (r.rotulo, r.texto) == ("🤖 Central", "Ainda não tenho um agente para isso.")


async def test_gemini_fora_tenta_tres_vezes_e_avisa():
    r, g = await responder(RuntimeError("503"), RuntimeError("503"), RuntimeError("503"))
    assert len(g.chamadas) == 3 and r.texto == cerebro.TEXTO_FORA


async def test_gemini_volta_na_segunda_tentativa():
    r, g = await responder(RuntimeError("503"), chamada("x_status"))
    assert len(g.chamadas) == 2 and r.texto == "2 posts andando"


async def test_ferramenta_com_erro_diz_qual_agente():
    r, _ = await responder(chamada("x_quebra"))
    assert r.texto == "o Blog não respondeu agora." and r.rotulo == "🤖 Central"


async def test_ferramenta_inventada():
    r, _ = await responder(chamada("nao_existe"))
    assert r.texto == cerebro.TEXTO_NAO_ENTENDI


async def test_mede_o_custo():
    class M:
        def __init__(self): self.chamadas = []
        async def tokens(self, *a, **k): self.chamadas.append((a, k))
    m = M()
    await cerebro.responder(Redis(), "oi", lista=[A], historico=[], gerar=Gemini(texto("oi")), medidor=m)
    assert m.chamadas and m.chamadas[0][1]["item"] == "central_gemini"
