"""Migration 20261201_f8_painel (frente F8) contra um Postgres DE VERDADE.

Cobre: `fn_lead_b2b` lendo o ramo clicado; `dashboard_kpis` (tempo corrido, % sem contato em
24 h, conversas dos botões, qualificado pela política, pediu humano); `dashboard_funnel_conversion`
(comprou = venda real) e `analytics.vw_funil_mes` (colunas novas).

O CI não tem Postgres: sem `F8_PSQL` os testes pulam. Banco descartável com o schema de produção
+ a migration (como montar: scripts/f8/LEIA-ME.md):

    F8_PSQL='ssh -i ~/.ssh/agente_crm -o BatchMode=yes root@173.249.15.11 \\
      docker exec -i crm-scratch-pg-7b143561 psql -U postgres -h localhost -d f8' \\
      python backend/tests/test_f8_painel_pg.py

Só stdlib; pytest é opcional. Cada cenário roda em BEGIN … ROLLBACK, com datas de 2019 (antes de
qualquer dado real: as mensagens começam em 2026) e ids com prefixo f8f8f8f8-.
"""
from __future__ import annotations

import os
import shlex
import subprocess
import sys

try:
    import pytest
except ImportError:  # host sem pytest: o runner do __main__ cuida
    pytest = None

PSQL = os.environ.get("F8_PSQL", "")

L1 = "f8f8f8f8-0000-0000-0000-000000000001"
L2 = "f8f8f8f8-0000-0000-0000-000000000002"
L3 = "f8f8f8f8-0000-0000-0000-000000000003"
C1 = "f8f8f8f8-0000-0000-0000-0000000000c1"
C2 = "f8f8f8f8-0000-0000-0000-0000000000c2"
C3 = "f8f8f8f8-0000-0000-0000-0000000000c3"
MARCADOR = "[encaminhar_humano] Lead encaminhado ao vendedor João (atacado)"
KPIS = "public.dashboard_kpis('2019-06-01', '2019-07-01')"
FUNIL = "public.dashboard_funnel_conversion('2019-06-01', '2019-07-01')"


def _precisa_pg(fn):
    if pytest is None:
        return fn
    return pytest.mark.skipif(not PSQL, reason="sem F8_PSQL (Postgres descartável)")(fn)


def _psql(sql: str) -> str:
    r = subprocess.run(
        shlex.split(PSQL) + ["-X", "-q", "-A", "-t", "-v", "ON_ERROR_STOP=1"],
        input=sql, text=True, capture_output=True, encoding="utf-8",
    )
    if r.returncode != 0:
        raise AssertionError(r.stderr.strip() or r.stdout.strip())
    return r.stdout


def _cenario(corpo: str) -> str:
    """Três leads, uma conversa cada, a 1ª entrada de cada um em 10/06/2019. Desfaz tudo."""
    leads = "".join(
        # created_at em 2019: o gatilho de vendas marca "já era cliente" quem comprou antes de
        # ser criado, e isso tiraria o lead da coorte de marketing.
        f"insert into public.leads (id, phone, name, created_at) values ('{lid}', '55997000{i:05d}', "
        f"'Teste F8 {i}', '2019-06-10 08:00-03');\n"
        f"insert into public.conversations (id, lead_id) values ('{cid}', '{lid}');\n"
        for i, (lid, cid) in enumerate(((L1, C1), (L2, C2), (L3, C3)), start=1))
    ids = f"('{L1}','{L2}','{L3}')"
    return _psql(f"""
begin;
{leads}
-- o gatilho de leads pode ter lançado a entrada com now(): troca por uma data conhecida
delete from public.lead_events where lead_id in {ids} and event_type = 'entrada';
insert into public.lead_events (lead_id, event_type, source, occurred_at)
  select id, 'entrada', 'ctwa', '2019-06-10 09:00-03' from public.leads where id in {ids};
{corpo}
rollback;
""")


