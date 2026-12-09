"""H95 (Rafael, 09/12/2026, "25 A"): a trava de card duplicado (`get_open_deal`) olha a etapa.

Defeito (levantamento S19, 08/12/2026): card arrastado de Ganho/Perdido de volta a uma etapa
aberta guardava o `closed_at` antigo. `get_open_deal` procurava só `closed_at is null`, não via
esse card e `create_deal` abria outro por cima (ex.: 3 cards na Reposição Atacado de um lead,
um deles com `closed_at` de 26/06). Regra nova: sem card com `closed_at` vazio, vale o card com
`closed_at` preenchido cuja ETAPA é aberta. Card em etapa fechada continua fechado.
"""
from unittest.mock import patch


class _Resp:
    def __init__(self, data):
        self.data = data


class _Not:
    def __init__(self, q):
        self.q = q

    def is_(self, key, value):
        self.q.filters[("not_is", key)] = value
        return self.q


class _Query:
    def __init__(self, table, fake):
        self.table, self.fake, self.filters = table, fake, {}

    def select(self, *a, **k):
        return self

    def eq(self, k, v):
        self.filters[k] = v
        return self

    def is_(self, k, v):
        self.filters[("is", k)] = v
        return self

    @property
    def not_(self):
        return _Not(self)

    def in_(self, k, v):
        self.filters[("in", k)] = list(v)
        return self

    def order(self, *a, **k):
        return self

    def limit(self, n):
        return self

    def execute(self):
        return _Resp(self.fake.resolve(self.table, self.filters))


class Fake:
    def __init__(self, deals, keys):
        self.deals, self.keys = deals, keys

    def table(self, name):
        return _Query(name, self)

    def resolve(self, table, f):
        if table == "deals":
            linhas = [d for d in self.deals if d["lead_id"] == f.get("lead_id")]
            if "pipeline_id" in f:
                linhas = [d for d in linhas if d["pipeline_id"] == f["pipeline_id"]]
            if ("is", "closed_at") in f:
                linhas = [d for d in linhas if d["closed_at"] is None]
            if ("not_is", "closed_at") in f:
                linhas = [d for d in linhas if d["closed_at"] is not None]
            return sorted(linhas, key=lambda d: d["created_at"], reverse=True)
        if table == "pipeline_stages":
            ids = f.get(("in", "id"), [])
            return [{"id": i, "key": self.keys[i]} for i in ids if i in self.keys]
        return []


KEYS = {"s-ativo": "novo", "s-ganho": "fechado_ganho", "s-perdido": "perdido",
        "s-encerrado": "encerrado"}


def deal(id_, stage, closed=None, criado="2026-11-01", pipe="P1"):
    return {"id": id_, "lead_id": "L1", "pipeline_id": pipe, "stage_id": stage,
            "closed_at": closed, "created_at": criado, "title": "t", "category": None}


def _abrir(deals, **kw):
    from app.leads.service import get_open_deal
    with patch("app.leads.service.get_supabase", return_value=Fake(deals, KEYS)):
        return get_open_deal("L1", **kw)


def test_card_reaberto_com_closed_at_velho_em_etapa_aberta_e_visto():
    r = _abrir([deal("D1", "s-ativo", closed="2026-06-26T10:00:00+00:00")])
    assert r and r["id"] == "D1"


def test_card_com_closed_at_em_etapa_fechada_continua_fechado():
    for st in ("s-ganho", "s-perdido", "s-encerrado"):
        assert _abrir([deal("D1", st, closed="2026-06-26T10:00:00+00:00")]) is None


def test_card_sem_closed_at_continua_ganhando():
    r = _abrir([deal("VELHO", "s-ativo", closed="2026-06-26T10:00:00+00:00", criado="2026-12-01"),
                deal("ABERTO", "s-ativo", criado="2026-10-01")])
    assert r["id"] == "ABERTO"


def test_respeita_o_funil_pedido():
    r = _abrir([deal("D1", "s-ativo", closed="2026-06-26T10:00:00+00:00", pipe="P2")],
               pipeline_id="P1")
    assert r is None


def test_falha_na_segunda_consulta_nao_derruba():
    from app.leads.service import get_open_deal

    class Quebra(Fake):
        def resolve(self, table, f):
            if ("not_is", "closed_at") in f:
                raise RuntimeError("banco fora")
            return super().resolve(table, f)

    with patch("app.leads.service.get_supabase", return_value=Quebra([], KEYS)):
        assert get_open_deal("L1") is None
