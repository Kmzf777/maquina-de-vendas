"""Webhook de representantes (08/12/2026).

O formulário "Seja nosso representante" do site (Shopify, tema Canastra M5) chama
POST /api/webhooks/representante direto do navegador. A rota é pública, então:
  - CORS só para as origens do site (o CORS global do CRM não muda);
  - Origin de fora da lista é recusado sem gravar (curl/servidor, sem Origin, passa);
  - corpo validado (enums do formulário, WhatsApp com DDD), no máximo 8 KB;
  - limite por IP no Redis (o IP é o que o Traefik viu: último item do X-Forwarded-For);
  - campo isca `website`: robô que preenche recebe ok e nada é gravado.
"""
import json

import pytest
from fastapi.testclient import TestClient

import app.representantes.router as rr
import app.representantes.service as rs
from app.main import app

LOJATESTE = "https://lojateste.cafecanastra.com"
MYSHOPIFY = "https://avzzvp-w1.myshopify.com"
LOJA = "https://cafecanastra.com"
INTRUSO = "https://golpe.example.com"
URL = "/api/webhooks/representante"

CADASTRO = {
    "nome": "Maria Souza",
    "whatsapp": "(34) 99999-9999",
    "email": "maria@emporio.com.br",
    "atende_cafeterias": True,
    "atende_emporios": False,
    "atende_supermercados": True,
    "atende_outros": True,
    "outros_pontos": "padarias",
    "marcas_que_vende": "2 a 5",
    "vende_por_mes": "R$ 10 a 20 mil",
    "origem": "site-representante",
}


class FakeRedis:
    def __init__(self):
        self.contas: dict[str, int] = {}
        self.ttl: dict[str, int] = {}

    async def incr(self, chave):
        self.contas[chave] = self.contas.get(chave, 0) + 1
        return self.contas[chave]

    async def expire(self, chave, segundos):
        self.ttl[chave] = segundos
        return True


class RedisQuebrado:
    async def incr(self, chave):
        raise ConnectionError("redis fora")

    async def expire(self, chave, segundos):
        raise ConnectionError("redis fora")


@pytest.fixture
def gravados(monkeypatch):
    linhas: list[dict] = []

    def fake_gravar(linha: dict) -> str:
        linhas.append(linha)
        return f"id-{len(linhas)}"

    monkeypatch.setattr(rr, "gravar_representante", fake_gravar)
    return linhas


@pytest.fixture(autouse=True)
def _estado_do_app_intacto():
    """Guarda e devolve o estado do app em cada teste.

    Era `monkeypatch.setattr(app.state, "redis", ..., raising=False)`: na volta o pytest apaga o
    atributo e, no CI (FastAPI 0.165/Starlette 1.10 instalados do zero), ele já não existia:
    `KeyError: 'redis'` no teardown barrou o deploy do backend em 08 e 09/12. Vários testes antigos
    gravam `app.state.redis` sem limpar, então o estado inicial muda com a ordem da suíte.
    """
    antes = dict(app.state._state)
    yield
    app.state._state.clear()
    app.state._state.update(antes)


@pytest.fixture
def redis():
    fake = FakeRedis()
    app.state.redis = fake
    return fake


@pytest.fixture
def cliente(gravados, redis):
    return TestClient(app)


def _post(cliente, corpo=None, *, origem=LOJATESTE, ip="200.1.1.1", conteudo=None, tipo="application/json"):
    headers = {"Content-Type": tipo, "X-Forwarded-For": ip}
    if origem:
        headers["Origin"] = origem
    dados = conteudo if conteudo is not None else json.dumps(corpo if corpo is not None else CADASTRO)
    return cliente.post(URL, content=dados, headers=headers)


# ─── caminho feliz ──────────────────────────────────────────────────────────────

def test_cadastro_valido_grava_e_responde_ok_com_id(cliente, gravados):
    r = _post(cliente)
    assert r.status_code == 200
    assert r.json() == {"ok": True, "id": "id-1"}
    assert r.headers["access-control-allow-origin"] == LOJATESTE
    assert len(gravados) == 1
    linha = gravados[0]
    assert linha["nome"] == "Maria Souza"
    assert linha["whatsapp"] == "34999999999"  # só dígitos, sem o 55
    assert linha["email"] == "maria@emporio.com.br"
    assert linha["atende_cafeterias"] is True
    assert linha["atende_emporios"] is False
    assert linha["atende_supermercados"] is True
    assert linha["atende_outros"] is True
    assert linha["outros_pontos"] == "padarias"
    assert linha["marcas_que_vende"] == "2 a 5"
    assert linha["vende_por_mes"] == "R$ 10 a 20 mil"
    assert linha["origem"] == "site-representante"