def _msg(lead: str, conv: str, role: str, sent_by: str | None, ts: str, conteudo: str = "oi") -> str:
    sb = "null" if sent_by is None else f"'{sent_by}'"
    c = conteudo.replace("'", "''")
    return (f"insert into public.messages (lead_id, conversation_id, role, content, sent_by, created_at)"
            f" values ('{lead}', '{conv}', '{role}', '{c}', {sb}, '{ts}');\n")


def _repasse(lead: str, conv: str, ts: str) -> str:
    return _msg(lead, conv, "system", "agent", ts, MARCADOR)


def _evento(lead: str, tipo: str, ts: str, metadata: str = "{}") -> str:
    return (f"insert into public.lead_events (lead_id, event_type, source, occurred_at, metadata)"
            f" values ('{lead}', '{tipo}', 'button_flow', '{ts}', '{metadata}'::jsonb);\n")


def _venda(lead: str, ts: str, valor: float, status: str = "registrada") -> str:
    return (f"insert into public.sales (lead_id, product, value, sold_at, status, origin)"
            f" values ('{lead}', 'Teste F8', {valor}, '{ts}', '{status}', 'bling');\n")


# ── 1. B2B pelo ramo clicado ─────────────────────────────────────────────────────────
@_precisa_pg
def test_b2b_le_o_ramo_clicado_quando_nao_ha_segmento():
    _cenario(f"""
update public.conversations set flow_state = '{{"flow":"valeria_botoes_v1","ramo":"private_label"}}' where id = '{C1}';
update public.conversations set flow_state = '{{"flow":"valeria_botoes_v1","ramo":"consumo"}}' where id = '{C2}';
update public.conversations set flow_state = '{{"flow":"valeria_botoes_v1"}}' where id = '{C3}';
do $$ begin
  assert public.fn_lead_b2b('{L1}'), 'ramo private_label deveria ser B2B';
  assert not public.fn_lead_b2b('{L2}'), 'ramo consumo não é B2B';
  assert not public.fn_lead_b2b('{L3}'), 'sem ramo e sem segmento não é B2B';
end $$;
""")


@_precisa_pg
def test_segmento_gravado_manda_no_ramo():
    """Lead que tocou em atacado e depois foi classificado como consumo NÃO é B2B."""
    _cenario(f"""
update public.conversations set flow_state = '{{"ramo":"atacado"}}' where id = '{C1}';
update public.leads set segmento = 'consumo' where id = '{L1}';
update public.leads set segmento = 'atacado' where id = '{L2}';
do $$ begin
  assert not public.fn_lead_b2b('{L1}'), 'segmento consumo deveria vencer o ramo';
  assert public.fn_lead_b2b('{L2}'), 'segmento atacado é B2B';
end $$;
""")


# ── 2. SLA em tempo corrido e % sem contato em 24 h ──────────────────────────────────
@_precisa_pg
def test_sla_corrido_conta_a_noite_e_o_fim_de_semana():
    """Repasse sexta 16h05, resposta segunda 10h10: no relógio do lead são 66 h 05 min."""
    out = _cenario(
        _repasse(L1, C1, "2019-06-14 16:05-03")                       # sexta
        + _msg(L1, C1, "assistant", "seller", "2019-06-17 10:10-03")  # segunda
        + _repasse(L2, C2, "2019-06-11 10:00-03")
        + _msg(L2, C2, "assistant", "seller", "2019-06-11 10:30-03")  # 30 min
        + _repasse(L3, C3, "2019-06-12 10:00-03")                     # ninguém respondeu
        + f"""
select 'r=' || handoffs || '|med=' || sla_corrido_median_minutes || '|n=' || sla_corrido_samples
       || '|base=' || handoffs_24h_base || '|sem=' || handoffs_sem_contato_24h
  from {KPIS};
""")
    linha = [x for x in out.splitlines() if x.startswith("r=")][-1]
    # mediana de {30, 3965} = 1997,5; base de 24 h = 3; sem contato em 24 h = L1 (66 h) e L3 (nunca)
    assert linha == "r=3|med=1997.5|n=2|base=3|sem=2", linha


