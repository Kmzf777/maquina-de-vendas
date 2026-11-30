import app.campaigns.ad_spend_sync as s


def test_sync_noop_when_disabled(monkeypatch):
    monkeypatch.setattr(s, "google_ads_enabled", lambda: False)
    import asyncio
    assert asyncio.run(s.sync_google_ads_spend(days=7)) == 0


def test_sync_upserts_mapped_rows(monkeypatch):
    captured = {}

    class _Q:
        def upsert(self, rows, on_conflict=None):
            captured["rows"] = rows
            captured["on_conflict"] = on_conflict
            return self
        def execute(self):
            class R: pass
            r = R(); r.data = captured["rows"]; return r

    class _SB:
        def table(self, name): return _Q()

    monkeypatch.setattr(s, "google_ads_enabled", lambda: True)
    monkeypatch.setattr(s, "get_supabase", lambda: _SB())

    async def fake_fetch(date_from, date_to):
        return [{"campaign_id": "1", "campaign_name": "Atacado", "date": "2026-08-01", "cost": 2.5}]
    monkeypatch.setattr(s, "fetch_campaign_spend", fake_fetch)

    import asyncio
    n = asyncio.run(s.sync_google_ads_spend(days=7))
    assert n == 1
    row = captured["rows"][0]
    assert row["platform"] == "google" and row["campaign_name"] == "Atacado" and row["cost"] == 2.5
    assert captured["on_conflict"] == "platform,campaign_id,date"


def test_worker_registers_ad_spend_sync_tick():
    from app.worker.main import TASK_SPECS
    names = {spec[0] for spec in TASK_SPECS}
    assert "ad-spend-sync" in names
    spec = next(s for s in TASK_SPECS if s[0] == "ad-spend-sync")
    # (name, kind, fn, interval)
    assert spec[1] == "periodic"
    assert callable(spec[2])
    # 3h: com 24h o dia corrente ficava zerado na tela do /trafego e o último dia
    # sincronizado ficava pela metade — ver test_traffic_report_fuso_e_meta_ad_id.py.
    assert spec[3] == 10800


def test_sync_endpoint_calls_sync(monkeypatch):
    import app.campaigns.traffic_router as tr_router
    called = {}
    async def fake_sync(days=30, origem="automatica"):
        called["days"] = days
        called["origem"] = origem
        return {"google": 5, "meta": 0}
    monkeypatch.setattr(tr_router, "sync_all_ad_spend", fake_sync)
    import asyncio
    out = asyncio.run(tr_router.sync_ads_endpoint(_admin="admin@x.com"))
    assert out == {"google": 5, "meta": 0, "synced": 5}
    assert called["days"] == 30 and called["origem"] == "manual"


def test_sync_meta_noop_when_disabled(monkeypatch):
    monkeypatch.setattr(s, "meta_ads_enabled", lambda: False)
    import asyncio
    assert asyncio.run(s.sync_meta_ads_spend(days=7)) == 0


def test_sync_meta_upserts_platform_meta(monkeypatch):
    captured = {}
    class _Q:
        def upsert(self, rows, on_conflict=None):
            captured["rows"] = rows; captured["oc"] = on_conflict; return self
        def execute(self):
            class R: pass
            r = R(); r.data = captured["rows"]; return r
    class _SB:
        def table(self, name): return _Q()
    monkeypatch.setattr(s, "meta_ads_enabled", lambda: True)
    monkeypatch.setattr(s, "get_supabase", lambda: _SB())
    async def fake_fetch(a, b):
        return [{"campaign_id": "1", "campaign_name": "Atacado WA", "date": "2026-08-01", "cost": 9.0}]
    monkeypatch.setattr(s, "meta_fetch_campaign_spend", fake_fetch)
    import asyncio
    n = asyncio.run(s.sync_meta_ads_spend(days=7))
    assert n == 1 and captured["rows"][0]["platform"] == "meta" and captured["oc"] == "platform,campaign_id,date"


def test_sync_all_aggregates(monkeypatch):
    monkeypatch.setattr(s, "_registrar_rodada", lambda *a, **k: None)
    monkeypatch.setattr(s, "google_ads_enabled", lambda: True)
    monkeypatch.setattr(s, "meta_ads_enabled", lambda: True)
    async def g(days): return 3, None
    async def m(days): return 2, None
    monkeypatch.setattr(s, "_sync_google", g)
    monkeypatch.setattr(s, "_sync_meta", m)
    import asyncio
    assert asyncio.run(s.sync_all_ad_spend(days=30)) == {"google": 3, "meta": 2, "errors": {}, "avisos": {}}


