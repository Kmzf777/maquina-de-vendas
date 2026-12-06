"""S4 — o evento `lead_events.repasse` carrega a marca de brinde (A2, R4, E23, E28).

Brinde é private label nos dados; a marca `brinde` no evento é o que deixa separar o
brinde dentro do private label nos relatórios. Quem manda a marca é o runner dos botões
(`valeria_resumo.estados`); aqui se prova que ela chega ao evento, e só quando existe.
"""
from __future__ import annotations

from unittest.mock import patch

import pytest

from app.leads import repasse


def _registrar(estados):
    with patch("app.leads.repasse.get_supabase") as sb, \
         patch("app.leads.qualificado.registrar_qualificado"):
        with repasse.motivo_do_repasse("fim_dos_botoes", estados):
            repasse.registrar_repasse(
                lead_id="lead-1", conversation_id="c1", message_id="m1", occurred_at=None,
                source="button_flow", vendedor="João Brás", segmento="private_label",
                motivo="bot de botões da ValerIA: lead pediu atendimento do vendedor")
    return sb.return_value.table.return_value.insert.call_args.args[0]


def test_repasse_de_brinde_grava_a_marca_no_evento():
    evento = _registrar({"qualificado": True, "pediu_humano": False, "brinde": True})
    assert evento["metadata"]["brinde"] is True
    assert evento["metadata"]["segmento"] == "private_label"
    assert evento["metadata"]["qualificado_regra"] is True


@pytest.mark.parametrize("estados", [
    {"qualificado": True, "pediu_humano": False},
    {"qualificado": False, "pediu_humano": True, "brinde": False},
    None,
])
def test_repasse_que_nao_e_brinde_nao_ganha_a_chave(estados):
    assert "brinde" not in _registrar(estados)["metadata"]