@_precisa_pg
def test_colunas_antigas_de_kpis_continuam_na_mesma_ordem():
    out = _psql("""
select string_agg(p.name, ',' order by p.ord)
  from pg_proc f, lateral unnest(f.proargnames, f.proargmodes) with ordinality as p(name, mode, ord)
 where f.oid = 'public.dashboard_kpis(date,date,text)'::regprocedure and p.mode = 't';
""").strip()
    antigas = ("leads_new,leads_prev,active_with_ai,active_awaiting_lead,conversations_attended,"
               "handoffs,qualification_rate,sla_median_minutes,sla_p95_minutes,sla_samples,"
               "cost_per_handoff_usd,cost_per_atendimento_usd,contacts_new")
    assert out.startswith(antigas + ","), out


# ── 3. Conversas atendidas contam os botões ─────────────────────────────────────────
@_precisa_pg
def test_conversa_atendida_pelos_botoes_conta():
    out = _cenario(
        _msg(L1, C1, "user", None, "2019-06-11 10:00-03")
        + _msg(L1, C1, "assistant", "valeria_botoes", "2019-06-11 10:01-03")
        + _msg(L2, C2, "user", None, "2019-06-11 10:00-03")
        + _msg(L2, C2, "assistant", "agent", "2019-06-11 10:01-03")
        + _msg(L3, C3, "user", None, "2019-06-11 10:00-03")           # ninguém respondeu
        + f"select 'a=' || conversations_attended || '|l=' || attended_leads from {KPIS};\n")
    assert "a=2|l=2" in out, out


# ── 4. Três estados: repassado, qualificado (política), comprou; pediu humano à parte ─
@_precisa_pg
def test_tres_estados_e_pediu_humano():
    out = _cenario(
        "".join(_msg(l, c, "user", None, "2019-06-11 09:00-03")
                + _msg(l, c, "assistant", "valeria_botoes", "2019-06-11 09:01-03")
                for l, c in ((L1, C1), (L2, C2), (L3, C3)))
        # L1: qualificado pela política e repassado
        # (o evento `qualificado` antigo só existe para o L2: a taxa de repasse NÃO depende
        #  dele, conta os 2 repasses de verdade sobre os 3 atendidos)
        + _repasse(L1, C1, "2019-06-11 09:31-03")
        + _evento(L1, "repasse", "2019-06-11 09:31-03", '{"pediu_humano":false,"qualificado_regra":true}')
        # L2: só pediu humano (o "qualificado" antigo, por repasse, não conta como política)
        + _evento(L2, "qualificado", "2019-06-11 09:30-03", '{"criterio":"repasse"}')
        + _repasse(L2, C2, "2019-06-11 09:31-03")
        + _evento(L2, "repasse", "2019-06-11 09:31-03", '{"pediu_humano":true,"qualificado_regra":false}')
        # L3: repasse antigo ou da IA, sem a chave (NULL): não é qualificado nem "pediu humano"
        + _evento(L3, "repasse", "2019-06-11 09:40-03", '{"motivo":"antigo"}')
        + f"""
select 'k=' || handoffs || '|q=' || qualified_politica || '|ph=' || handoffs_pediu_humano
       || '|taxa_repasse=' || qualification_rate from {KPIS};
select 'f=' || leads_total || '|rep=' || with_handoff || '|q=' || qualified_politica
       || '|ph=' || pediu_humano from {FUNIL};
""")
    assert "k=2|q=1|ph=1|taxa_repasse=0.6667" in out, out
    assert "f=3|rep=2|q=1|ph=1" in out, out


# ── 5. "Comprou" é venda real, não a coluna do Kanban ───────────────────────────────
@_precisa_pg
def test_comprou_vem_da_venda_e_ignora_cancelada_e_venda_anterior_a_entrada():
    out = _cenario(
        _venda(L1, "2019-06-20 12:00-03", 1500)                 # conta
        + _venda(L1, "2019-08-01 12:00-03", 500)                # mesma coorte, mês seguinte: conta
        + _venda(L2, "2019-06-20 12:00-03", 900, "cancelada")   # não conta
        + _venda(L3, "2019-06-10 08:30-03", 700)                # antes da 1ª entrada (9h): não conta
        + f"select 'won=' || won || '|bought=' || bought || '|valor=' || bought_value from {FUNIL};\n")
    assert "won=0|bought=1|valor=2000" in out, out