def test_sync_all_reports_api_error_instead_of_silent_zero(monkeypatch):
    """Erro de API não pode ficar indistinguível de "dia sem gasto" — foi assim que a versão
    v21 morta do Google Ads passou dez dias sem sincronizar sem ninguém perceber."""
    monkeypatch.setattr(s, "_registrar_rodada", lambda *a, **k: None)
    monkeypatch.setattr(s, "meta_ads_enabled", lambda: True)
    async def g(days): return 0, "HTTP 404 em v21 — versão descontinuada"
    async def m(days): return 5, None
    monkeypatch.setattr(s, "_sync_google", g)
    monkeypatch.setattr(s, "_sync_meta", m)
    import asyncio
    out = asyncio.run(s.sync_all_ad_spend(days=30))
    assert out["google"] == 0 and out["meta"] == 5
    assert "404" in out["errors"]["google"] and "meta" not in out["errors"]


def test_google_api_error_surfaces_as_error_not_empty(monkeypatch):
    """fetch_campaign_spend levanta AdsFetchError; o sync converte em recibo, não em zero mudo."""
    from app.campaigns.google_ads import AdsFetchError
    monkeypatch.setattr(s, "google_ads_enabled", lambda: True)
    async def boom(a, b): raise AdsFetchError("HTTP 404")
    monkeypatch.setattr(s, "fetch_campaign_spend", boom)
    import asyncio
    n, err = asyncio.run(s._sync_google(7))
    assert n == 0 and "404" in err


def test_sync_endpoint_uses_sync_all(monkeypatch):
    import app.campaigns.traffic_router as tr
    async def fake_all(days=30, origem="automatica"): return {"google": 2, "meta": 1}
    monkeypatch.setattr(tr, "sync_all_ad_spend", fake_all)
    import asyncio
    out = asyncio.run(tr.sync_ads_endpoint(_admin="admin@x.com"))
    assert out == {"google": 2, "meta": 1, "synced": 3}


# ── sync parado: alerta por TEMPO SEM RODADA BOA (28-30/11/2026) ──────────────

class _RunsSB:
    """Fake mínimo: ad_spend_sync_runs devolve a última rodada boa por plataforma; system_alerts
    devolve os alertas abertos."""
    def __init__(self, ultimas, alertas=None):
        self.ultimas, self.alertas, self.filtros = ultimas, alertas or [], []

    def table(self, name):
        sb = self

        class _Q:
            def __init__(self):
                self.platform = None
            def __getattr__(self, attr):
                def _call(*a, **k):
                    sb.filtros.append((name, attr, a))
                    if attr == "eq" and a[0] in ("platform", "metadata->>plataforma"):
                        self.platform = a[1]
                    return self
                return _call
            def execute(self):
                class R: pass
                r = R()
                if name == "ad_spend_sync_runs":
                    em = sb.ultimas.get(self.platform)
                    r.data = [{"criado_em": em}] if em else []
                else:
                    r.data = [x for x in sb.alertas if x == self.platform]
                return r
        return _Q()


def _parado(monkeypatch, ultimas, alertas=None, habilitadas=("google", "meta")):
    from datetime import datetime, timezone
    sb = _RunsSB(ultimas, alertas)
    monkeypatch.setattr(s, "get_supabase", lambda: sb)
    monkeypatch.setattr(s, "_habilitada", lambda p: p in habilitadas)
    return sb, datetime(2026, 11, 30, 15, 0, tzinfo=timezone.utc)


def test_plataformas_paradas_mede_tempo_sem_rodada_boa(monkeypatch):
    sb, now = _parado(monkeypatch, {"google": "2026-11-28T06:51:43+00:00", "meta": "2026-11-30T12:00:00+00:00"})
    out = s.plataformas_paradas(now)
    assert list(out) == ["google"] and out["google"]["horas"] == 56.1
    # conta só rodada boa: `falha` não zera o relógio
    assert ("ad_spend_sync_runs", "in_", ("status", ["ok", "aviso"])) in sb.filtros


def test_plataformas_paradas_ignora_desabilitada_e_sem_historico(monkeypatch):
    _sb, now = _parado(monkeypatch, {"google": "2026-11-20T00:00:00+00:00"}, habilitadas=("meta",))
    assert s.plataformas_paradas(now) == {}


def test_alertar_sync_parado_cria_alerta_com_dedup(monkeypatch):
    import app.alerts.service as alerts
    criados = []
    monkeypatch.setattr(alerts, "create_system_alert",
                        lambda tipo, titulo, msg, **kw: criados.append((tipo, titulo, msg, kw)))
    _sb, now = _parado(monkeypatch, {"google": "2026-11-28T06:51:43+00:00", "meta": "2026-11-28T06:51:43+00:00"},
                       alertas=["meta"])
    assert s.alertar_sync_parado(now) == ["google"]
    tipo, titulo, msg, kw = criados[0]
    assert tipo == "ad_spend_sync_stale" and "Google Ads" in titulo and "56 h" in titulo
    assert "28/11 03:51" in msg and kw["metadata"]["plataforma"] == "google"


def test_watchdog_roda_o_check_de_sync_parado():
    import inspect
    import app.watchdog.service as w
    assert "check_ad_spend_sync_stale" in inspect.getsource(w.run_watchdog)
