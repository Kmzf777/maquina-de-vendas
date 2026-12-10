"""S3a, decisão E49 do Rafael (06/12/2026): "Kit degustação personalizado" (16719862354, conta
`secundaria`) passa a ser kit. São cinco ids. A função do banco `fn_bling_produto_e_kit` tem de ter
os MESMOS ids de `app/follow_up/kit.py`: é ela que grava `sales.tipo` e o `kit` do histórico.

Só texto (o CI não tem Postgres). O comportamento é conferido no ensaio em transação desfeita.
"""
import re
from pathlib import Path

import pytest

import app.leads.degustacao as dg
from app.follow_up import kit as K

RAIZ = Path(__file__).resolve().parents[2]
ARQ = RAIZ / "supabase" / "migrations" / "20261206_s3a_kit_quinto_id.sql"
VOLTA = RAIZ / "scripts" / "s3a" / "rollback_20261206_s3a_kit_quinto_id.sql"
QUINTO = 16719862354
QUATRO = {16637692216, 16658150270, 16697411791, 16701798396}


def _sem_comentario(texto: str) -> str:
    return "\n".join(l.split("--")[0] for l in texto.splitlines())


def _ids(texto: str) -> set[int]:
    corpo = texto.split("function public.fn_bling_produto_e_kit")[1].split("$$;")[0]
    return {int(n) for n in re.findall(r"\b\d{9,}\b", corpo)}


@pytest.fixture(scope="module")
def sql():
    return _sem_comentario(ARQ.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def volta():
    return _sem_comentario(VOLTA.read_text(encoding="utf-8"))


def test_o_codigo_tem_cinco_ids_e_o_quinto_e_da_conta_secundaria():
    assert set(K.SKUS_KIT_TODOS) == QUATRO | {QUINTO}
    assert QUINTO in K.SKUS_KIT["secundaria"]


def test_a_funcao_do_banco_tem_os_mesmos_ids_do_codigo(sql):
    assert _ids(sql) == set(K.SKUS_KIT_TODOS)


def test_o_tipo_calculado_no_codigo_acompanha():
    assert dg.tipo_da_venda([{"bling_product_id": QUINTO}]) == "kit"
    assert dg.tipo_da_venda([{"bling_product_id": 16536419853}]) == "pedido"   # kit antigo: fora


def test_uma_transacao_no_papel_postgres_e_so_a_funcao(sql):
    assert re.search(r"begin;\s*set local lock_timeout = '5s';\s*set local role postgres;", sql, re.I)
    assert re.search(r"^\s*commit;", sql, re.I | re.M)
    assert sql.lower().count("create or replace function") == 1
    # Não classifica venda antiga nem move card: isso é acerto à parte, com simulação e ok.
    for proibido in ("update ", "insert ", "delete ", "alter table", "drop "):
        assert proibido not in sql.lower()


def test_assinatura_e_imutabilidade_nao_mudam(sql):
    assert re.search(r"function public\.fn_bling_produto_e_kit\(p_id bigint\)\s+returns boolean language sql immutable", sql, re.I)
    assert "coalesce(p_id in (" in sql


def test_reversao_volta_aos_quatro_ids(volta):
    assert _ids(volta) == QUATRO
    assert re.search(r"begin;\s*set local lock_timeout = '5s';\s*set local role postgres;", volta, re.I)
