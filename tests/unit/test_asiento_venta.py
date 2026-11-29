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


# --- asientos -------------------------------------------------------------------------------------------------

D, C = "DEBITO", "CREDITO"


def _asiento(catalogo, factura):
    resultado = clasificar(factura, catalogo)
    assert resultado.asiento is not None, resultado.motivos_alerta
    return resultado, [(p.cuenta, p.naturaleza.value, p.valor, p.descripcion) for p in resultado.asiento.partidas]


def test_c_iva_del_19_y_del_5_con_una_linea_exenta_en_la_cuenta_de_bienes(catalogo):
    resultado, partidas = _asiento(catalogo, _factura("c_iva_tarifas.xml"))
    assert partidas == [
        ("1110", D, Decimal("379000.00"), "Cobro factura FV-6B-C"),
        ("4135", C, Decimal("350000.00"), "Ingreso por venta"),
        ("24100501", C, Decimal("19000.00"), "IVA 19 % venta de bienes"),
        ("24100501", C, Decimal("10000.00"), "IVA 5 % venta de bienes"),
    ]  # la línea exenta (0 %) no genera partida de IVA
    assert resultado.estado is EstadoTransaccion.APROBADA_AUTOMATICA


def test_d_servicios_con_iva_en_la_cuenta_de_servicios(catalogo):
    _, partidas = _asiento(catalogo, _factura("d_servicios_iva.xml"))
    assert partidas == [
        ("1308", D, Decimal("595000.00"), "Cobro factura FV-6B-D"),
        ("4145", C, Decimal("500000.00"), "Ingreso por venta"),
        ("24100502", C, Decimal("95000.00"), "IVA 19 % venta de servicios"),
    ]


def test_sin_iva_por_linea_usa_el_de_la_factura_si_todas_las_lineas_son_del_mismo_tipo(catalogo):
    factura = _factura("d_servicios_iva.xml")
    factura = replace(factura, lineas=tuple(replace(linea, impuestos=()) for linea in factura.lineas))
    _, partidas = _asiento(catalogo, factura)
    assert ("24100502", C, Decimal("95000.00"), "IVA 19 % venta de servicios") in partidas


def test_bienes_y_servicios_sin_iva_por_linea_va_a_alerta_sin_asiento(catalogo):
    bienes = _factura("c_iva_tarifas.xml").lineas[0]
    servicio = replace(_factura("d_servicios_iva.xml").lineas[0], id="2", valor_linea=Decimal("100000.00"))
    factura = replace(
        _factura("c_iva_tarifas.xml"),
        lineas=(replace(bienes, impuestos=()), replace(servicio, impuestos=())),
        impuestos=(Impuesto("01", Decimal("38000.00"), Decimal("19.00")),),
        subtotal_lineas=Decimal("200000.00"),
        total_a_pagar=Decimal("238000.00"),
    )
    resultado = clasificar(factura, catalogo)
    assert resultado.asiento is None
    assert any("vende bienes y servicios y no informa el IVA de cada línea" in m for m in resultado.motivos_alerta)
