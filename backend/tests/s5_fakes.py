"""Supabase de mentira, em memória, para os testes da S5 ("lead bom" e segmento manual).

Só o que os serviços da S5 usam: select/eq/is_/in_/order/limit, update e insert. `falhar_em`
faz a tabela estourar (simula coluna que ainda não existe: migração pendente)."""
from __future__ import annotations

import copy
from typing import Any


class _Res:
    def __init__(self, data: list[dict[str, Any]]):
        self.data = data


class _Query:
    def __init__(self, fake: "FakeSupabase", tabela: str):
        self.fake, self.tabela = fake, tabela
        self.filtros: list = []
        self.op = "select"
        self.payload: Any = None
        self._limit: int | None = None
        self._order: tuple[str, bool] | None = None

    def select(self, *_a, **_k):
        return self

    def update(self, payload):
        self.op, self.payload = "update", payload
        return self

    def insert(self, payload):
        self.op, self.payload = "insert", payload
        return self

    def eq(self, col, val):
        self.filtros.append(lambda r: r.get(col) == val)
        return self

    def in_(self, col, vals):
        vals = list(vals)
        self.filtros.append(lambda r: r.get(col) in vals)
        return self

    def is_(self, col, val):
        assert val == "null"
        self.filtros.append(lambda r: r.get(col) is None)
        return self

    def order(self, col, desc=False):
        self._order = (col, desc)
        return self

    def limit(self, n):
        self._limit = n
        return self

    def execute(self):
        if self.tabela in self.fake.falhar_em:
            raise RuntimeError(f"column of {self.tabela} does not exist")
        linhas = self.fake.tabelas.setdefault(self.tabela, [])
        if self.op == "insert":
            novos = self.payload if isinstance(self.payload, list) else [self.payload]
            novos = [copy.deepcopy(n) for n in novos]
            linhas.extend(novos)
            return _Res(copy.deepcopy(novos))
        achados = [r for r in linhas if all(f(r) for f in self.filtros)]
        if self.op == "update":
            for r in achados:
                r.update(copy.deepcopy(self.payload))
            self.fake.updates.append((self.tabela, copy.deepcopy(self.payload), [r.get("id") for r in achados]))
            return _Res(copy.deepcopy(achados))
        if self._order:
            col, desc = self._order
            achados = sorted(achados, key=lambda r: str(r.get(col) or ""), reverse=desc)
        if self._limit is not None:
            achados = achados[: self._limit]
        return _Res(copy.deepcopy(achados))


class FakeSupabase:
    def __init__(self, **tabelas: list[dict[str, Any]]):
        self.tabelas: dict[str, list[dict[str, Any]]] = {k: copy.deepcopy(v) for k, v in tabelas.items()}
        self.updates: list[tuple[str, dict, list]] = []
        self.falhar_em: set[str] = set()

    def table(self, nome: str) -> _Query:
        return _Query(self, nome)

    def linha(self, tabela: str, id_: str) -> dict[str, Any]:
        return next(r for r in self.tabelas[tabela] if r.get("id") == id_)

    def eventos(self, tipo: str) -> list[dict[str, Any]]:
        return [e for e in self.tabelas.get("lead_events", []) if e.get("event_type") == tipo]


# Funis e etapas como em produção (consulta de 05/12/2026), com ids curtos.
P_JOAO_AT, P_JOAO_PL = "p-joao-at", "p-joao-pl"
P_REP_AT, P_REP_PL = "p-rep-at", "p-rep-pl"
P_DEGUST, P_VAL_AT, P_ARTHUR = "p-degust", "p-val-at", "p-arthur"

PIPELINES = [
    {"id": P_JOAO_AT, "name": "João - Atacado"},
    {"id": P_JOAO_PL, "name": "João - Private Label"},
    {"id": P_REP_AT, "name": "João - Reposição Atacado"},
    {"id": P_REP_PL, "name": "João - Reposição Private Label"},
    {"id": P_DEGUST, "name": "João - Degustação"},
    {"id": P_VAL_AT, "name": "Valeria - Atacado"},
    {"id": P_ARTHUR, "name": "Arthur - Exportação"},
]

_CHAVES = {
    P_JOAO_AT: ["novo", "respondeu", "em_atencao", "proposta_enviada", "fechado_ganho", "fechado_perdido"],
    P_JOAO_PL: ["novo", "respondeu", "em_atencao", "proposta_enviada", "fechado_ganho", "fechado_perdido"],
    P_REP_AT: ["novo", "chamado_reposicao", "em_atencao", "proposta_enviada", "fechado_ganho", "fechado_perdido"],
    P_REP_PL: ["novo", "chamado_reposicao", "em_atencao", "proposta_enviada", "fechado_ganho", "fechado_perdido"],
    P_DEGUST: ["kit_enviado", "respondeu", "proposta_enviada", "fechado_ganho", "fechado_perdido"],
    P_VAL_AT: ["entrada", "qualificando", "fechado_perdido"],
    P_ARTHUR: ["novo", "respondeu", "fechado_ganho", "fechado_perdido"],
}


def etapa_id(pipeline_id: str, chave: str) -> str:
    return f"{pipeline_id}:{chave}"


STAGES = [
    {"id": etapa_id(p, k), "pipeline_id": p, "key": k, "order_index": i, "is_protected": k.startswith("fechado_")}
    for p, chaves in _CHAVES.items() for i, k in enumerate(chaves)
]


def card(id_: str, pipeline_id: str, chave: str, *, lead_id: str = "lead-1", fechado: bool = False,
         category: str | None = None) -> dict[str, Any]:
    return {"id": id_, "lead_id": lead_id, "pipeline_id": pipeline_id, "stage_id": etapa_id(pipeline_id, chave),
            "category": category, "closed_at": "2026-12-01T12:00:00+00:00" if fechado else None,
            "created_at": f"2026-11-0{len(id_) % 9 + 1}T12:00:00+00:00"}


def banco(lead: dict[str, Any] | None = None, cards: list[dict[str, Any]] | None = None) -> FakeSupabase:
    lead = {"id": "lead-1", "segmento": None, "stage": "qualificando", **(lead or {})}
    return FakeSupabase(leads=[lead], deals=cards or [], pipelines=PIPELINES, pipeline_stages=STAGES,
                        lead_events=[])
