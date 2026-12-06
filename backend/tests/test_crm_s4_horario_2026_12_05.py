"""S4 — Valéria de botões: o horário do vendedor vem da configuração (decisão J2).

Decisões do Rafael (DECISOES.md): J2 (02/12/2026) — os textos ao lead e os prazos leem
o horário configurado no CRM (`sla_seller_config`), nunca um horário fixo no código ou
no texto; E23 (05/12/2026) — dentro do horário o aviso de repasse diz "em alguns
minutos"; fora dele, dia e hora lidos da configuração, sem prometer minutos.

Sem configuração legível o texto NÃO inventa horário: a linha do `{quando}` some.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app.button_flow import valeria_arvore as arvore
from app.button_flow import valeria_parados as parados
from app.button_flow import valeria_politica as politica
from app.button_flow import valeria_runner as runner

BRT = timezone(timedelta(hours=-3))
RAIZ = Path(__file__).resolve().parents[2]


def _brt(dia: int, hora: int, minuto: int = 0) -> datetime:
    """Novembro/2026: 30 é segunda, 27 é sexta, 28 é sábado. Dezembro: 1 é terça."""
    if dia <= 5:
        return datetime(2026, 12, dia, hora, minuto, tzinfo=BRT)
    return datetime(2026, 11, dia, hora, minuto, tzinfo=BRT)


def _h(ini=600, fim=960, dias=(1, 2, 3, 4, 5), excluidas=()):
    """Horário no formato de `sla_seller_config`: minutos do dia e `dow` (0 = domingo)."""
    return politica.Horario(ini=ini, fim=fim, dias=frozenset(dias),
                            excluidas=frozenset(excluidas))


# ── A frase sai do horário configurado ──────────────────────────────────────
@pytest.mark.parametrize("agora,esperado", [
    (_brt(30, 11), "ele te chama em alguns minutos"),         # segunda, dentro
    (_brt(30, 8), "ele te chama hoje a partir das 10h"),      # segunda cedo
    (_brt(30, 19), "ele te chama amanhã a partir das 10h"),   # segunda à noite
    (_brt(27, 17), "ele te chama na segunda a partir das 10h"),  # sexta depois do fim
    (_brt(28, 11), "ele te chama na segunda a partir das 10h"),  # sábado
])
def test_com_a_configuracao_padrao_a_frase_e_a_de_antes(agora, esperado):
    assert politica.quando_o_vendedor_chama(agora, _h()) == esperado


@pytest.mark.parametrize("horario,agora,esperado", [
    # Abre 8h30, fecha 18h: 9h já é "em alguns minutos" e a hora do texto muda.
    (dict(ini=510, fim=1080), _brt(30, 9), "ele te chama em alguns minutos"),
    (dict(ini=510, fim=1080), _brt(30, 19), "ele te chama amanhã a partir das 8h30"),
    (dict(ini=510, fim=1080), _brt(30, 7), "ele te chama hoje a partir das 8h30"),
    # Fecha às 14h: 15h de segunda já é fora do horário.
    (dict(ini=600, fim=840), _brt(30, 15), "ele te chama amanhã a partir das 10h"),
    # Sábado passa a ser dia de atendimento.
    (dict(dias=(1, 2, 3, 4, 5, 6)), _brt(27, 19), "ele te chama amanhã a partir das 10h"),
    (dict(dias=(1, 2, 3, 4, 5, 6)), _brt(28, 11), "ele te chama em alguns minutos"),
    # Só terça e quinta.
    (dict(dias=(2, 4)), _brt(30, 11), "ele te chama amanhã a partir das 10h"),
    (dict(dias=(2, 4)), _brt(1, 17), "ele te chama na quinta a partir das 10h"),
    # Folga na segunda (sla_overrides): dentro da janela, mas ele não está.
    (dict(excluidas=("2026-11-30",)), _brt(30, 11), "ele te chama amanhã a partir das 10h"),
])
def test_mudar_a_configuracao_muda_o_texto(horario, agora, esperado):
    assert politica.quando_o_vendedor_chama(agora, _h(**horario)) == esperado


@pytest.mark.parametrize("horario", [None, dict(dias=()), dict(ini=600, fim=600)])
def test_sem_horario_legivel_o_texto_nao_inventa_hora(horario):
    h = _h(**horario) if horario is not None else None
    assert politica.quando_o_vendedor_chama(_brt(30, 11), h) == ""


def test_fora_do_horario_nunca_promete_minutos():
    h = _h()
    for dia in (27, 28, 29, 30):
        for hora in range(24):
            agora = _brt(dia, hora)
            frase = politica.quando_o_vendedor_chama(agora, h)
            if not politica.vendedor_atende_agora(agora, h):
                assert "minutos" not in frase and "instantes" not in frase, (agora, frase)
                assert "a partir das" in frase, (agora, frase)


# ── Os textos que o lead recebe ─────────────────────────────────────────────
@pytest.fixture
def horario(monkeypatch):
    """Troca o horário lido da configuração. `horario.valor = ...` muda no meio do teste."""
    class _Caixa:
        valor = _h()
    monkeypatch.setattr(politica, "horario_do_vendedor", lambda *a, **k: _Caixa.valor)
    return _Caixa


def test_aviso_de_repasse_muda_quando_a_configuracao_muda(horario, monkeypatch):
    monkeypatch.setenv(arvore.CHAVE_TEXTO_HORARIO, "on")
    corpo = arvore.terminais()["T_HANDOFF"].corpo
    sabado = _brt(28, 11)
    assert runner._resolver(corpo, politica.contexto(sabado)).endswith(
        "ele te chama na segunda a partir das 10h")
    horario.valor = _h(ini=540, dias=(1, 2, 3, 4, 5, 6))
    assert runner._resolver(corpo, politica.contexto(sabado)).endswith(
        "ele te chama em alguns minutos")
    horario.valor = _h(ini=540)
    assert runner._resolver(corpo, politica.contexto(sabado)).endswith(
        "ele te chama na segunda a partir das 9h")


def test_sem_configuracao_o_aviso_sai_sem_a_linha_do_horario(horario, monkeypatch):
    monkeypatch.setenv(arvore.CHAVE_TEXTO_HORARIO, "on")
    horario.valor = None
    for terminal in ("T_HANDOFF", "T_HANDOFF_PL"):
        texto = runner._resolver(arvore.terminais()[terminal].corpo,
                                 politica.contexto(_brt(30, 11)))
        assert "{" not in texto and "chama" not in texto
        assert texto.startswith(("perfeito, já chamei o João Brás aqui",
                                 "show, já chamei o João Brás aqui"))


def test_repasse_por_tempo_usa_o_mesmo_horario(horario):
    fora = runner._resolver(parados.MSG_REPASSE_AUTO, politica.contexto(_brt(30, 20)))
    assert fora.endswith("ele te chama amanhã a partir das 10h") and "minutos" not in fora
    horario.valor = _h(fim=1320)                       # passa a atender até as 22h
    dentro = runner._resolver(parados.MSG_REPASSE_AUTO, politica.contexto(_brt(30, 20)))
    assert dentro.endswith("ele te chama em alguns minutos")


# ── Leitura de `sla_seller_config` ──────────────────────────────────────────
class _Tabela:
    def __init__(self, linhas):
        self._linhas = linhas

    def __getattr__(self, _nome):
        return lambda *a, **k: self

    def execute(self):
        return type("R", (), {"data": self._linhas})()


class _Banco:
    def __init__(self, tabelas):
        self.tabelas, self.lidas = tabelas, []

    def table(self, nome):
        self.lidas.append(nome)
        return _Tabela(self.tabelas.get(nome, []))


@pytest.fixture
def banco(monkeypatch):
    def _montar(config, folgas=()):
        b = _Banco({"sla_seller_config": list(config), "sla_overrides": list(folgas)})
        monkeypatch.setattr(politica, "get_supabase", lambda: b)
        monkeypatch.setattr(politica, "_vendedor_id", lambda segmento: "joao-id")
        politica.esquecer_horario()
        return b
    yield _montar
    politica.esquecer_horario()


def test_le_o_horario_do_vendedor_na_configuracao(banco):
    b = banco([{"user_id": "joao-id", "window_start_minute": 480, "window_end_minute": 1020,
                "active_weekdays": [1, 2, 3, 4, 5, 6], "active": True,
                "updated_at": "2026-12-01T10:00:00+00:00"}],
              folgas=[{"user_id": None, "start_date": "2026-12-24", "end_date": "2026-12-25"},
                      {"user_id": "outro", "start_date": "2026-12-10", "end_date": "2026-12-10"}])
    h = politica.horario_do_vendedor("atacado")
    assert (h.ini, h.fim, h.dias) == (480, 1020, frozenset({1, 2, 3, 4, 5, 6}))
    assert h.excluidas == frozenset({"2026-12-24", "2026-12-25"})   # folga de todos; a do outro não
    assert "sla_seller_config" in b.lidas
    assert politica.quando_o_vendedor_chama(_brt(30, 19)) == "ele te chama amanhã a partir das 8h"


def test_varias_configuracoes_ativas_vale_a_mais_recente(banco):
    banco([{"user_id": "joao-id", "window_start_minute": 600, "window_end_minute": 960,
            "active_weekdays": [1, 2, 3, 4, 5], "active": True,
            "updated_at": "2026-11-01T10:00:00+00:00"},
           {"user_id": "joao-id", "window_start_minute": 540, "window_end_minute": 1080,
            "active_weekdays": None, "active": True,
            "updated_at": "2026-12-02T10:00:00+00:00"}])
    h = politica.horario_do_vendedor("atacado")
    assert (h.ini, h.fim) == (540, 1080)
    assert h.dias == frozenset()        # dias não configurados: o texto não inventa


@pytest.mark.parametrize("config", [[], [{"user_id": "joao-id", "active": True}]])
def test_sem_linha_ou_linha_incompleta_nao_ha_horario(banco, config):
    banco(config)
    assert politica.horario_do_vendedor("atacado") is None
    assert politica.contexto(_brt(30, 11))["quando"] == ""


def test_banco_fora_nao_derruba_o_turno(monkeypatch):
    def _fora():
        raise RuntimeError("supabase fora")
    monkeypatch.setattr(politica, "get_supabase", _fora)
    monkeypatch.setattr(politica, "_vendedor_id", lambda segmento: "joao-id")
    politica.esquecer_horario()
    assert politica.horario_do_vendedor("atacado") is None
    assert politica.contexto(_brt(30, 11))["quando"] == ""
    politica.esquecer_horario()


def test_a_leitura_fica_guardada_por_pouco_tempo(banco):
    b = banco([{"user_id": "joao-id", "window_start_minute": 600, "window_end_minute": 960,
                "active_weekdays": [1, 2, 3, 4, 5], "active": True, "updated_at": "x"}])
    politica.horario_do_vendedor("atacado")
    politica.horario_do_vendedor("atacado")
    assert b.lidas.count("sla_seller_config") == 1
    assert politica.TTL_HORARIO_S <= 120       # mudou na tela, vale em até 2 minutos


# ── Nenhum horário fixo no código nem no painel ─────────────────────────────
_HORA_FIXA = re.compile(r"\b(?:10|16)\s?h\b|\b(?:10|16)h\d{2}\b|10h\s?[–-]\s?16h", re.I)


def test_nenhum_horario_fixo_no_fluxo_de_botoes():
    assert not hasattr(politica, "JOAO_ABRE") and not hasattr(politica, "JOAO_FECHA")
    pasta = RAIZ / "backend" / "app" / "button_flow"
    achados = [f"{arq.name}:{n}: {linha.strip()}"
               for arq in sorted(pasta.glob("*.py"))
               for n, linha in enumerate(arq.read_text(encoding="utf-8").splitlines(), 1)
               if _HORA_FIXA.search(linha)]
    assert achados == []


def test_painel_nao_escreve_horario_fixo():
    pagina = RAIZ / "frontend" / "src" / "app" / "(authenticated)" / "dashboard" / "page.tsx"
    if not pagina.exists():
        pytest.skip("frontend fora desta cópia")
    texto = pagina.read_text(encoding="utf-8")
    dicas = [linha for linha in texto.splitlines() if "tempo útil" in linha
             or "horário" in linha.lower()]
    assert dicas, "as dicas de SLA sumiram da página"
    assert not any(_HORA_FIXA.search(linha) for linha in dicas), dicas
    assert "configurado" in " ".join(dicas)