# ── 6. vw_funil_mes: colunas novas, e as antigas no lugar ───────────────────────────
@_precisa_pg
def test_vw_funil_mes_tem_as_colunas_novas_no_fim():
    out = _psql("""
select string_agg(column_name, ',' order by ordinal_position)
  from information_schema.columns where table_schema = 'analytics' and table_name = 'vw_funil_mes';
""").strip()
    assert out == ("mes,b2b,leads_marketing,qualificados,repassados,com_venda,com_venda_qualquer,receita,"
                   "taxa_qualificacao_pct,taxa_repasse_pct,taxa_venda_sobre_repasse_pct,"
                   "taxa_venda_sobre_lead_pct,qualificados_politica,pediram_humano"), out


@_precisa_pg
def test_vw_funil_mes_conta_politica_e_pediu_humano_sem_duplicar_lead():
    out = _cenario(
        f"update public.conversations set flow_state = '{{\"ramo\":\"atacado\"}}' where id in ('{C1}','{C2}');\n"
        + _evento(L1, "repasse", "2019-06-11 09:31-03", '{"pediu_humano":true,"qualificado_regra":true}')
        + _evento(L1, "repasse", "2019-06-12 09:31-03", '{"pediu_humano":true}')   # 2º repasse
        + _evento(L2, "repasse", "2019-06-11 09:31-03", '{"pediu_humano":true}')
        + """
select 'b2b=' || b2b || '|n=' || leads_marketing || '|q=' || qualificados_politica || '|ph=' || pediram_humano
  from analytics.vw_funil_mes where mes = '2019-06-01' order by b2b;
""")
    linhas = [x for x in out.splitlines() if x.startswith("b2b=")]
    assert "b2b=true|n=2|q=1|ph=2" in linhas, linhas
    assert "b2b=false|n=1|q=0|ph=0" in linhas, linhas


# ── 7. Donos: aplicada como supabase_admin, nada muda de dono ───────────────────────
@_precisa_pg
def test_aplicada_como_supabase_admin_as_funcoes_continuam_do_postgres():
    """Em produção as views `analytics.*` são de `supabase_admin` e `CREATE OR REPLACE VIEW` exige o
    dono: a migration tem de ser aplicada como `supabase_admin` (`psql -U supabase_admin`), igual à
    20261022e. Só que as três funções são do `postgres`, e `dashboard_kpis` e
    `dashboard_funnel_conversion` são SECURITY DEFINER: recriadas pelo `supabase_admin` passariam a
    rodar como superusuário. A migration troca de papel para criá-las.

    Pré-condição: a migration foi aplicada neste banco com `-U supabase_admin`
    (scripts/f8/LEIA-ME.md)."""
    out = _psql("""
select string_agg(p.proname || '=' || pg_get_userbyid(p.proowner), ',' order by p.proname)
  from pg_proc p join pg_namespace n on n.oid = p.pronamespace
 where n.nspname = 'public'
   and p.proname in ('dashboard_kpis', 'dashboard_funnel_conversion', 'fn_lead_b2b');
""").strip()
    assert out == ("dashboard_funnel_conversion=postgres,dashboard_kpis=postgres,"
                   "fn_lead_b2b=postgres"), out


if __name__ == "__main__":
    if not PSQL:
        print("defina F8_PSQL (ver scripts/f8/LEIA-ME.md)")
        sys.exit(2)
    falhas = 0
    for nome, fn in sorted((n, f) for n, f in list(globals().items())
                           if n.startswith("test_") and callable(f)):
        try:
            fn()
            print(f"ok     {nome}")
        except Exception as exc:  # noqa: BLE001 — runner mínimo
            falhas += 1
            print(f"FALHOU {nome}: {exc}")
    sys.exit(1 if falhas else 0)
