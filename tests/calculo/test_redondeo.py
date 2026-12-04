"""PA-11 Redondeo: montos a 2 decimales, tasas a 9 decimales en fracción
(7 en %), FRC a 7 decimales, siempre ROUND_HALF_UP."""

from datetime import date
from decimal import Decimal as D

import pytest

from app.calculo.compras import compra_fin_de_mes, generar_cronograma
from app.calculo.redondeo import a_porcentaje, red_factor, red_monto, red_tasa
from app.calculo.tasas import normalizar_tea, tep
from app.entidades.enums import PeriodoDias, TipoTasa


def decimales(x: D) -> int:
    return -x.as_tuple().exponent


@pytest.mark.parametrize("valor, esperado", [
    ("0.125", "0.13"),   # el redondeo bancario daría 0.12
    ("2.675", "2.68"),
    ("45.364", "45.36"),
    ("73.705", "73.71"),
    ("10", "10.00"),
])
def test_montos_a_2_decimales_mitad_hacia_arriba(valor, esperado):
    r = red_monto(D(valor))
    assert r == D(esperado)
    assert decimales(r) == 2


def test_tasas_a_9_decimales_en_fraccion():
    r = red_tasa(D("0.0080489055"))
    assert r == D("0.008048906")
    assert decimales(r) == 9


@pytest.mark.parametrize("fraccion, porcentaje", [
    ("0.344888824", "34.4888824"),
    ("0.0000000005", "0.0000001"),  # 0.00000005 % sube a 0.0000001 %
])
def test_tasas_en_porcentaje_a_7_decimales(fraccion, porcentaje):
    r = a_porcentaje(D(fraccion))
    assert r == D(porcentaje)
    assert decimales(r) == 7


def test_frc_a_7_decimales():
    r = red_factor(D("0.34817695"))
    assert r == D("0.3481770")
    assert decimales(r) == 7


def test_resultados_del_juego1_salen_redondeados():
    tea = normalizar_tea(TipoTasa.EFECTIVA, D("30"), PeriodoDias.ANUAL)
    assert decimales(tep(tea, 11)) == 9

    s = compra_fin_de_mes(D("45.00"), tea, 11)
    assert decimales(s.S) == 2 and decimales(s.I) == 2

    cr = generar_cronograma(D("210.00"), tea, 11, 3, date(2026, 9, 26), 26)
    assert decimales(cr.C_prima) == 2
    assert decimales(cr.frc) == 7
    for c in cr.cuotas:
        montos = (c.saldo_inicial, c.interes, c.amortizacion, c.cuota, c.saldo_final)
        assert all(decimales(m) == 2 for m in montos)
