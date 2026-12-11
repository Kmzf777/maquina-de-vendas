"""O serviço da central: consome a fila, transcreve áudio, guarda o histórico, manda a resposta, pulso e pendentes."""
import json
from datetime import datetime, timedelta, timezone

from app.central import janela
from app.central.agente import FILA
from app.central.registro import Agente, Ferramenta
from app.central.worker import Central, TEXTO_AUDIO, TEXTO_SO_TEXTO
from tests.central_fakes import ADMIN, Gemini, Provider, Redis, chamada, texto

AGORA = datetime(2026, 12, 11, 15, 0, tzinfo=timezone.utc)


async def _status(redis, **_): return "2 posts andando"
async def _nada(redis): return []

A = Agente(id="x", nome="Blog", emoji="📝", prefixo_botao="x:", descricao="posts", esperando=_nada, fila="x:eventos",
           evento_do_botao=lambda p: None, ferramentas=[Ferramenta("x_status", "status", "consulta", executar=_status)])


def montar(*respostas, transcrever=None):
    redis, p = Redis(), Provider()
    m = janela.Mensageiro(redis, p, ADMIN, "modelo_util", agora=lambda: AGORA)
    async def transcreve(dados, tipo): return "como está o blog?"
    c = Central(redis=redis, mensageiro=m, provider=p, gerar=Gemini(*respostas), transcrever=transcrever or transcreve, lista=lambda: [A])
    return c, redis, p


async def evento(redis, ev):
    await redis.rpush(FILA, json.dumps(ev))


async def test_texto_vira_resposta_com_rotulo_e_historico():
    c, redis, p = montar(chamada("x_status"))
    await janela.registrar_entrada(redis, AGORA)
    await evento(redis, {"tipo": "texto", "texto": "como está o blog?"})
    assert await c.volta() == 1
    assert p.enviados[-1][2] == "📝 Blog: 2 posts andando"
    assert await c.historico() == [{"role": "user", "content": "como está o blog?"}, {"role": "assistant", "content": "📝 Blog: 2 posts andando"}]


async def test_audio_e_transcrito_antes():
    vistos = []
    async def transcreve(dados, tipo): vistos.append((dados, tipo)); return "como está o blog?"
    c, redis, p = montar(chamada("x_status"), transcrever=transcreve)
    await janela.registrar_entrada(redis, AGORA)
    await evento(redis, {"tipo": "audio", "media": "M1", "mime": "audio/ogg; codecs=opus"})
    await c.volta()
    assert vistos == [(b"OGG", "audio/ogg; codecs=opus")] and p.enviados[-1][2] == "📝 Blog: 2 posts andando"


async def test_audio_que_falha_pede_texto():
    async def quebra(dados, tipo): raise RuntimeError("vazio")
    c, redis, p = montar(transcrever=quebra)
    await janela.registrar_entrada(redis, AGORA)
    await evento(redis, {"tipo": "audio", "media": "M1", "mime": None})
    await c.volta()
    assert p.enviados[-1][2] == TEXTO_AUDIO


async def test_imagem_e_outros_tipos():
    c, redis, p = montar()
    await janela.registrar_entrada(redis, AGORA)
    await evento(redis, {"tipo": "outro", "msg_tipo": "image"})
    await c.volta()
    assert p.enviados[-1][2] == TEXTO_SO_TEXTO


async def test_botoes_da_resposta():
    c, redis, p = montar(chamada("central_perguntar", pergunta="Qual?", opcoes=["Pausar o blog"]))
    await janela.registrar_entrada(redis, AGORA)
    await evento(redis, {"tipo": "texto", "texto": "pausa"})
    await c.volta()
    assert p.enviados[-1][0] == "botoes" and p.enviados[-1][3] == [("central:Pausar o blog", "Pausar o blog")]


async def test_historico_guarda_so_as_ultimas_40():
    c, redis, _ = montar()
    for i in range(45):
        await c.guardar("user", str(i))
    h = await c.historico()
    assert len(h) == 40 and h[0]["content"] == "5"


async def test_volta_manda_pulso_e_despeja_pendentes():
    c, redis, p = montar()
    await redis.rpush(janela.CHAVE_PENDENTES, json.dumps({"k": "texto", "corpo": "📝 Blog: guardada"}))
    await janela.registrar_entrada(redis, AGORA - timedelta(hours=21))
    await c.volta()
    assert [e[2] for e in p.enviados] == ["📝 Blog: guardada", janela.TEXTO_PULSO]
