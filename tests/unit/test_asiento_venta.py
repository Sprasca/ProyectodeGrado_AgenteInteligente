"""Asiento de una venta (Fase 6B): cuadre de la factura y asiento de cada factura de prueba (casos A a H)."""

from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import pytest

from agente.domain.asiento_venta import verificar_cuadre
from agente.domain.clasificador import clasificar
from agente.domain.enums import EstadoTransaccion
from agente.domain.factura import AjusteValor, Impuesto
from agente.domain.puc import CatalogoPUC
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
    assert "total a pagar (PayableAmount) es $ 595.001" in motivo and "(diferencia $ 1)" in motivo
    resultado = clasificar(factura, catalogo)
    assert resultado.estado is EstadoTransaccion.EN_ALERTA and resultado.asiento is None
    assert motivo in resultado.motivos_alerta


def test_si_las_lineas_no_suman_el_subtotal_va_a_alerta():
    factura = _factura("d_servicios_iva.xml")
    factura = replace(factura, lineas=(replace(factura.lineas[0], valor_linea=Decimal("499999.00")),))
    motivos = verificar_cuadre(factura)
    assert any("las líneas suman $ 499.999" in m and "(diferencia $ 1)" in m for m in motivos)


def test_si_el_impuesto_de_las_lineas_no_suma_el_de_la_factura_va_a_alerta():
    factura = _factura("c_iva_tarifas.xml")
    primera = replace(factura.lineas[0], impuestos=(Impuesto("01", Decimal("18999"), Decimal("19")),))
    factura = replace(factura, lineas=(primera, *factura.lineas[1:]))
    (motivo,) = verificar_cuadre(factura)
    assert "el tributo 01 suma $ 28.999 en las líneas y $ 29.000 en el total" in motivo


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


def test_a_descuento_comercial_de_una_linea_de_bienes_ingreso_bruto_y_4175(catalogo):
    resultado, partidas = _asiento(catalogo, _factura("a_descuento_linea.xml"))
    assert partidas == [
        ("1105", D, Decimal("107100.00"), "Cobro factura FV-6B-A"),
        ("4175", D, Decimal("10000.00"), "Descuento comercial en la línea"),
        ("4135", C, Decimal("100000.00"), "Ingreso por venta"),
        ("24100501", C, Decimal("17100.00"), "IVA 19 % venta de bienes"),
    ]
    assert resultado.estado is EstadoTransaccion.APROBADA_AUTOMATICA


def test_b_descuento_comercial_al_pie_a_4175(catalogo):
    _, partidas = _asiento(catalogo, _factura("b_descuento_pie.xml"))
    assert partidas == [
        ("1306", D, Decimal("233000.00"), "Cobro factura FV-6B-B"),
        ("4175", D, Decimal("5000.00"), "Descuento comercial al pie"),
        ("4135", C, Decimal("200000.00"), "Ingreso por venta"),
        ("24100501", C, Decimal("38000.00"), "IVA 19 % venta de bienes"),
    ]


def test_el_descuento_de_una_linea_de_servicios_va_neto(catalogo):
    factura = _factura("d_servicios_iva.xml")
    linea = replace(factura.lineas[0], ajustes=(AjusteValor(False, Decimal("50000.00"), "Descuento comercial"),))
    _, partidas = _asiento(catalogo, replace(factura, lineas=(linea,)))
    assert ("4145", C, Decimal("500000.00"), "Ingreso por venta") in partidas
    assert not [p for p in partidas if p[0] == "4175"]


def test_el_descuento_al_pie_con_servicios_va_a_alerta_sin_asiento(catalogo):
    factura = replace(
        _factura("d_servicios_iva.xml"),
        ajustes_pie=(AjusteValor(False, Decimal("5000.00"), "Descuento comercial"),),
        descuento_global=Decimal("5000.00"),
        total_a_pagar=Decimal("590000.00"),
    )
    resultado = clasificar(factura, catalogo)
    assert resultado.asiento is None
    assert any("Descuento al pie de $ 5.000 en una factura con servicios" in m for m in resultado.motivos_alerta)


