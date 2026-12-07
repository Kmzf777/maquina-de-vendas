"""Ciclo de recompra por cliente (S16; decisões A4, H55 e H56 do Rafael).

A mesma regra do alerta de ciclo do frontend (`frontend/src/lib/alerta-ciclo.ts`), em Python,
para a régua automática de reposição (`follow_up/*`, sessão S3b) usar o MESMO número que o
alerta mostra ao João. Os casos abaixo repetem os de `alerta-ciclo.test.ts`.
"""
from datetime import date, datetime, timezone

from app.utils.ciclo_recompra import (
    CICLO_MINIMO_DIAS,
    CICLO_PADRAO,
    ciclo_do_cliente,
    dias_de_pedido,
    dias_dos_toques,
    folga_do_ciclo,
)


def d(texto: str) -> date:
    return date.fromisoformat(texto)


class TestDiasDePedido:
    def test_dia_de_brasilia_e_sem_repeticao(self):
        momentos = [
            datetime(2026, 12, 7, 2, 0, tzinfo=timezone.utc),   # 06/12 23h em Brasília
            datetime(2026, 12, 6, 15, 0, tzinfo=timezone.utc),  # 06/12 de novo
            datetime(2026, 11, 1, 15, 0, tzinfo=timezone.utc),
        ]
        assert dias_de_pedido(momentos) == [d("2026-11-01"), d("2026-12-06")]

    def test_ignora_venda_sem_data_e_aceita_iso(self):
        assert dias_de_pedido([None, "2026-10-05T12:00:00+00:00", "2026-10-05T13:00:00Z"]) == [d("2026-10-05")]


class TestCicloDoCliente:
    def test_mediana_dos_intervalos(self):
        # intervalos 40, 40, 40
        dias = [d("2026-08-01"), d("2026-09-10"), d("2026-10-20"), d("2026-11-29")]
        assert ciclo_do_cliente(dias, private_label=False) == (40, True)
        # intervalos 10, 30, 90 → 30
        dias = [d("2026-01-01"), d("2026-01-11"), d("2026-02-10"), d("2026-05-11")]
        assert ciclo_do_cliente(dias, private_label=False) == (30, True)

    def test_par_arredonda_como_o_frontend(self):
        # intervalos 20 e 41 → 30,5 → 31 (Math.round), não 30 (round do Python)
        dias = [d("2026-01-01"), d("2026-01-21"), d("2026-03-03")]
        assert ciclo_do_cliente(dias, private_label=False) == (31, True)

    def test_h55_dois_dias_ja_dao_ciclo_proprio(self):
        assert ciclo_do_cliente([d("2026-09-18"), d("2026-12-02")], private_label=False) == (75, True)

    def test_h55_um_dia_usa_o_segmento(self):
        assert ciclo_do_cliente([d("2026-12-02")], private_label=False) == (CICLO_PADRAO["atacado"], False)
        assert ciclo_do_cliente([d("2026-12-02")], private_label=True) == (CICLO_PADRAO["private_label"], False)

    def test_ordem_e_repeticao_nao_importam(self):
        dias = [d("2026-11-29"), d("2026-08-01"), d("2026-10-20"), d("2026-09-10"), d("2026-10-20")]
        assert ciclo_do_cliente(dias, private_label=False) == (40, True)

    def test_piso_de_14_dias(self):
        dias = [d("2026-11-01"), d("2026-11-04"), d("2026-11-08"), d("2026-11-12")]
        assert ciclo_do_cliente(dias, private_label=False) == (CICLO_MINIMO_DIAS, True)

    def test_sem_dia_nenhum_levanta(self):
        import pytest
        with pytest.raises(ValueError):
            ciclo_do_cliente([], private_label=False)


class TestFolgaEToques:
    def test_folga_do_alerta(self):
        assert folga_do_ciclo(40) == 8
        assert folga_do_ciclo(20) == 7
        assert folga_do_ciclo(57) == 11

    def test_h56_toques_contam_do_primeiro(self):
        # exemplo do Rafael: ciclo 57 → 1º toque no dia 67; os seguintes a partir do 1º
        assert dias_dos_toques(57, depois_do_ciclo=10, entre_toques=30, toques=3) == [67, 97, 127]
        assert dias_dos_toques(42, depois_do_ciclo=10, entre_toques=15, toques=3) == [52, 67, 82]

    def test_toques_invalidos_levantam(self):
        import pytest
        with pytest.raises(ValueError):
            dias_dos_toques(40, depois_do_ciclo=10, entre_toques=0, toques=3)
        with pytest.raises(ValueError):
            dias_dos_toques(40, depois_do_ciclo=10, entre_toques=30, toques=0)
