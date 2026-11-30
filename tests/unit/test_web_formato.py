"""Formato de la interfaz web: pesos colombianos, fechas y horas de Colombia, y textos en español."""

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from agente.domain.enums import EstadoLinea, EstadoTransaccion, TipoEvento
from agente.interfaces.web.formato import (
    ETIQUETAS,
    etiqueta,
    fecha,
    fecha_hora,
    leer_pesos,
    numero,
    para_editar,
    pesos,
    porcentaje,
)


@pytest.mark.parametrize(
    ("valor", "texto"),
    [
        (Decimal("1190000"), "$ 1.190.000"),
        (Decimal("1190000.00"), "$ 1.190.000"),
        (Decimal("1190000.5"), "$ 1.190.000,50"),
        (Decimal("0"), "$ 0"),
        (Decimal("999"), "$ 999"),
        (Decimal("-15000"), "-$ 15.000"),
        ("2500.25", "$ 2.500,25"),
        (None, ""),
    ],
)
def test_pesos(valor, texto):
    assert pesos(valor) == texto


@pytest.mark.parametrize(
    ("texto", "valor"),
    [
        ("1.190.000", Decimal("1190000")),
        ("1190000", Decimal("1190000")),
        ("$ 1.190.000,50", Decimal("1190000.50")),
        ("1190000,5", Decimal("1190000.5")),
        ("1.190", Decimal("1190")),
        ("1190.5", Decimal("1190.5")),
        (" 100 ", Decimal("100")),
    ],
)
def test_leer_pesos(texto, valor):
    assert leer_pesos(texto) == valor


@pytest.mark.parametrize("texto", ["", "abc", "1,2,3", "1.19.5", "1.190,555", "12e3"])
def test_leer_pesos_rechaza_lo_que_no_es_un_valor(texto):
    with pytest.raises(ValueError):
        leer_pesos(texto)


def test_editar_y_leer_son_inversos():
    for valor in (Decimal("1190000"), Decimal("1190000.50"), Decimal("12.3")):
        assert leer_pesos(para_editar(valor)) == valor


def test_fechas_y_horas_en_colombia():
    assert fecha(date(2026, 11, 29)) == "29/11/2026"
    # 03:30 UTC del 30 es 22:30 del 29 en Bogotá (UTC-5).
    assert fecha_hora(datetime(2026, 11, 30, 3, 30, tzinfo=UTC)) == "29/11/2026 22:30"
    assert fecha(datetime(2026, 11, 30, 3, 30, tzinfo=UTC)) == "29/11/2026"
    assert fecha_hora("2026-11-30T03:30:00+00:00") == "29/11/2026 22:30"
    assert fecha_hora(datetime(2026, 11, 30, 3, 30)) == "29/11/2026 22:30"  # sin zona: UTC (como la base)


def test_numeros_y_porcentajes():
    assert numero(Decimal("1500")) == "1.500"
    assert numero(Decimal("2.50")) == "2,5"
    assert porcentaje(Decimal("19.00")) == "19 %"
    assert porcentaje(Decimal("0.855"), fraccion=True) == "85,5 %"


def test_todos_los_estados_y_roles_tienen_nombre_en_espanol():
    for tipo in ETIQUETAS:
        for valor in tipo:
            assert etiqueta(valor) != valor.value, valor
    assert etiqueta(EstadoTransaccion.EN_ALERTA) == "En alerta"
    # Dos enumeraciones con el mismo valor no se pisan.
    assert etiqueta(EstadoLinea.CLASIFICADA) == "Clasificada por una regla"
    assert etiqueta(TipoEvento.CLASIFICADA) == "Clasificada"
    assert etiqueta(None) == ""


def test_un_dato_que_falta_o_no_es_numero_se_muestra_vacio():
    """Las transacciones de fases anteriores pueden no traer algún campo del detalle (p. ej. la confianza)."""
    from jinja2 import Undefined

    indefinido = Undefined(name="confianza")
    for filtro in (pesos, numero, fecha, fecha_hora):
        assert filtro(indefinido) == "" and filtro(None) == ""
    assert porcentaje(indefinido, fraccion=True) == "" and porcentaje("no-es-numero") == ""
    assert pesos("NaN") == "" and fecha("no-es-fecha") == "" and fecha_hora("ayer") == ""
