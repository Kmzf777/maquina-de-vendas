"""Estúdio de feed na VPS: o laço (app/feed/estudio/servico.py) com repositório em memória, Redis falso, executor de
sessão falso e relógio falso. Sem rede e sem o `claude` de verdade.

Cobre: ordem da fila, um por vez, `em_andamento` antes da sessão, sucesso, falha, teto de tempo, teto de chamadas,
sessão que termina sem enviar, a linha `ERRO:`, órfão, token fora do log, desligamento e a pausa por login vencido."""
import asyncio
import json
import re
from datetime import datetime, timedelta, timezone

from app.feed.estudio.servico import CHAVE_PAUSA, Estudio, linha_de_erro, mensagem_de_erro
from app.feed.estudio.sessao import ResultadoSessao
from app.feed.repo import RepoMemoria
from app.feed.tipos import Post, Trabalho
from tests.central_fakes import Redis

TOKEN = "tok-SEGREDO-123"
FILA = "feed:eventos"


def trabalho(tid: str, **extra) -> Trabalho:
    base = dict(id=tid, post=None, tipo="criar", texto=f"pedido {tid}", estado="pendente", criado_em="2026-12-15T13:00:00+00:00")
    return Trabalho(**{**base, **extra})


class Repo(RepoMemoria):
    """Repositório em memória que registra as gravações e falha quando o teste manda."""

    def __init__(self):
        super().__init__()
        self.falhar: dict[str, object] = {}
        self.gravados: list[tuple[str, str]] = []

    def _talvez(self, nome: str) -> None:
        f = self.falhar.get(nome)
        erro = f() if f else None
        if erro:
            raise erro

    async def trabalhos(self):
        self._talvez("trabalhos")
        return await super().trabalhos()

    async def posts(self):
        self._talvez("posts")
        return await super().posts()

    async def gravar_trabalho(self, t):
        self._talvez("gravar_trabalho")
        self.gravados.append((t.id, t.estado))
        await super().gravar_trabalho(t)

    # atalhos do teste
    def estado(self, tid: str) -> str:
        return self._t[tid].estado

    def enviar(self, tid: str) -> None:
        """O que o `estudio.py enviar` faz no backend de verdade: fecha o trabalho como feito."""
        self._t[tid].estado = "feito"


