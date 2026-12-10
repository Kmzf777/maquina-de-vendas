"""S5, decisão H77 do Rafael (08/12/2026; pedido T5 da Tati): públicos automáticos diários
"Lead bom – Atacado" e "Lead bom – PL" na Meta, no mesmo sincronizador dos públicos de compradores.

- Quem entra: lead com `lead_bom = true` e `segmento` atacado (→ Atacado) ou private_label (→ PL).
  Sem segmento, consumo ou exportação: fica de fora e é contado.
- Quem sai: desmarcado ou com segmento trocado sai na rodada seguinte (só o que o job enviou).
- O job NUNCA cria público: só manda para o ID que estiver em `META_AUDIENCE_LEAD_BOM_ATACADO_ID`
  / `META_AUDIENCE_LEAD_BOM_PL_ID`. Sem ID, a parte do lead bom não chama a Meta.
- Público comum (não é por valor): as linhas vão sem `LOOKALIKE_VALUE` (schema `SCHEMA_ID`).
- Uma falha no lead bom não para os públicos de compradores."""
from __future__ import annotations

import json
from datetime import datetime, timezone

import httpx
import pytest

from app.audiences import diff, lead_bom as lb, meta, service
from app.audiences.source import Store
from tests.test_audiences_service_2026_10_31 import FakeGoogle, FakeMeta, FakeRedis, FakeStore, fake_bling, _fato

AGORA = datetime(2026, 12, 8, 4, 0, tzinfo=timezone.utc)
ID_AT, ID_PL = "120260000000000001", "120260000000000002"


def lead(id_="l1", **extra):
    base = {"id": id_, "name": "Maria da Silva", "phone": "5534991234567", "email": "Maria@X.com",
            "segmento": "atacado", "lead_bom": True, "municipio": "Uberlândia", "uf": "mg", "cep": "38400-100"}
    return {**base, **extra}


@pytest.fixture
def ids(monkeypatch):
    monkeypatch.setenv("META_AUDIENCE_LEAD_BOM_ATACADO_ID", ID_AT)
    monkeypatch.setenv("META_AUDIENCE_LEAD_BOM_PL_ID", f" {ID_PL} ")


@pytest.fixture(autouse=True)
def _sem_ids(monkeypatch):
    monkeypatch.delenv("META_AUDIENCE_LEAD_BOM_ATACADO_ID", raising=False)
    monkeypatch.delenv("META_AUDIENCE_LEAD_BOM_PL_ID", raising=False)
    monkeypatch.setenv("GOOGLE_ADS_CUSTOMER_ID", "1234567890")


# ── Públicos configurados ───────────────────────────────────────────────────
def test_sem_id_no_env_nao_ha_publico_de_lead_bom():
    assert lb.publicos() == []


def test_com_id_os_dois_publicos_com_chave_propria(ids):
    pubs = {a.key: a for a in lb.publicos()}
    assert set(pubs) == {"meta_lead_bom_atacado", "meta_lead_bom_pl"}
    assert pubs["meta_lead_bom_atacado"].audience_id == ID_AT and pubs["meta_lead_bom_atacado"].segment == "atacado"
    assert pubs["meta_lead_bom_pl"].audience_id == ID_PL and pubs["meta_lead_bom_pl"].segment == "pl"
    assert all(a.platform == "meta" for a in pubs.values())


def test_so_um_id_so_um_publico(monkeypatch):
    monkeypatch.setenv("META_AUDIENCE_LEAD_BOM_PL_ID", ID_PL)
    assert [a.key for a in lb.publicos()] == ["meta_lead_bom_pl"]


# ── Quem entra ──────────────────────────────────────────────────────────────
def test_lead_bom_atacado_vira_pessoa_de_atacado():
    p = lb.montar_pessoa(lead())
    assert (p.atacado, p.pl) == (True, False)
    assert p.celulares == ["5534991234567"] and p.emails == ["maria@x.com"]
    assert (p.nome, p.sobrenome, p.cidade, p.uf, p.cep) == ("maria", "silva", "uberlandia", "mg", "38400100")
    assert p.valor == 0.0 and p.lead_id == "l1"


def test_lead_bom_private_label_vira_pl():
    p = lb.montar_pessoa(lead(segmento="private_label"))
    assert (p.atacado, p.pl) == (False, True)


@pytest.mark.parametrize("extra", [{"lead_bom": False}, {"lead_bom": None}, {"segmento": None},
                                   {"segmento": "consumo"}, {"segmento": "exportacao"}])
