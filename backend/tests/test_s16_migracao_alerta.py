"""Migração do alerta de ciclo (S16): card "aberto" é decidido pela ETAPA, nunca por closed_at.

Achado da S19 (08/12/2026): o PATCH do Kanban não limpa `deals.closed_at` quando o card volta
para uma etapa aberta. Hoje 14 cards de Reposição estão em "Cliente Ativo" ou "Já chamado" com
`closed_at` preenchido. Ler "aberto" por `closed_at is null` tira o card desses clientes do alerta
(sem selo, e sem o card para a fatia "Em atenção"). O teste lê o SQL da função, que não tem como
rodar aqui sem banco; o ensaio em produção (transação desfeita) confere o efeito.
"""
from pathlib import Path
import re

MIGRACAO = Path(__file__).resolve().parents[2] / "supabase" / "migrations" / "20261208_s16_alerta_de_ciclo.sql"


def _corpo_da_funcao() -> str:
    sql = MIGRACAO.read_text(encoding="utf-8")
    inicio = sql.index("create or replace function public.alerta_de_ciclo_fatos()")
    fim = sql.index("$$;", inicio)
    # Sem comentários: a explicação pode citar closed_at; o código, não.
    return re.sub(r"--[^\n]*", "", sql[inicio:fim])


def test_funcao_nao_decide_aberto_por_closed_at():
    assert "closed_at" not in _corpo_da_funcao()


def test_card_aberto_e_o_que_nao_esta_em_etapa_fechada():
    corpo = _corpo_da_funcao()
    assert "pipeline_stages" in corpo
    assert re.search(r"not in \('fechado_ganho',\s*'fechado_perdido'\)", corpo)


def test_blacklist_tambem_pela_etapa():
    corpo = _corpo_da_funcao()
    trecho = corpo[corpo.index("'Blacklist'") - 400: corpo.index("'Blacklist'") + 200]
    assert "pipeline_stages" in trecho or "ps." in trecho
