"""H93 ("18 A", 09/12/2026): mensagem do vendedor que a Meta NÃO entregou não conta como contato.

No alerta de ciclo, `ultimo_contato_em` lia toda mensagem `sent_by = 'seller'`; uma falhada adiava
o alerta. A correção vem numa migração NOVA (a 20261208 já está aplicada): só conta a mensagem com
delivery_status diferente de 'failed' e 'undelivered', e o nulo (mensagens antigas) continua valendo.
"""
from pathlib import Path
import re

RAIZ = Path(__file__).resolve().parents[2]
NOVA = RAIZ / "supabase" / "migrations" / "20261210_s16_alerta_contato_entregue.sql"
VOLTA = RAIZ / "scripts" / "s16" / "rollback_20261210_s16_alerta_contato_entregue.sql"


def _corpo(caminho: Path) -> str:
    sql = caminho.read_text(encoding="utf-8")
    inicio = sql.index("create or replace function public.alerta_de_ciclo_fatos()")
    return re.sub(r"--[^\n]*", "", sql[inicio:sql.index("$$;", inicio)])


def test_mensagem_falhada_nao_conta_e_nulo_conta():
    corpo = _corpo(NOVA)
    trecho = corpo[corpo.index("sent_by = 'seller'"):][:250]
    assert re.search(r"m\.delivery_status is distinct from 'failed'", trecho)
    assert re.search(r"m\.delivery_status is distinct from 'undelivered'", trecho)


def test_resto_da_funcao_igual_a_aplicada():
    """Só a linha da mensagem muda: o resto é cópia da função em produção (20261208)."""
    antiga = _corpo(RAIZ / "supabase" / "migrations" / "20261208_s16_alerta_de_ciclo.sql")
    nova = _corpo(NOVA)
    filtro = re.compile(r"\s+and m\.delivery_status is distinct from 'failed'\s+and m\.delivery_status is distinct from 'undelivered'")
    assert " ".join(filtro.sub("", nova).split()) == " ".join(antiga.split())


def test_volta_recria_a_funcao_anterior():
    volta = VOLTA.read_text(encoding="utf-8")
    assert "create or replace function public.alerta_de_ciclo_fatos()" in volta
    assert "delivery_status" not in re.sub(r"--[^\n]*", "", volta)
