"""Asiento de una venta (Fase 6B): cuadre de la factura y asiento de cada factura de prueba (casos A a H)."""

from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import pytest

from agente.domain.asiento_venta import verificar_cuadre
from agente.domain.clasificador import clasificar
from agente.domain.enums import EstadoTransaccion
from agente.domain.factura import Impuesto
from agente.infrastructure.dian.parser import parsear_xml

FASE_6B = Path(__file__).resolve().parents[1] / "fixtures" / "fase6b"
CASOS = sorted(p.name for p in FASE_6B.glob("*.xml"))


def _factura(nombre):
    return parsear_xml((FASE_6B / nombre).read_bytes())


# --- cuadre ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("nombre", CASOS)
def test_las_facturas_de_prueba_cuadran_con_lo_que_informan(nombre):
    assert verificar_cuadre(_factura(nombre)) == []


def test_si_el_total_a_pagar_no_cuadra_va_a_alerta_con_la_diferencia_y_sin_asiento(catalogo):
    factura = replace(_factura("d_servicios_iva.xml"), total_a_pagar=Decimal("595001.00"))
    (motivo,) = verificar_cuadre(factura)
    assert "total a pagar (PayableAmount) es 595001.00" in motivo and "diferencia 1.00" in motivo
    resultado = clasificar(factura, catalogo)
    assert resultado.estado is EstadoTransaccion.EN_ALERTA and resultado.asiento is None
    assert motivo in resultado.motivos_alerta


def test_si_las_lineas_no_suman_el_subtotal_va_a_alerta():
    factura = _factura("d_servicios_iva.xml")
    factura = replace(factura, lineas=(replace(factura.lineas[0], valor_linea=Decimal("499999.00")),))
    motivos = verificar_cuadre(factura)
    assert any("las líneas suman 499999.00" in m and "diferencia 1.00" in m for m in motivos)


def test_si_el_impuesto_de_las_lineas_no_suma_el_de_la_factura_va_a_alerta():
    factura = _factura("c_iva_tarifas.xml")
    primera = replace(factura.lineas[0], impuestos=(Impuesto("01", Decimal("18999"), Decimal("19")),))
    factura = replace(factura, lineas=(primera, *factura.lineas[1:]))
    (motivo,) = verificar_cuadre(factura)
    assert "el tributo 01 suma 28999.00 en las líneas y 29000.00 en el total" in motivo