class Relogio:
    def __init__(self):
        self.agora = datetime(2026, 12, 15, 14, 0, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        return self.agora

    def avancar(self, segundos: float) -> None:
        self.agora += timedelta(seconds=segundos)


def do_prompt(p) -> str:
    return re.search(r"--trabalho (\S+)", p.prompt).group(1)


async def montar(fila, executar, **extra):
    repo, redis, linhas, pedidos, relogio = Repo(), Redis(), [], [], Relogio()
    for t in fila:
        repo._t[t.id] = t

    async def exe(p):
        pedidos.append(p)
        return await executar(p, repo)

    opcoes = dict(repo=repo, redis=redis, executar=exe, log=lambda evento, **campos: linhas.append(f"{evento} {json.dumps(campos, ensure_ascii=False, default=str)}"),
                  workspace="/workspace", segredos=[TOKEN], intervalo_s=0.005, teto_s=1, teto_voltas=50,
                  pausa_conferencia_s=0.001, graca_s=0.01, intervalo_pausa_s=300, agora=relogio)
    estudio = Estudio(**{**opcoes, **extra})
    return estudio, repo, redis, linhas, pedidos, relogio


def avisos(redis) -> list[str]:
    return [json.loads(x)["texto"] for x in dict.get(redis, FILA, [])]


async def envia_e_acaba(p, repo) -> ResultadoSessao:
    repo.enviar(do_prompt(p))
    return ResultadoSessao(ok=True, ultimo_texto="enviado", voltas=7)


# ── fila ──

async def test_pega_o_mais_antigo_primeiro_mesmo_fora_de_ordem():
    estudio, _, _, _, pedidos, _ = await montar([
        trabalho("novo", criado_em="2026-12-15T15:00:00+00:00"),
        trabalho("velho", criado_em="2026-12-15T09:00:00+00:00"),
        trabalho("meio", criado_em="2026-12-15T12:00:00+00:00")], envia_e_acaba)
    while await estudio.ciclo():
        pass
    assert [do_prompt(p) for p in pedidos] == ["velho", "meio", "novo"]


async def test_um_ciclo_faz_um_trabalho_so_e_devolve_se_trabalhou():
    estudio, repo, _, _, pedidos, _ = await montar([trabalho("a"), trabalho("b", criado_em="2026-12-15T14:00:00+00:00")], envia_e_acaba)
    assert await estudio.ciclo() is True
    assert len(pedidos) == 1 and repo.estado("b") == "pendente"
    assert await estudio.ciclo() is True
    assert await estudio.ciclo() is False


async def test_nunca_roda_dois_ao_mesmo_tempo():
    soltar, ativos = asyncio.Event(), {"agora": 0, "pico": 0}

    async def lento(p, repo):
        ativos["agora"] += 1
        ativos["pico"] = max(ativos["pico"], ativos["agora"])
        await soltar.wait()
        ativos["agora"] -= 1
        return await envia_e_acaba(p, repo)

    estudio, _, _, _, pedidos, _ = await montar([trabalho("a"), trabalho("b", criado_em="2026-12-15T14:00:00+00:00")], lento)
    primeiro = asyncio.ensure_future(estudio.ciclo())
    await asyncio.sleep(0.02)
    assert await estudio.ciclo() is False
    assert len(pedidos) == 1
    soltar.set()
    assert await primeiro is True
    assert ativos["pico"] == 1


async def test_marca_em_andamento_e_avisa_o_rafael_antes_de_abrir_a_sessao():
    visto = {}

    async def confere(p, repo):
        visto["estado"] = repo.estado("a")
        visto["cwd"], visto["teto"] = p.cwd, p.teto_voltas
        return await envia_e_acaba(p, repo)

    estudio, repo, redis, linhas, _, _ = await montar([trabalho("a", texto="post sobre a florada")], confere)
    await estudio.ciclo()
    assert visto == {"estado": "em_andamento", "cwd": "/workspace", "teto": 50}
    assert len(avisos(redis)) == 1 and "começou a desenhar" in avisos(redis)[0] and "florada" in avisos(redis)[0]
    assert json.loads(dict.get(redis, FILA)[0]) == {"tipo": "aviso", "op": None, "post": None, "texto": avisos(redis)[0]}
    assert repo.estado("a") == "feito"
    assert "trabalho-feito" in "\n".join(linhas)


async def test_sem_conseguir_gravar_em_andamento_nao_abre_a_sessao():
    estudio, repo, redis, _, pedidos, _ = await montar([trabalho("a")], envia_e_acaba)
    repo.falhar["gravar_trabalho"] = lambda: ConnectionError("o banco está fora do ar")
    assert await estudio.ciclo() is False
    assert pedidos == [] and repo.estado("a") == "pendente" and avisos(redis) == []


async def test_banco_fora_do_ar_nao_derruba_o_ciclo():
    estudio, repo, _, linhas, _, _ = await montar([trabalho("a")], envia_e_acaba)
    repo.falhar["trabalhos"] = lambda: ConnectionError("o banco está fora do ar")
    assert await estudio.ciclo() is False
    assert "fora do ar" in "\n".join(linhas)


# ── desfechos ──

async def test_ajuste_conta_como_enviado_quando_o_post_ganhou_versao():
    async def sobe_versao(p, repo):
        repo._p["meu-post"].versao = 3
        return ResultadoSessao(ok=True)

    estudio, repo, redis, _, _, _ = await montar([trabalho("a", tipo="ajuste", post="meu-post")], sobe_versao)
    repo._p["meu-post"] = Post(id="meu-post", titulo="T", estado="ajuste", versao=2)
    await estudio.ciclo()
    assert repo.estado("a") == "em_andamento"       # quem fecha é o envio; o laço só não marca erro
    assert not any("não conseguiu" in a for a in avisos(redis))


async def test_falha_da_sessao_vira_erro_com_aviso_e_a_fila_segue():
    n = {"i": 0}

    async def falha_uma(p, repo):
        n["i"] += 1
        return ResultadoSessao(ok=False, erro="processo saiu com código 1", voltas=3) if n["i"] == 1 else await envia_e_acaba(p, repo)

    estudio, repo, redis, _, _, _ = await montar([trabalho("a"), trabalho("b", criado_em="2026-12-15T14:00:00+00:00")], falha_uma)
    assert await estudio.ciclo() is True
    assert repo.estado("a") == "erro"
    assert "não conseguiu terminar" in repo._t["a"].erro and len(repo._t["a"].erro) <= 400
    assert repo._t["a"].feito_em
    assert any("❌" in a and "não conseguiu terminar" in a for a in avisos(redis))
    assert await estudio.ciclo() is True
    assert repo.estado("b") == "feito"


async def test_erro_num_ajuste_devolve_o_post_para_a_revisao():
    async def falha(p, repo):
        return ResultadoSessao(ok=False, erro="quebrou", voltas=2)

    estudio, repo, redis, _, _, _ = await montar([trabalho("a", tipo="ajuste", post="meu-post")], falha)
    repo._p["meu-post"] = Post(id="meu-post", titulo="Este café tem endereço", estado="ajuste", versao=2)
    await estudio.ciclo()
    assert repo._p["meu-post"].estado == "revisao"
    assert "A prévia anterior continua valendo." in avisos(redis)[-1]


async def test_excecao_do_executor_vira_erro_do_trabalho_nao_do_servico():
    async def explode(p, repo):
        raise RuntimeError("spawn ENOENT")

    estudio, repo, _, _, _, _ = await montar([trabalho("a")], explode)
    assert await estudio.ciclo() is True
    assert repo.estado("a") == "erro"


async def test_teto_de_tempo_interrompe_a_sessao_e_diz_que_passou_do_tempo():
    cancelada = {}

    async def eterna(p, repo):
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            cancelada["sim"] = True
            raise

    estudio, repo, _, _, _, _ = await montar([trabalho("a")], eterna, teto_s=0.03)
    await estudio.ciclo()
    assert cancelada == {"sim": True}
    assert repo.estado("a") == "erro" and "passou do tempo" in repo._t["a"].erro


async def test_teto_de_tempo_vale_mesmo_se_o_executor_ignorar_o_cancelamento():
    async def surda(p, repo):
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            pass
        await asyncio.sleep(0.5)
        return ResultadoSessao(ok=True)

    estudio, repo, _, _, _, _ = await montar([trabalho("a")], surda, teto_s=0.03)
    await asyncio.wait_for(estudio.ciclo(), timeout=0.4)
    assert repo.estado("a") == "erro" and "passou do tempo" in repo._t["a"].erro


async def test_teto_de_chamadas_devolvido_pelo_executor_vira_mensagem_propria():
    async def voltas(p, repo):
        return ResultadoSessao(ok=False, erro="passou de 50 chamadas", estourou_voltas=True, voltas=51)

    estudio, repo, _, _, _, _ = await montar([trabalho("a")], voltas)
    await estudio.ciclo()
    assert "voltas demais" in repo._t["a"].erro


async def test_sessao_que_termina_bem_mas_nao_enviou_vira_erro():
    async def pronto(p, repo):
        return ResultadoSessao(ok=True, ultimo_texto="pronto!", voltas=9)

    estudio, repo, _, _, _, _ = await montar([trabalho("a")], pronto)
    await estudio.ciclo()
    assert repo.estado("a") == "erro" and "sem enviar" in repo._t["a"].erro


async def test_a_linha_erro_da_sessao_vai_para_o_rafael():
    async def desiste(p, repo):
        return ResultadoSessao(ok=True, voltas=4, ultimo_texto="Parei.\nERRO: a referência pede login e aqui não há navegador logado")

    estudio, repo, redis, _, _, _ = await montar([trabalho("a")], desiste)
    await estudio.ciclo()
    assert "a referência pede login e aqui não há navegador logado" in repo._t["a"].erro
    assert "a referência pede login e aqui não há navegador logado" in avisos(redis)[-1]


async def test_se_a_sessao_falhou_mas_o_envio_aconteceu_vale_o_envio():
    async def envia_e_cai(p, repo):
        repo.enviar(do_prompt(p))
        return ResultadoSessao(ok=False, erro="caiu depois", voltas=5)

    estudio, repo, redis, _, _, _ = await montar([trabalho("a")], envia_e_cai)
    await estudio.ciclo()
    assert repo.estado("a") == "feito" and not any("❌" in a for a in avisos(redis))


async def test_sem_conseguir_conferir_o_envio_nao_marca_erro():
    async def derruba(p, repo):
        repo.falhar["trabalhos"] = lambda: ConnectionError("o banco está fora do ar")
        return ResultadoSessao(ok=True, voltas=5)

    estudio, repo, redis, linhas, _, _ = await montar([trabalho("a")], derruba)
    await estudio.ciclo()
    assert repo._t["a"].estado == "em_andamento" and not any("❌" in a for a in avisos(redis))
    assert "envio-nao-conferido" in "\n".join(linhas)


# ── órfãos, log e desligamento ──

async def test_trabalho_em_andamento_de_uma_execucao_que_morreu_vira_erro():
    estudio, repo, redis, _, pedidos, _ = await montar([trabalho("morto", estado="em_andamento"), trabalho("a")], envia_e_acaba)
    assert await estudio.recuperar_orfaos() == 1
    assert repo.estado("morto") == "erro" and re.search("reiniciado|parou no meio", repo._t["morto"].erro)
    assert len(avisos(redis)) == 1 and pedidos == [] and repo.estado("a") == "pendente"


async def test_rodar_recupera_os_orfaos_antes_do_primeiro_trabalho_e_para_com_parar():
    estudio, repo, _, linhas, _, _ = await montar([trabalho("morto", estado="em_andamento"), trabalho("a")], envia_e_acaba)
    fim = asyncio.ensure_future(estudio.rodar())
    await asyncio.sleep(0.08)
    estudio.parar()
    await asyncio.wait_for(fim, timeout=1)
    assert repo.estado("morto") == "erro" and repo.estado("a") == "feito"
    assert repo.gravados.index(("morto", "erro")) < repo.gravados.index(("a", "em_andamento"))
    assert "parado" in linhas[-1]


async def test_parar_no_meio_de_um_trabalho_interrompe_a_sessao_e_avisa_que_foi_desligado():
    cancelada = {}

    async def eterna(p, repo):
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            cancelada["sim"] = True
            raise

    estudio, repo, redis, _, _, _ = await montar([trabalho("a")], eterna, teto_s=60)
    fim = asyncio.ensure_future(estudio.rodar())
    await asyncio.sleep(0.04)
    estudio.parar()
    await asyncio.wait_for(fim, timeout=1)
    assert cancelada == {"sim": True}
    assert repo.estado("a") == "erro" and "desligado" in repo._t["a"].erro and "desligado" in avisos(redis)[-1]


async def test_o_token_nunca_aparece_no_log_nem_no_aviso_ao_rafael():
    async def vaza(p, repo):
        return ResultadoSessao(ok=False, voltas=2, erro=f"falhou com X-Agente-Token: {TOKEN}",
                               ultimo_texto=f"ERRO: vi o {TOKEN} no ambiente")

    estudio, repo, redis, linhas, _, _ = await montar([trabalho("a"), trabalho("b", criado_em="2026-12-15T14:00:00+00:00")], vaza)
    await estudio.ciclo()
    repo.falhar["gravar_trabalho"] = lambda: RuntimeError(f"401 para token {TOKEN}")
    await estudio.ciclo()
    assert linhas and TOKEN not in "\n".join(linhas)
    assert TOKEN not in json.dumps(dict.get(redis, FILA, []))
    assert TOKEN not in json.dumps([t.para_dict() for t in repo._t.values()])


async def test_o_pedido_da_sessao_nao_leva_o_token():
    estudio, _, _, _, pedidos, _ = await montar([trabalho("a")], envia_e_acaba)
    await estudio.ciclo()
    assert TOKEN not in pedidos[0].prompt


# ── pausa: login do Claude vencido ou ausente ──

SEM_LOGIN = ResultadoSessao(ok=False, erro="Failed to authenticate: OAuth session expired", pausa="login")


async def test_login_vencido_pausa_a_fila_devolve_o_trabalho_e_avisa_uma_vez():
    logado = {"sim": False}

    async def sessao(p, repo):
        return await envia_e_acaba(p, repo) if logado["sim"] else SEM_LOGIN

    estudio, repo, redis, linhas, pedidos, relogio = await montar(
        [trabalho("a"), trabalho("b", criado_em="2026-12-15T14:00:00+00:00")], sessao)

    assert await estudio.ciclo() is False                      # falso: o laço espera em vez de emendar outra sessão
    assert repo.estado("a") == "pendente" and repo.estado("b") == "pendente"     # nenhum trabalho queimado
    sem_login = [a for a in avisos(redis) if "sem login do Claude na VPS" in a]
    assert len(sem_login) == 1
    assert not any("❌" in a for a in avisos(redis))
    assert dict.get(redis, CHAVE_PAUSA) == "login"

    for _ in range(5):                                         # dentro do intervalo da pausa: nem tenta
        assert await estudio.ciclo() is False
    assert len(pedidos) == 1

    relogio.avancar(301)                                       # passou o intervalo: tenta de novo, calado
    antes = len(avisos(redis))
    assert await estudio.ciclo() is False
    assert len(pedidos) == 2 and do_prompt(pedidos[1]) == "a"
    assert repo.estado("a") == "pendente" and len(avisos(redis)) == antes

    logado["sim"] = True                                       # o Rafael refez o login
    relogio.avancar(301)
    assert await estudio.ciclo() is True
    assert repo.estado("a") == "feito" and dict.get(redis, CHAVE_PAUSA) is None
    assert len([a for a in avisos(redis) if "voltou a funcionar" in a]) == 1
    assert await estudio.ciclo() is True                       # fila normal de novo, sem esperar o intervalo
    assert repo.estado("b") == "feito"
    assert len([a for a in avisos(redis) if "sem login do Claude na VPS" in a]) == 1
    assert "pausado" in "\n".join(linhas)


async def test_a_pausa_sobrevive_ao_reinicio_sem_avisar_de_novo():
    async def sessao(p, repo):
        return SEM_LOGIN

    estudio, repo, redis, _, _, _ = await montar([trabalho("a")], sessao)
    await estudio.ciclo()
    novo = Estudio(repo=repo, redis=redis, executar=lambda p: sessao(p, repo), log=lambda e, **c: None, workspace="/workspace",
                   intervalo_pausa_s=300, pausa_conferencia_s=0.001, graca_s=0.01)
    assert await novo.ciclo() is False
    assert repo.estado("a") == "pendente"
    assert len([a for a in avisos(redis) if "sem login" in a]) == 1
    assert len([a for a in avisos(redis) if "começou" in a]) == 1


async def test_ambiente_quebrado_tambem_pausa_com_aviso_proprio():
    async def sessao(p, repo):
        return ResultadoSessao(ok=False, erro="não consegui abrir o claude: [Errno 2] No such file", pausa="ambiente")

    estudio, repo, redis, _, _, _ = await montar([trabalho("a")], sessao)
    assert await estudio.ciclo() is False
    assert repo.estado("a") == "pendente" and dict.get(redis, CHAVE_PAUSA) == "ambiente"
    assert "não está conseguindo rodar na VPS" in avisos(redis)[-1] and "não consegui abrir o claude" in avisos(redis)[-1]


async def test_desligar_durante_a_pausa_nao_marca_erro():
    async def sessao(p, repo):
        return SEM_LOGIN

    estudio, repo, redis, _, _, _ = await montar([trabalho("a")], sessao)
    fim = asyncio.ensure_future(estudio.rodar())
    await asyncio.sleep(0.05)
    estudio.parar()
    await asyncio.wait_for(fim, timeout=1)
    assert repo.estado("a") == "pendente" and not any("❌" in a for a in avisos(redis))


# ── funções puras ──

def test_linha_de_erro_pega_a_ultima_linha_erro_sem_o_prefixo():
    assert linha_de_erro("Parei.\n**ERRO: o site pediu login**") == "o site pediu login"
    assert linha_de_erro("erro: primeira\ntexto\n- ERRO: segunda") == "segunda"
    assert linha_de_erro("tudo certo") is None and linha_de_erro(None) is None


def test_mensagem_de_erro_e_curta_e_pede_para_mandar_de_novo():
    m = mensagem_de_erro("tempo", None, 20 * 60)
    assert "20 minutos" in m and m.endswith("Mande o pedido de novo para tentar outra vez.")
    assert len(mensagem_de_erro("falha", "x" * 900, 60)) <= 400
    assert "Motivo: faltou a foto." in mensagem_de_erro("sem-envio", "faltou a foto", 60)


# ── motor Gemini: pausa por chave e por cota, e o custo de cada trabalho ──

async def test_sem_a_chave_do_gemini_pausa_a_fila_com_aviso_proprio():
    async def sessao(p, repo):
        return ResultadoSessao(ok=False, erro="falta a GEMINI_API_KEY", pausa="chave")

    estudio, repo, redis, _, _, _ = await montar([trabalho("a")], sessao, nome_motor="Gemini")
    assert await estudio.ciclo() is False
    assert repo.estado("a") == "pendente" and dict.get(redis, CHAVE_PAUSA) == "chave"
    assert "chave do Gemini" in avisos(redis)[-1] and "Claude" not in avisos(redis)[-1]
    assert not any("❌" in a for a in avisos(redis))


async def test_cota_esgotada_avisa_com_o_nome_do_motor_em_uso():
    async def sessao(p, repo):
        return ResultadoSessao(ok=False, erro="429 RESOURCE_EXHAUSTED", pausa="limite")

    estudio, repo, redis, _, _, _ = await montar([trabalho("a")], sessao, nome_motor="Gemini")
    await estudio.ciclo()
    assert "limite de uso do Gemini" in avisos(redis)[-1] and repo.estado("a") == "pendente"


async def test_o_custo_da_sessao_fica_gravado_no_trabalho_e_no_log():
    async def sessao(p, repo):
        repo.enviar(do_prompt(p))
        return ResultadoSessao(ok=True, ultimo_texto="enviado", voltas=31, custo_usd=0.0421, tokens_entrada=41000,
                               tokens_saida=3000, buscas=2, modelo="gemini-3.8-flash")

    estudio, repo, _, linhas, _, _ = await montar([trabalho("a")], sessao, nome_motor="Gemini")
    assert await estudio.ciclo() is True
    custo = repo._t["a"].custo
    assert custo["usd"] == 0.0421 and custo["motor"] == "Gemini" and custo["modelo"] == "gemini-3.8-flash"
    assert (custo["tokens_entrada"], custo["tokens_saida"], custo["buscas"], custo["voltas"], custo["sessoes"]) == (41000, 3000, 2, 31, 1)
    assert repo.estado("a") == "feito"                          # gravar o custo não reabre o trabalho
    assert "0.0421" in "\n".join(linhas)


async def test_o_custo_tambem_fica_no_trabalho_que_deu_erro_e_soma_com_a_tentativa_anterior():
    async def sessao(p, repo):
        return ResultadoSessao(ok=False, erro="quebrou", voltas=5, custo_usd=0.01, tokens_entrada=1000, tokens_saida=100, modelo="gemini-3.8-flash")

    antigo = trabalho("a", custo={"motor": "Gemini", "modelo": "gemini-3.8-flash", "usd": 0.02, "tokens_entrada": 2000,
                                  "tokens_saida": 200, "buscas": 0, "voltas": 9, "segundos": 60, "sessoes": 1})
    estudio, repo, _, _, _, _ = await montar([antigo], sessao, nome_motor="Gemini")
    await estudio.ciclo()
    custo = repo._t["a"].custo
    assert repo.estado("a") == "erro" and custo["usd"] == 0.03 and custo["tokens_entrada"] == 3000 and custo["sessoes"] == 2


async def test_falha_ao_gravar_o_custo_nao_muda_o_desfecho_do_trabalho():
    async def sessao(p, repo):
        repo.enviar(do_prompt(p))
        repo.falhar["gravar_trabalho"] = lambda: RuntimeError("banco fora")
        return ResultadoSessao(ok=True, ultimo_texto="enviado", voltas=3, custo_usd=0.01)

    estudio, repo, redis, linhas, _, _ = await montar([trabalho("a")], sessao)
    assert await estudio.ciclo() is True
    assert repo.estado("a") == "feito" and not any("❌" in a for a in avisos(redis))
    assert "gravar o custo" in "\n".join(linhas)