def test_fora_do_publico(extra):
    assert lb.montar_pessoa(lead(**extra)) is None


def test_sem_celular_nem_email_nao_entra():
    assert lb.montar_pessoa(lead(phone="3432221111", email=None)) is None


def test_contagem():
    c = lb.contar([lead("a"), lead("b", segmento="private_label"), lead("c", segmento=None),
                   lead("d", segmento="consumo"), lead("e", lead_bom=False), lead("f", phone=None, email=None)])
    assert c == {"marcados": 5, "atacado": 1, "pl": 1, "sem_segmento": 1, "outro_segmento": 1, "sem_contato": 1}


# ── Cliente da Meta: público comum, sem valor ───────────────────────────────
def test_add_users_aceita_o_schema_sem_valor(monkeypatch):
    monkeypatch.setenv("META_AUDIENCES_ACCESS_TOKEN", "tok")
    seen = []

    def handler(req):
        seen.append(req)
        return httpx.Response(200, json={"num_received": 1, "num_invalid_entries": 0})

    ident = meta.identidade(meta.build_rows([lb.montar_pessoa(lead())])[0])
    meta.add_users("AUD1", [ident], schema=meta.SCHEMA_ID, transport=httpx.MockTransport(handler))
    from urllib.parse import parse_qs
    payload = json.loads(parse_qs(seen[0].content.decode())["payload"][0])
    assert payload["schema"] == meta.SCHEMA_ID and payload["data"] == [ident] and len(ident) == 8


# ── Rodada do sincronizador ─────────────────────────────────────────────────
class Store5(FakeStore):
    def __init__(self, *a, leads=None, falha_leads=False, **k):
        super().__init__(*a, **k)
        self._leads = list(leads or [])
        self.falha_leads = falha_leads

    def leads_lead_bom(self):
        if self.falha_leads:
            raise RuntimeError("coluna lead_bom não existe")
        return list(self._leads)


async def _run(store, *, dry_run=False, m=None):
    return await service.run(trigger="automatica", dry_run=dry_run, store=store, redis=FakeRedis(), agora=AGORA,
                             meta_mod=m or FakeMeta(), google_mod=FakeGoogle(), bling=fake_bling)


async def test_sem_id_nada_de_lead_bom_vai_a_meta_e_compradores_seguem():
    store = Store5([_fato("a", pipeline_pl=True)], leads=[lead()])
    m = FakeMeta()
    res = await _run(store, m=m)
    assert {a for a, _ in m.adds} == {"120252789539440163"}
    assert {r["audience_key"] for r in store.runs} == {"meta_pl", "meta_atacado", "google_pl", "google_atacado"}
    assert res["lead_bom"] == {"configurado": False}


async def test_com_id_envia_cada_um_ao_seu_publico_sem_valor(ids):
    store = Store5([], leads=[lead("a"), lead("b", segmento="private_label", phone="5534998887777", email=None),
                              lead("c", segmento=None)])
    m = FakeMeta()
    res = await _run(store, m=m)
    adds = dict(m.adds)
    assert len(adds[ID_AT]) == 1 and len(adds[ID_AT][0]) == 8
    assert len(adds[ID_PL]) == 1 and adds[ID_PL][0][1]  # telefone em hash
    keys = {r["audience_key"]: r for r in store.runs}
    assert keys["meta_lead_bom_atacado"]["pessoas"] == 1 and keys["meta_lead_bom_atacado"]["audience_id"] == ID_AT
    assert keys["meta_lead_bom_pl"]["linhas_enviadas"] == 1 and keys["meta_lead_bom_pl"]["erro"] is None
    assert res["lead_bom"]["contagem"] == {"marcados": 3, "atacado": 1, "pl": 1, "sem_segmento": 1,
                                          "outro_segmento": 0, "sem_contato": 0}
    gravados = {k for k, _ in store.upserts}
    assert {"meta_lead_bom_atacado", "meta_lead_bom_pl"} <= gravados


async def test_desmarcado_sai_do_publico(ids):
    row = meta.build_rows([lb.montar_pessoa(lead("velho"))])[0]
    ident = {"row": meta.identidade(row)}
    store = Store5([], leads=[], ativos={"meta_lead_bom_atacado": {diff.ident_hash(ident): ident}})
    m = FakeMeta()
    await _run(store, m=m)
    assert (ID_AT, [meta.identidade(row)]) in m.removes
    assert store.removidos and store.removidos[0][0] == "meta_lead_bom_atacado"


