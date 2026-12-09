"""S5, decisão H76/20 A do Rafael (09/12/2026): o modo de teste do envio automático não pode
reenviar à Meta a cada 6 h. Documentação da Meta ("Using the API"): evento com `test_event_code`
"não é descartado" e entra na medição. Logo, aceito em modo teste = enviado de verdade.

Google em modo teste continua só validando (`validateOnly`): a linha segue pendente."""
from datetime import datetime, timedelta, timezone

from app.conversions.sender import TEST_MODE_PAUSE, next_state
from app.conversions.types import SendResult

NOW = datetime(2026, 12, 9, 12, tzinfo=timezone.utc)


def _row(**kw):
    return {"id": "R1", "platform": "meta", "stage": "lead_bom", "attempts": 0,
            "event_at": (NOW - timedelta(hours=1)).isoformat(), "click_at": (NOW - timedelta(days=2)).isoformat(), **kw}


def test_meta_aceita_em_modo_teste_vira_enviado_marcado():
    s = next_state(_row(attempts=0), SendResult(ok=True, response={"events_received": 1}), NOW, test_mode=True)
    assert s["status"] == "enviado" and s["sent_at"] == NOW.isoformat() and s["attempts"] == 1
    assert s["claimed_at"] is None and s["last_error"] is None
    assert s["last_response"] == {"modo_teste": True, "resposta": {"events_received": 1}}


def test_meta_recusada_em_modo_teste_nao_queima_a_linha():
    s = next_state(_row(attempts=2), SendResult(ok=False, permanent=True, error="HTTP 400: x"), NOW, test_mode=True)
    assert "status" not in s and "attempts" not in s
    assert s["next_attempt_at"] == (NOW + TEST_MODE_PAUSE).isoformat()


def test_google_aceito_em_modo_teste_segue_pendente():
    s = next_state(_row(platform="google"), SendResult(ok=True, response={}), NOW, test_mode=True)
    assert "status" not in s and s["next_attempt_at"] == (NOW + TEST_MODE_PAUSE).isoformat()


def test_fora_do_modo_teste_nada_muda():
    s = next_state(_row(), SendResult(ok=True, response={"events_received": 1}), NOW)
    assert s["status"] == "enviado" and s["last_response"] == {"events_received": 1}