def test_whatsapp_com_55_e_mais_vira_so_ddd_e_numero(cliente, gravados):
    r = _post(cliente, {**CADASTRO, "whatsapp": "+55 (34) 99999-9999"})
    assert r.status_code == 200
    assert gravados[0]["whatsapp"] == "34999999999"


def test_fixo_com_ddd_de_10_digitos_e_aceito(cliente, gravados):
    r = _post(cliente, {**CADASTRO, "whatsapp": "(34) 3333-4444"})
    assert r.status_code == 200
    assert gravados[0]["whatsapp"] == "3433334444"


def test_campos_opcionais_vazios_viram_nulo_e_pontos_falso(cliente, gravados):
    r = _post(cliente, {"nome": "Zé", "whatsapp": "34 98888-7777"})
    assert r.status_code == 200
    linha = gravados[0]
    assert linha["email"] is None
    assert linha["outros_pontos"] is None
    assert linha["marcas_que_vende"] is None
    assert linha["vende_por_mes"] is None
    assert linha["atende_cafeterias"] is False
    assert linha["origem"] == "site"


def test_texto_e_espacos_sao_aparados(cliente, gravados):
    _post(cliente, {**CADASTRO, "nome": "  Maria  ", "email": "  MARIA@X.COM ", "outros_pontos": "  "})
    assert gravados[0]["nome"] == "Maria"
    assert gravados[0]["email"] == "maria@x.com"
    assert gravados[0]["outros_pontos"] is None


def test_aceita_text_plain_que_nao_dispara_preflight(cliente, gravados):
    r = _post(cliente, tipo="text/plain;charset=UTF-8")
    assert r.status_code == 200
    assert len(gravados) == 1


def test_curl_sem_origin_grava(cliente, gravados):
    r = _post(cliente, origem=None)
    assert r.status_code == 200
    assert "access-control-allow-origin" not in r.headers
    assert len(gravados) == 1


@pytest.mark.parametrize("origem", [LOJATESTE, MYSHOPIFY, LOJA, "https://www.cafecanastra.com"])
def test_origens_do_site_recebem_cors(cliente, gravados, origem):
    r = _post(cliente, origem=origem)
    assert r.status_code == 200
    assert r.headers["access-control-allow-origin"] == origem
    assert "Origin" in r.headers.get("vary", "")


# ─── CORS ───────────────────────────────────────────────────────────────────────

def _preflight(cliente, origem):
    return cliente.options(URL, headers={
        "Origin": origem,
        "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "content-type",
    })


def test_preflight_da_loja_libera_post_e_content_type(cliente):
    r = _preflight(cliente, LOJATESTE)
    assert r.status_code in (200, 204)
    assert r.headers["access-control-allow-origin"] == LOJATESTE
    assert "POST" in r.headers["access-control-allow-methods"]
    assert "content-type" in r.headers["access-control-allow-headers"].lower()
    assert "access-control-allow-credentials" not in r.headers


def test_preflight_de_origem_estranha_nao_libera(cliente):
    r = _preflight(cliente, INTRUSO)
    assert r.headers.get("access-control-allow-origin") != INTRUSO
    assert r.status_code >= 400


def test_post_de_origem_estranha_e_recusado_sem_gravar(cliente, gravados):
    r = _post(cliente, origem=INTRUSO)
    assert r.status_code == 403
    assert r.json()["ok"] is False
    assert r.headers.get("access-control-allow-origin") != INTRUSO
    assert gravados == []


def test_cors_do_site_nao_vaza_para_outras_rotas(cliente):
    r = cliente.options("/api/leads", headers={
        "Origin": LOJATESTE,
        "Access-Control-Request-Method": "GET",
    })
    assert r.headers.get("access-control-allow-origin") != LOJATESTE