async def test_reenvio_do_mesmo_lead_nao_remove(ids):
    row = meta.build_rows([lb.montar_pessoa(lead("a"))])[0]
    ident = {"row": meta.identidade(row)}
    store = Store5([], leads=[lead("a")], ativos={"meta_lead_bom_atacado": {diff.ident_hash(ident): ident}})
    m = FakeMeta()
    await _run(store, m=m)
    assert all(ids == [[lb._hash_teste(t)] for t in lb.TELEFONES_DE_TESTE] for _, ids in m.removes)


async def test_dry_run_so_confere_o_publico(ids):
    store = Store5([], leads=[lead("a")])
    m = FakeMeta()
    await _run(store, dry_run=True, m=m)
    assert ID_AT in m.checks and ID_PL in m.checks
    assert all(a not in (ID_AT, ID_PL) for a, _ in m.adds) and not store.upserts


async def test_falha_ao_ler_os_leads_nao_para_os_compradores(ids):
    store = Store5([_fato("a", pipeline_pl=True)], falha_leads=True)
    m = FakeMeta()
    res = await _run(store, m=m)
    assert "120252789539440163" in {a for a, _ in m.adds}
    assert "coluna lead_bom" in res["lead_bom"]["erro"]
    assert {r["audience_key"] for r in store.runs} == {"meta_pl", "meta_atacado", "google_pl", "google_atacado"}


async def test_falha_na_meta_de_um_publico_vira_erro_registrado(ids):
    store = Store5([], leads=[lead("a")])
    res = await _run(store, m=FakeMeta(falha=True))
    keys = {r["audience_key"]: r for r in store.runs}
    assert "Meta caiu" in keys["meta_lead_bom_atacado"]["erro"]
    assert res["por_publico"]["meta_lead_bom_atacado"]["erro"]


# ── Leitura no banco ────────────────────────────────────────────────────────
def test_store_le_os_marcados_em_paginas():
    chamadas = []

    class Q:
        def __init__(self): self.f = []
        def select(self, c): chamadas.append(("select", c)); return self
        def eq(self, c, v): chamadas.append(("eq", c, v)); return self
        def order(self, c): chamadas.append(("order", c)); return self
        def range(self, a, b): chamadas.append(("range", a, b)); return self
        def execute(self):
            class R: data = [{"id": "x"}]
            return R()

    class SB:
        def table(self, n): chamadas.append(("table", n)); return Q()

    assert Store(SB()).leads_lead_bom() == [{"id": "x"}]
    assert ("eq", "lead_bom", True) in chamadas and ("table", "leads") in chamadas
    assert any(c[0] == "range" for c in chamadas)
    sel = next(c[1] for c in chamadas if c[0] == "select")
    for col in ("id", "name", "phone", "email", "segmento", "lead_bom", "municipio", "uf", "cep"):
        assert col in sel


# ── Google (Customer Match) no mesmo job (decisão 22 B do Rafael, 09/12/2026) ─
GID_AT, GID_PL = "9500000001", "9500000002"


@pytest.fixture
def gids(monkeypatch):
    monkeypatch.setenv("GOOGLE_AUDIENCE_LEAD_BOM_ATACADO_ID", GID_AT)
    monkeypatch.setenv("GOOGLE_AUDIENCE_LEAD_BOM_PL_ID", GID_PL)


@pytest.fixture(autouse=True)
def _sem_gids(monkeypatch):
    monkeypatch.delenv("GOOGLE_AUDIENCE_LEAD_BOM_ATACADO_ID", raising=False)
    monkeypatch.delenv("GOOGLE_AUDIENCE_LEAD_BOM_PL_ID", raising=False)


def test_publicos_do_google_so_com_id(gids):
    pubs = {a.key: a for a in lb.publicos()}
    assert set(pubs) == {"google_lead_bom_atacado", "google_lead_bom_pl"}
    assert pubs["google_lead_bom_atacado"].platform == "google" and pubs["google_lead_bom_atacado"].audience_id == GID_AT
    assert pubs["google_lead_bom_pl"].segment == "pl"


async def _run_g(store, *, dry_run=False, m=None, g=None):
    return await service.run(trigger="automatica", dry_run=dry_run, store=store, redis=FakeRedis(), agora=AGORA,
                             meta_mod=m or FakeMeta(), google_mod=g or FakeGoogle(), bling=fake_bling)


