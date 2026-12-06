"""Ligações que os testes não exercitavam (validação de 04/12/2026, mutações M15, M16 e M19).

- M15: `test_watchdog_roda_o_check_de_sync_parado` só procurava o nome da função no texto-fonte
  de `run_watchdog`; a chamada podia sumir e o teste passava.
- M16: nenhum teste conferia que o watchdog chama `auto_resolve.tick`.
- M19: nenhum teste conferia que `VALERIA_TEXTO_LIVRE_IA_ENABLED` nasce desligada (a segunda
  trava, o arquivo de política ausente, é que segurava o comportamento).

Aqui o tick do watchdog RODA de verdade (com os checks trocados por registradores) e a IA do
texto livre é chamada com o arquivo de política presente.
"""
import asyncio
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

import app.watchdog.service as W
from app.button_flow import valeria_texto_livre as texto_livre

CHECKS = ("check_ai_unresponsive", "check_stuck_followup_jobs", "check_handoff_sla",
          "check_cadence_dead", "check_ad_spend_sync_stale", "check_daily_qa")


async def _um_tick(monkeypatch, *, quebra=()):
    """Roda UM tick de `run_watchdog` e devolve `[(nome, argumento)]` na ordem das chamadas."""
    monkeypatch.setenv("REHEARSAL_MODE", "false")
    chamadas = []

    def registrador(nome):
        def _f(now):
            chamadas.append((nome, now))
            if nome in quebra:
                raise RuntimeError(f"{nome} quebrou")
            return 0
        return _f

    for nome in CHECKS:
        monkeypatch.setattr(W, nome, registrador(nome))
    monkeypatch.setattr(W.auto_resolve, "tick", registrador("auto_resolve.tick"))

    async def _recover(redis, **kwargs):
        chamadas.append(("recover_orphaned_buffers", None))
        return 0

    monkeypatch.setattr(W, "recover_orphaned_buffers", _recover)
    with patch("app.watchdog.service.asyncio.sleep", new=AsyncMock(side_effect=asyncio.CancelledError)):
        with pytest.raises(asyncio.CancelledError):
            await W.run_watchdog(MagicMock())
    return chamadas


@pytest.mark.asyncio
async def test_o_tick_do_watchdog_chama_o_check_de_sync_parado(monkeypatch):
    chamadas = dict(await _um_tick(monkeypatch))
    assert isinstance(chamadas.get("check_ad_spend_sync_stale"), datetime)


@pytest.mark.asyncio
async def test_o_tick_do_watchdog_chama_o_fechamento_automatico_de_alertas(monkeypatch):
    chamadas = dict(await _um_tick(monkeypatch))
    assert isinstance(chamadas.get("auto_resolve.tick"), datetime)


@pytest.mark.asyncio
async def test_o_tick_do_watchdog_roda_todos_os_checks_uma_vez(monkeypatch):
    nomes = [n for n, _ in await _um_tick(monkeypatch)]
    assert sorted(nomes) == sorted(CHECKS + ("auto_resolve.tick", "recover_orphaned_buffers"))


@pytest.mark.asyncio
@pytest.mark.parametrize("quebrado", ["check_ad_spend_sync_stale", "auto_resolve.tick"])
async def test_falha_num_check_novo_nao_impede_os_seguintes(monkeypatch, quebrado):
    nomes = [n for n, _ in await _um_tick(monkeypatch, quebra=(quebrado,))]
    assert nomes[-1] == "recover_orphaned_buffers"
    assert "check_daily_qa" in nomes and "auto_resolve.tick" in nomes


# ── VALERIA_TEXTO_LIVRE_IA_ENABLED nasce desligada ───────────────────────────────────

@pytest.fixture
def politica_presente(monkeypatch, tmp_path):
    arquivo = tmp_path / "politica_b2b.md"
    arquivo.write_text("Pedido mínimo: R$ 500 no primeiro pedido.", encoding="utf-8")
    monkeypatch.setattr(texto_livre, "ARQUIVO_POLITICA", arquivo)
    monkeypatch.setattr(texto_livre, "_precos", lambda _ramo: "- Clássico 250g: R$ 28,70")
    monkeypatch.setattr(texto_livre._llm_comum, "budget_estourado", lambda *_a: False)


@pytest.mark.asyncio
@pytest.mark.parametrize("valor", [None, "", "off", "0", "false", "nao"])
async def test_texto_livre_nao_chama_a_ia_com_a_chave_no_padrao(monkeypatch, politica_presente, valor):
    # Com a política ENTREGUE: quem segura a IA é só a chave. Sem valor, fica desligada.
    if valor is None:
        monkeypatch.delenv(texto_livre.CHAVE_ENV, raising=False)
    else:
        monkeypatch.setenv(texto_livre.CHAVE_ENV, valor)
    assert texto_livre.ligado() is False
    with patch("app.button_flow.valeria_texto_livre.generate", new_callable=AsyncMock) as g:
        assert await texto_livre.responder("quanto custa?", ramo="atacado", lead_id="l") is None
    g.assert_not_called()
