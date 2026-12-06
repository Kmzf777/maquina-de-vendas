"""S3a: migração do funil "João - Degustação", do tipo da venda e do kit pelos ids.

O CI não tem Postgres: aqui fixamos o TEXTO (contratos, chaves, idempotência, reversão). O
comportamento no banco é conferido no ensaio em transação desfeita, com o ok do Rafael.
"""
import re
from pathlib import Path

import pytest

import app.leads.degustacao as dg
import app.leads.reposicao as rep
from app.follow_up import kit as K

RAIZ = Path(__file__).resolve().parents[2]
ARQ = RAIZ / "supabase" / "migrations" / "20261205_s3a_degustacao.sql"
VOLTA = RAIZ / "scripts" / "s3a" / "rollback_20261205_s3a_degustacao.sql"
JOAO = "1c3c78ed-ef47-4dca-9a63-2052f28e8fd6"


def _sem_comentario(texto: str) -> str:
    return "\n".join(l.split("--")[0] for l in texto.splitlines())


@pytest.fixture(scope="module")
def sql():
    return _sem_comentario(ARQ.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def volta():
    return _sem_comentario(VOLTA.read_text(encoding="utf-8"))


def test_uma_transacao_com_trava_curta(sql):
    assert re.search(r"^\s*begin;", sql, re.I | re.M) and re.search(r"^\s*commit;", sql, re.I | re.M)
    assert "lock_timeout" in sql


def test_funil_criado_pelo_id_fixo_e_do_joao(sql):
    assert rep.PIPELINE_DEGUSTACAO in sql
    assert "João - Degustação" in sql
    assert JOAO in sql
    assert re.search(r"insert into public\.pipelines.*?on conflict \(id\) do nothing", sql, re.S | re.I)


def test_seis_etapas_nas_chaves_do_contrato_e_na_ordem(sql):
    achadas = re.findall(r"\(\s*'(\w+)'\s*,\s*'([^']+)'\s*,\s*'#[0-9a-f]{6}'\s*,\s*(\d)\s*,\s*(true|false)\s*\)",
                         sql, re.I)
    assert [(k, int(o)) for k, _r, o, _p in achadas] == list(zip(dg.ETAPAS, range(6)))
    rotulos = {k: r for k, r, _o, _p in achadas}
    assert rotulos["kit_enviado"] == "Kit enviado"
    assert rotulos["em_atencao"] == "Em atenção"
    protegidas = {k for k, _r, _o, p in achadas if p.lower() == "true"}
    assert protegidas == {"fechado_ganho", "fechado_perdido"}


def test_etapas_nao_duplicam_ao_reexecutar(sql):
    assert re.search(r"insert into public\.pipeline_stages.*?where not exists", sql, re.S | re.I)


def test_colunas_do_tipo_da_venda(sql):
    assert re.search(r"add column if not exists tipo text", sql, re.I)
    assert re.search(r"add column if not exists tipo_fonte text", sql, re.I)
    assert re.search(r"tipo in \('kit', 'pedido'\)", sql, re.I)
    assert re.search(r"tipo_fonte in \('itens', 'vendedor'\)", sql, re.I)


def test_a_migracao_original_nasceu_com_quatro_ids_que_seguem_sendo_kit(sql):
    # Arquivo já aplicado em produção (06/12/2026): não se edita. O quinto id (E49) entra pela
    # migração seguinte, 20261206_s3a_kit_quinto_id.sql (ver test_s3a_migracao_kit5.py).
    corpo = sql.split("function public.fn_bling_produto_e_kit")[1].split("$$;")[0]
    originais = {int(n) for n in re.findall(r"\b\d{9,}\b", corpo)}
    assert originais == {16637692216, 16658150270, 16697411791, 16701798396}
    assert originais <= set(K.SKUS_KIT_TODOS)


def test_descricao_nao_decide_mais(sql):
    assert "kit degust" not in sql.lower()
    assert "descricao ilike" not in sql.lower()
    assert sql.count("fn_bling_produto_e_kit(i.bling_product_id)") == 2   # evento e gatilho


def test_gatilho_dos_itens_reage_ao_id_do_produto(sql):
    assert re.search(r"after insert or delete or update of bling_product_id, sale_id\s+on public\.sale_items"
                     r"\s+for each row execute function public\.fn_lead_events_sale_items_kit\(\)",
                     sql, re.I)
    corpo = sql.split("function public.fn_lead_events_sale_items_kit()")[1].split("end $$;")[0]
    assert "exception when others then" in corpo
    assert "raise warning 'fn_lead_events_sale_items_kit: %', sqlerrm" in corpo


def test_tipo_calculado_nao_passa_por_cima_do_vendedor(sql):
    corpo = sql.split("function public.fn_lead_events_sale_items_kit()")[1].split("end $$;")[0]
    assert "update public.sales" in corpo
    assert "tipo_fonte is distinct from 'vendedor'" in corpo
    # venda que ficou sem item (o Bling apaga e regrava) não perde o tipo
    assert re.search(r"if v_tem_item then", corpo)


def test_funcoes_de_gatilho_nao_viram_rpc(sql):
    assert re.search(r"revoke execute on function public\.fn_lead_events_sale_items_kit\(\) "
                     r"from public, anon, authenticated", sql, re.I)


def test_a_migracao_nao_faz_acerto_retroativo(sql):
    fora_de_funcao = re.sub(r"\$\$.*?\$\$", "", sql, flags=re.S)
    assert "update public.sales" not in fora_de_funcao.lower()
    assert "update public.deals" not in fora_de_funcao.lower()
    assert "update public.lead_events" not in fora_de_funcao.lower()


def test_recarrega_o_postgrest():
    assert "notify pgrst, 'reload schema'" in ARQ.read_text(encoding="utf-8").lower()


# ── reversão ─────────────────────────────────────────────────────────────────────────
def test_reversao_devolve_o_kit_pela_descricao_e_tira_as_colunas(volta):
    assert volta.lower().count("descricao ilike '%kit degust%'") == 2
    assert re.search(r"update of descricao\s+on public\.sale_items", volta, re.I)
    assert re.search(r"drop column if exists tipo_fonte", volta, re.I)
    assert re.search(r"drop column if exists tipo\b", volta, re.I)
    assert "drop function if exists public.fn_bling_produto_e_kit" in volta.lower()


def test_reversao_nao_apaga_funil_com_card(volta):
    assert rep.PIPELINE_DEGUSTACAO in volta
    assert re.search(r"raise exception", volta, re.I)
    assert re.search(r"from public\.deals\s+where pipeline_id", volta, re.I)


def test_tudo_fica_do_postgres_mesmo_aplicada_como_supabase_admin(sql, volta):
    # As tabelas e as funções de gatilho são do `postgres` em produção (conferido em 06/12/2026).
    # Aplicada como `supabase_admin` (superusuário), a função nova nasceria dele: a migração e a
    # reversão trocam de papel sozinhas, dentro da transação.
    for texto in (sql, volta):
        assert re.search(r"begin;\s*set local lock_timeout = '5s';\s*set local role postgres;", texto, re.I)