async def test_google_recebe_cada_segmento_no_seu_publico(ids, gids):
    store = Store5([], leads=[lead("a"), lead("b", segmento="private_label")])
    g = FakeGoogle()
    res = await _run_g(store, g=g)
    ingests = {a: (membros, vo) for a, membros, vo in g.ingests}
    assert set(ingests) == {GID_AT, GID_PL}
    assert all(vo is False for _, vo in ingests.values())
    assert ingests[GID_AT][0][0]["userData"]["userIdentifiers"]
    keys = {r["audience_key"]: r for r in store.runs}
    assert keys["google_lead_bom_atacado"]["pessoas"] == 1 and keys["google_lead_bom_pl"]["erro"] is None
    assert {"google_lead_bom_atacado", "google_lead_bom_pl"} <= {k for k, _ in store.upserts}
    assert "google_lead_bom_pl" in res["por_publico"]


async def test_google_desmarcado_sai(gids):
    ident = {"emailAddress": "velho"}
    store = Store5([], leads=[], ativos={"google_lead_bom_atacado": {diff.ident_hash(ident): ident}})
    g = FakeGoogle()
    await _run_g(store, g=g)
    assert g.removes and g.removes[0][0] == GID_AT and g.removes[0][2] is False
    assert store.removidos[0][0] == "google_lead_bom_atacado"


async def test_google_dry_run_so_valida_e_nao_grava(gids):
    store = Store5([], leads=[lead("a")])
    g = FakeGoogle()
    await _run_g(store, dry_run=True, g=g)
    assert g.ingests and all(vo is True for _, _, vo in g.ingests)
    assert not store.upserts


async def test_so_google_configurado_nao_chama_a_meta_do_lead_bom(gids):
    store = Store5([], leads=[lead("a")])
    m = FakeMeta()
    await _run_g(store, m=m)
    assert not m.adds and not m.checks



# ── Telefone de teste que a Tati subiu ao criar as listas (10/12/2026) ──────
class MetaComSchema(FakeMeta):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.schemas = []

    def remove_users(self, audience_id, idents, **kw):
        self.schemas.append((audience_id, kw.get("schema")))
        return super().remove_users(audience_id, idents, **kw)


def test_o_telefone_de_teste_e_o_que_a_tati_subiu():
    assert lb.TELEFONES_DE_TESTE == ("5534900000000",)
    from app.conversions.hashing import meta_phone_hash
    assert lb._hash_teste("5534900000000") == meta_phone_hash("5534900000000")


async def test_cada_rodada_tira_o_telefone_de_teste_das_listas_da_meta(ids):
    """A Meta não deixa criar lista vazia: a Tati subiu 1 telefone inventado. O job não substitui a
    lista (só acrescenta e tira o que ele mesmo mandou), então tira esse número explicitamente, só
    pela coluna PHONE (a lista dela tem só essa coluna). Tirar um número que já saiu não faz nada."""
    store = Store5([], leads=[lead("a")])
    m = MetaComSchema()
    await _run(store, m=m)
    alvo = [lb._hash_teste("5534900000000")]
    assert (ID_AT, [alvo]) in m.removes and (ID_PL, [alvo]) in m.removes
    assert (ID_AT, ["PHONE"]) in m.schemas and (ID_PL, ["PHONE"]) in m.schemas


async def test_dry_run_nao_tira_o_telefone_de_teste(ids):
    store = Store5([], leads=[lead("a")])
    m = FakeMeta()
    await _run(store, dry_run=True, m=m)
    assert not m.removes


async def test_falha_ao_tirar_o_teste_nao_derruba_o_publico(ids):
    class Falha(FakeMeta):
        def remove_users(self, audience_id, idents, **kw):
            if kw.get("schema") == ["PHONE"]:
                raise RuntimeError("Meta caiu no teste")
            return super().remove_users(audience_id, idents, **kw)
    store = Store5([], leads=[lead("a")])
    res = await _run(store, m=Falha())
    assert res["por_publico"]["meta_lead_bom_atacado"]["erro"] is None


def test_remove_users_aceita_schema(monkeypatch):
    monkeypatch.setenv("META_AUDIENCES_ACCESS_TOKEN", "tok")
    seen = []

    def handler(req):
        seen.append(req)
        return httpx.Response(200, json={"num_received": 1, "num_invalid_entries": 0})

    meta.remove_users("AUD1", [["h"]], schema=["PHONE"], transport=httpx.MockTransport(handler))
    from urllib.parse import parse_qs
    assert json.loads(parse_qs(seen[0].content.decode())["payload"][0]) == {"schema": ["PHONE"], "data": [["h"]]}