# ─── validação ──────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("mudanca", [
    {"nome": ""},
    {"nome": "   "},
    {"nome": "x" * 121},
    {"whatsapp": ""},
    {"whatsapp": "12345"},
    {"whatsapp": "(34) 99999-99999999"},
    {"email": "nao-e-email"},
    {"marcas_que_vende": "mil"},
    {"vende_por_mes": "R$ 1 milhão"},
    {"outros_pontos": "y" * 301},
    {"origem": "o" * 101},
    {"atende_cafeterias": "talvez"},
])
def test_corpo_invalido_responde_400_sem_gravar(cliente, gravados, mudanca):
    r = _post(cliente, {**CADASTRO, **mudanca})
    assert r.status_code == 400
    corpo = r.json()
    assert corpo["ok"] is False
    assert corpo["error"]
    assert r.headers["access-control-allow-origin"] == LOJATESTE  # o site consegue ler o erro
    assert gravados == []


def test_json_quebrado_responde_400(cliente, gravados):
    r = _post(cliente, conteudo="{nome: ")
    assert r.status_code == 400
    assert r.json()["ok"] is False
    assert gravados == []


def test_corpo_que_nao_e_objeto_responde_400(cliente, gravados):
    r = _post(cliente, conteudo="[1, 2]")
    assert r.status_code == 400
    assert gravados == []


def test_corpo_acima_de_8kb_responde_413(cliente, gravados):
    r = _post(cliente, {**CADASTRO, "lixo": "z" * 9000})
    assert r.status_code == 413
    assert r.json()["ok"] is False
    assert gravados == []


def test_campos_desconhecidos_pequenos_sao_ignorados(cliente, gravados):
    r = _post(cliente, {**CADASTRO, "utm_source": "instagram"})
    assert r.status_code == 200
    assert "utm_source" not in gravados[0]


# ─── abuso ──────────────────────────────────────────────────────────────────────

def test_limite_por_ip(cliente, gravados, redis):
    for _ in range(rs.LIMITE_POR_IP):
        assert _post(cliente, ip="200.9.9.9").status_code == 200
    r = _post(cliente, ip="200.9.9.9")
    assert r.status_code == 429
    assert r.json()["ok"] is False
    assert r.headers["access-control-allow-origin"] == LOJATESTE
    assert len(gravados) == rs.LIMITE_POR_IP
    # Outro IP segue passando.
    assert _post(cliente, ip="200.8.8.8").status_code == 200
    assert redis.ttl  # a janela expira


def test_ip_e_o_ultimo_do_x_forwarded_for(cliente, gravados):
    # O primeiro item vem do cliente (forjável); o último é o que o Traefik viu.
    for i in range(rs.LIMITE_POR_IP):
        assert _post(cliente, ip=f"1.1.1.{i}, 200.7.7.7").status_code == 200
    assert _post(cliente, ip="9.9.9.9, 200.7.7.7").status_code == 429


def test_redis_fora_do_ar_nao_derruba_o_cadastro(cliente, gravados, monkeypatch):
    app.state.redis = RedisQuebrado()
    r = _post(cliente)
    assert r.status_code == 200
    assert len(gravados) == 1


def test_isca_preenchida_responde_ok_sem_gravar(cliente, gravados):
    r = _post(cliente, {**CADASTRO, "website": "http://spam.example"})
    assert r.status_code == 200
    assert r.json()["ok"] is True
    assert gravados == []


def test_falha_ao_gravar_responde_500_json(cliente, monkeypatch):
    def quebra(linha):
        raise RuntimeError("supabase fora")

    monkeypatch.setattr(rr, "gravar_representante", quebra)
    r = _post(cliente)
    assert r.status_code == 500
    assert r.json() == {"ok": False, "error": "Não foi possível salvar agora. Tente de novo."}
    assert r.headers["access-control-allow-origin"] == LOJATESTE


# ─── gravação ───────────────────────────────────────────────────────────────────

def test_gravar_representante_insere_na_tabela_e_devolve_id(monkeypatch):
    chamadas = {}

    class Exec:
        data = [{"id": "uuid-1"}]

    class Tabela:
        def insert(self, linha):
            chamadas["linha"] = linha
            return self

        def execute(self):
            return Exec()

    class Sb:
        def table(self, nome):
            chamadas["tabela"] = nome
            return Tabela()

    monkeypatch.setattr(rs, "get_supabase", lambda: Sb())
    assert rs.gravar_representante({"nome": "A", "whatsapp": "34999999999"}) == "uuid-1"
    assert chamadas["tabela"] == "representantes"
    assert chamadas["linha"]["nome"] == "A"