def test_un_descuento_condicionado_deja_la_factura_en_alerta_con_el_asiento_propuesto(catalogo):
    factura = _factura("a_descuento_linea.xml")
    ajuste = AjusteValor(False, Decimal("10000.00"), "Descuento por pronto pago")
    factura = replace(factura, lineas=(replace(factura.lineas[0], ajustes=(ajuste,)),))
    resultado = clasificar(factura, catalogo)
    assert resultado.estado is EstadoTransaccion.EN_ALERTA and resultado.asiento is not None
    assert any("Línea 1: descuento condicionado («Descuento por pronto pago»)" in m for m in resultado.motivos_alerta)


def test_h_el_redondeo_sin_cuenta_va_a_alerta_sin_asiento(catalogo):
    resultado = clasificar(_factura("h_redondeo.xml"), catalogo)
    assert resultado.estado is EstadoTransaccion.EN_ALERTA and resultado.asiento is None
    assert any("Redondeo del total a pagar (PayableRoundingAmount) de $ 4:" in m for m in resultado.motivos_alerta)


@pytest.mark.parametrize(
    ("cambios", "texto"),
    [
        (
            {
                "ajustes_pie": (AjusteValor(True, Decimal("1000.00"), "Flete"),),
                "cargos_globales": Decimal("1000.00"),
                "total_a_pagar": Decimal("596000.00"),
            },
            "Cargo al pie de $ 1.000 (Flete)",
        ),
        (
            {"anticipo": Decimal("95000.00"), "total_a_pagar": Decimal("500000.00")},
            "Anticipo (PrepaidAmount) de $ 95.000:",
        ),
    ],
)
def test_cargos_al_pie_y_anticipos_sin_cuenta_van_a_alerta_sin_asiento(catalogo, cambios, texto):
    factura = replace(_factura("d_servicios_iva.xml"), **cambios)
    assert verificar_cuadre(factura) == []
    resultado = clasificar(factura, catalogo)
    assert resultado.asiento is None
    assert any(texto in m for m in resultado.motivos_alerta)


def test_e_el_inc_sin_cuenta_en_el_catalogo_va_a_alerta_sin_asiento(catalogo):
    sin_inc = CatalogoPUC([c for c in catalogo.cuentas if c.codigo != "241010"], list(catalogo.reglas))
    resultado = clasificar(_factura("e_inc.xml"), sin_inc)
    assert resultado.estado is EstadoTransaccion.EN_ALERTA and resultado.asiento is None
    assert any(
        "impuesto nacional al consumo (INC) por $ 8.000 y el catálogo no tiene cuenta" in m
        and "agregue en data/puc/roles_cuentas.csv la línea «inc,241010»" in m
        for m in resultado.motivos_alerta
    )


def test_e_con_la_cuenta_241010_en_el_catalogo_el_inc_se_registra(catalogo):
    assert catalogo.existe("241010")  # data/puc/cuentas_ventas.csv
    _, partidas = _asiento(catalogo, _factura("e_inc.xml"))
    assert partidas == [
        ("1105", D, Decimal("108000.00"), "Cobro factura FV-6B-E"),
        ("4140", C, Decimal("100000.00"), "Ingreso por venta"),
        ("241010", C, Decimal("8000.00"), "INC 8 %"),
    ]


def test_otro_tributo_va_a_alerta_sin_asiento(catalogo):
    factura = _factura("d_servicios_iva.xml")
    linea = replace(factura.lineas[0], impuestos=(*factura.lineas[0].impuestos, Impuesto("03", Decimal("1000.00"))))
    factura = replace(
        factura,
        lineas=(linea,),
        impuestos=(*factura.impuestos, Impuesto("03", Decimal("1000.00"))),
        total_a_pagar=Decimal("596000.00"),
    )
    resultado = clasificar(factura, catalogo)
    assert resultado.asiento is None
    assert any("tributo con código 03 por $ 1.000:" in m for m in resultado.motivos_alerta)


