"""Teste diferencial das conversas, sem rede (decisão P7 do Rafael, 04/12/2026).

As 7 conversas do roteiro do testador entram como payloads de webhook da Meta pelo endpoint
real, passam pelo buffer, pelo processador e pela ValerIA de botões, e saem pelo provedor falso
do repositório. O arnês (`tests/diferencial_conversas/arnes.py`) roda igual em qualquer árvore.

O que se exige: TUDO o que o lead recebe (texto, botões, lista, foto, cartão de contato) é
idêntico ao que `origin/master` envia (`diferencial_conversas/referencia_master.json`, gerado
com o mesmo arnês na árvore de produção). A diferença permitida é só o que fica gravado: card,
segmento, responsável.

Para refazer a referência depois de mudar o master:

    git worktree add --detach <pasta> origin/master
    python tests/diferencial_conversas/arnes.py <pasta>/backend tests/diferencial_conversas/referencia_master.json
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
PASTA = BACKEND / "tests" / "diferencial_conversas"
REFERENCIA = json.loads((PASTA / "referencia_master.json").read_text(encoding="utf-8"))["conversas"]
NOMES = [c["nome"] for c in json.loads((PASTA / "conversas.json").read_text(encoding="utf-8"))["conversas"]]

JOAO = "1c3c78ed-ef47-4dca-9a63-2052f28e8fd6"
FUNIS_DO_JOAO = ("João - Atacado", "João - Private Label")


@pytest.fixture(scope="module")
def atual(tmp_path_factory):
    destino = tmp_path_factory.mktemp("diferencial") / "atual.json"
    ambiente = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "PYTHONIOENCODING": "utf-8"}
    r = subprocess.run([sys.executable, str(PASTA / "arnes.py"), str(BACKEND), str(destino)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=600, env=ambiente, cwd=str(BACKEND))
    assert r.returncode == 0, r.stderr[-3000:]
    return json.loads(destino.read_text(encoding="utf-8"))["conversas"]


def _cards(conversa, funis=FUNIS_DO_JOAO):
    return [c for c in conversa["estado"]["cards"] if c["funil"] in funis]


def test_o_roteiro_tem_as_sete_conversas():
    assert len(NOMES) == 7 and set(REFERENCIA) == set(NOMES)


@pytest.mark.parametrize("nome", NOMES)
def test_o_lead_recebe_exatamente_o_que_recebe_em_producao(atual, nome):
    esperado, obtido = REFERENCIA[nome]["passos"], atual[nome]["passos"]
    assert len(obtido) == len(esperado)
    for n, (e, o) in enumerate(zip(esperado, obtido), start=1):
        assert "problemas" not in o, f"passo {n}: {o.get('problemas')}"
        assert o["lead"] == e["lead"]
        assert o["enviado"] == e["enviado"], f"passo {n} ({o['lead']}): o envio mudou"


def test_a_referencia_nao_esta_vazia():
    # Guarda contra arnês mudo: produção responde a todo passo, menos ao robô e ao bloqueado.
    for nome, conversa in REFERENCIA.items():
        assert "problemas" not in json.dumps(conversa["passos"]), nome
        assert all(p["enviado"] for p in conversa["passos"]), nome
    textos = json.dumps(REFERENCIA, ensure_ascii=False)
    for trecho in ("aqui é a Valéria", "já chamei o João Brás", "já passei pro Arthur",
                   "pra seguir, é só tocar numa das opções abaixo", "não te mando mais mensagem"):
        assert trecho in textos, trecho
    assert "{" not in "".join(e.get("body") or "" for c in REFERENCIA.values()
                              for p in c["passos"] for e in p["enviado"]), "marcador sem preencher"


def test_em_producao_o_repasse_nao_deixa_card_nem_segmento():
    # O defeito que este deploy conserta, visto na referência de `origin/master`.
    for nome in NOMES[:5]:
        estado = REFERENCIA[nome]["estado"]
        assert estado["repassado"] and estado["lead"]["segmento"] is None and _cards(REFERENCIA[nome]) == [], nome


# ── A diferença PERMITIDA: o que passa a ficar gravado ────────────────────────────────

def test_atacado_completo_deixa_card_segmento_e_responsavel(atual):
    c = atual["1 atacado completo"]
    assert c["estado"]["lead"]["segmento"] == "atacado" and c["estado"]["lead"]["assigned_to"] == JOAO
    cards = _cards(c)
    assert [k["funil"] for k in cards] == ["João - Atacado"] and cards[0]["responsavel"] == JOAO


def test_private_label_vai_para_o_funil_de_private_label(atual):
    c = atual["2 café com a sua marca"]
    assert c["estado"]["lead"]["segmento"] == "private_label"
    assert [k["funil"] for k in _cards(c)] == ["João - Private Label"]


@pytest.mark.parametrize("nome", ["3 consumo e tenho uma dúvida", "4 quem só digita"])
def test_pediu_humano_sem_ramo_vai_a_joao_atacado_marcado(atual, nome):
    cards = _cards(atual[nome])
    assert [k["funil"] for k in cards] == ["João - Atacado"]
    assert "(pediu humano, sem ramo)" in cards[0]["titulo"]
    assert atual[nome]["estado"]["lead"]["segmento"] in (None, "consumo")


def test_exportacao_vai_ao_arthur_e_nao_entra_nos_funis_do_joao(atual):
    c = atual["5 exportação"]
    assert _cards(c) == [] and [k["funil"] for k in c["estado"]["cards"]] == ["Arthur - Exportação"]


def test_sem_cnpj_nao_e_repassado_e_nao_ganha_card(atual):
    estado = atual["6 sem CNPJ"]["estado"]
    assert estado["repassado"] is False and estado["cards"] == [] and estado["lead"]["human_control"] is False


def test_pedido_para_parar_grava_o_bloqueio_e_nao_cria_card_do_joao(atual):
    c = atual["7 não agora e pedido para parar"]
    assert c["estado"]["lead"]["opt_out"] is True and _cards(c) == []
