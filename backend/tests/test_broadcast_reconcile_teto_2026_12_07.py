"""S14 (07/12/2026): `reconcile_broadcast_replies` e o teto de 1.000 linhas do PostgREST.

A busca das respostas era um pedido só por lote de 100 leads, com `.limit(1000)`. Num lote com
leads que conversam muito (mais de 1.000 mensagens na janela), as respostas além da milésima não
voltavam e o `first_replied_at` de quem respondeu por último não era gravado naquele tick.
"""
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

TETO_DO_SERVIDOR = 1000


class _Resposta:
    def __init__(self, data):
        self.data = data


class _Consulta:
    """Dublê do builder do supabase-py: corta em 1.000 linhas, como o PostgREST."""

    def __init__(self, banco, tabela):
        self.banco, self.tabela = banco, tabela
        self.filtros, self.ordem = [], []
        self.de, self.ate, self.limite = 0, None, None
        self.atualizacao = None

    def select(self, *_a, **_k):
        return self

    def update(self, valores):
        self.atualizacao = valores
        return self

    def in_(self, col, itens):
        itens = set(itens)
        self.filtros.append(lambda l: l.get(col) in itens)
        return self

    def eq(self, col, v):
        self.filtros.append(lambda l: l.get(col) == v)
        return self

    def is_(self, col, _v):
        self.filtros.append(lambda l: l.get(col) is None)
        return self

    def gt(self, col, v):
        self.filtros.append(lambda l: l.get(col) is not None and l[col] > v)
        return self

    def gte(self, col, v):
        self.filtros.append(lambda l: l.get(col) is not None and l[col] >= v)
        return self

    def lte(self, col, v):
        self.filtros.append(lambda l: l.get(col) is not None and l[col] <= v)
        return self

    def order(self, col, **_k):
        self.ordem.append(col)
        return self

    def limit(self, n):
        self.limite = n
        return self

    def range(self, de, ate):
        self.de, self.ate = de, ate
        return self

    def execute(self):
        linhas = [l for l in self.banco.tabelas[self.tabela] if all(f(l) for f in self.filtros)]
        if self.atualizacao is not None:
            for l in linhas:
                l.update(self.atualizacao)
            self.banco.atualizadas.extend(l["id"] for l in linhas)
            return _Resposta(linhas)
        if self.de > 0:
            assert self.ordem, "página sem .order() não é estável"
        linhas.sort(key=lambda l: tuple(l[c] for c in self.ordem))
        quantas = TETO_DO_SERVIDOR if self.ate is None else self.ate - self.de + 1
        if self.limite is not None:
            quantas = min(quantas, self.limite)
        self.banco.pedidos.append((self.tabela, self.de, tuple(self.ordem)))
        return _Resposta(linhas[self.de : self.de + min(quantas, TETO_DO_SERVIDOR)])


class _Banco:
    def __init__(self, **tabelas):
        self.tabelas, self.pedidos, self.atualizadas = tabelas, [], []

    def table(self, nome):
        return _Consulta(self, nome)


def _cenario():
    """100 pendentes num lote só: 99 que conversam muito (11 mensagens cada, 1.089 no total,
    todas ANTES da resposta do último) e 1 que respondeu uma vez, por último."""
    agora = datetime.now(timezone.utc)
    broadcast_leads, messages = [], []
    for i in range(99):
        enviado = agora - timedelta(hours=40)
        broadcast_leads.append(
            {"id": f"bl-{i:03d}", "lead_id": f"lead-{i:03d}", "status": "delivered",
             "first_replied_at": None, "sent_at": enviado.isoformat()}
        )
        for m in range(11):
            messages.append(
                {"id": f"m-{i:03d}-{m:02d}", "lead_id": f"lead-{i:03d}", "role": "user",
                 "created_at": (enviado + timedelta(minutes=10 + m, seconds=i)).isoformat()}
            )
    quieto_enviado = agora - timedelta(hours=10)
    broadcast_leads.append(
        {"id": "bl-quieto", "lead_id": "lead-quieto", "status": "delivered",
         "first_replied_at": None, "sent_at": quieto_enviado.isoformat()}
    )
    resposta = (quieto_enviado + timedelta(hours=5)).isoformat()
    messages.append({"id": "m-quieto", "lead_id": "lead-quieto", "role": "user", "created_at": resposta})
    return _Banco(broadcast_leads=broadcast_leads, messages=messages), resposta


def test_resposta_alem_da_milesima_mensagem_do_lote_marca_first_replied_at():
    banco, resposta = _cenario()
    assert len(banco.tabelas["messages"]) == 1090

    with patch("app.broadcast.worker.get_supabase", return_value=banco):
        from app.broadcast.worker import reconcile_broadcast_replies
        reconcile_broadcast_replies()

    quieto = next(bl for bl in banco.tabelas["broadcast_leads"] if bl["id"] == "bl-quieto")
    assert quieto["first_replied_at"] == resposta
    assert all(bl["first_replied_at"] for bl in banco.tabelas["broadcast_leads"])


def test_paginas_das_respostas_tem_ordem_estavel_com_desempate_por_id():
    banco, _ = _cenario()

    with patch("app.broadcast.worker.get_supabase", return_value=banco):
        from app.broadcast.worker import reconcile_broadcast_replies
        reconcile_broadcast_replies()

    de_mensagens = [p for p in banco.pedidos if p[0] == "messages"]
    assert [p[1] for p in de_mensagens] == [0, 1000]
    assert all(p[2] == ("created_at", "id") for p in de_mensagens)


def test_cada_lead_recebe_a_primeira_resposta_da_propria_janela():
    banco, _ = _cenario()

    with patch("app.broadcast.worker.get_supabase", return_value=banco):
        from app.broadcast.worker import reconcile_broadcast_replies
        reconcile_broadcast_replies()

    for bl in banco.tabelas["broadcast_leads"]:
        primeiras = sorted(m["created_at"] for m in banco.tabelas["messages"] if m["lead_id"] == bl["lead_id"])
        assert bl["first_replied_at"] == primeiras[0]