RETENCIONES = [
    ("170502", D, Decimal("40000.00"), "Retención en la fuente 4 %"),
    ("171004", D, Decimal("28500.00"), "Retención de IVA 15 %"),
    ("171010", D, Decimal("9660.00"), "Retención de ICA 0.966 %"),
]


def test_f_retenciones_en_contado_se_registran_y_el_banco_recibe_el_neto(catalogo):
    resultado, partidas = _asiento(catalogo, _factura("f_retenciones_contado.xml"))
    assert partidas == [
        ("1110", D, Decimal("1111840.00"), "Cobro factura FV-6B-F"),
        *RETENCIONES,
        ("4155", C, Decimal("1000000.00"), "Ingreso por venta"),
        ("24100502", C, Decimal("190000.00"), "IVA 19 % venta de servicios"),
    ]
    assert resultado.estado is EstadoTransaccion.APROBADA_AUTOMATICA


def test_g_retenciones_a_credito_por_defecto_se_registran_al_recaudo(catalogo):
    _, partidas = _asiento(catalogo, _factura("g_retenciones_credito.xml"))
    assert partidas == [
        ("1308", D, Decimal("1190000.00"), "Cobro factura FV-6B-G"),
        ("4155", C, Decimal("1000000.00"), "Ingreso por venta"),
        ("24100502", C, Decimal("190000.00"), "IVA 19 % venta de servicios"),
    ]


def test_g_retenciones_a_credito_con_registrar_se_registran_al_facturar(catalogo):
    resultado = clasificar(_factura("g_retenciones_credito.xml"), catalogo, retenciones_a_credito=True)
    partidas = [(p.cuenta, p.naturaleza.value, p.valor, p.descripcion) for p in resultado.asiento.partidas]
    assert partidas[:4] == [("1308", D, Decimal("1111840.00"), "Cobro factura FV-6B-G"), *RETENCIONES]


def test_una_retencion_desconocida_va_a_alerta_sin_asiento(catalogo):
    factura = replace(_factura("f_retenciones_contado.xml"), retenciones=(Impuesto("99", Decimal("100.00")),))
    resultado = clasificar(factura, catalogo)
    assert resultado.asiento is None
    assert any("retención con código 99 por $ 100:" in m for m in resultado.motivos_alerta)


def test_retenciones_en_credito_en_la_configuracion(monkeypatch, tmp_path):
    from agente.config import Settings

    monkeypatch.chdir(tmp_path)  # sin .env
    monkeypatch.delenv("RETENCIONES_EN_CREDITO", raising=False)
    assert Settings().retenciones_en_credito == "al_recaudo"
    monkeypatch.setenv("RETENCIONES_EN_CREDITO", "Registrar")
    assert Settings().retenciones_en_credito == "registrar"
    monkeypatch.setenv("RETENCIONES_EN_CREDITO", "siempre")
    with pytest.raises(ValueError, match="RETENCIONES_EN_CREDITO"):
        Settings()


@pytest.mark.parametrize(
    ("valor", "cobro"), [("al_recaudo", Decimal("1190000.00")), ("registrar", Decimal("1111840.00"))]
)
def test_la_clasificacion_usa_retenciones_en_credito(monkeypatch, catalogo, valor, cobro):
    from agente.application.clasificar_con_nlp import clasificar_hibrido
    from agente.config import get_settings

    monkeypatch.setenv("RETENCIONES_EN_CREDITO", valor)
    get_settings.cache_clear()
    try:
        resultado = clasificar_hibrido(_factura("g_retenciones_credito.xml"), catalogo, usar_nlp=False)
    finally:
        get_settings.cache_clear()  # las demás pruebas, con la configuración de siempre
    assert resultado.asiento.partidas[0].valor == cobro
