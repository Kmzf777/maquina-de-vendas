"""H93 / "18 A" (Rafael, 09/12/2026): mensagem do vendedor que a Meta NÃO entregou
(`delivery_status` 'failed' ou 'undelivered') deixa de contar como "o vendedor falou com o lead".

Caso real: 4e78fe31 (áudio, 25/11, erro 131053) nunca chegou ao cliente c30816f7, e o CRM
tratou o lead como atendido. O nulo continua contando: mensagens antigas e do Evolution não
têm status de entrega.
"""
from unittest.mock import MagicMock

FILTRO_ENTREGUE = "delivery_status.is.null,delivery_status.not.in.(failed,undelivered)"


class _SbGrava:
    """Stub encadeável que grava as chamadas e simula o filtro de entrega no banco."""

    def __init__(self, linhas_sem_filtro, linhas_com_filtro):
        self.chamadas: list[tuple] = []
        self._sem = linhas_sem_filtro
        self._com = linhas_com_filtro

    def __getattr__(self, nome):
        def chamada(*a, **k):
            self.chamadas.append((nome, *a))
            return self
        return chamada

    def execute(self):
        filtrou = ("or_", FILTRO_ENTREGUE) in self.chamadas
        r = MagicMock()
        r.data = self._com if filtrou else self._sem
        return r


def test_lead_recently_engaged_ignora_mensagem_que_falhou(monkeypatch):
    from app.leads import service
    sb = _SbGrava(linhas_sem_filtro=[{"id": "falhou"}], linhas_com_filtro=[])
    monkeypatch.setattr(service, "get_supabase", lambda: sb)
    assert service.lead_recently_engaged("L1") is False
    assert ("eq", "sent_by", "seller") in sb.chamadas


def test_lead_recently_engaged_conta_mensagem_entregue_ou_sem_status(monkeypatch):
    from app.leads import service
    sb = _SbGrava(linhas_sem_filtro=[{"id": "m1"}], linhas_com_filtro=[{"id": "m1"}])
    monkeypatch.setattr(service, "get_supabase", lambda: sb)
    assert service.lead_recently_engaged("L1") is True
    assert ("or_", FILTRO_ENTREGUE) in sb.chamadas
