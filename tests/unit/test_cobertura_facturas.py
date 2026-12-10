"""Cobertura de facturas reales comunes: cuentas por rol (roles_cuentas.csv), descuentos en venta de servicios,
descuento repetido al pie, tributos con rol propio (IBUA, ICUI) y una factura bien formada que no cambia.

Todas las facturas son sintéticas: el emisor y el adquirente son inventados. Reproducen la ESTRUCTURA de facturas
reales (valores y forma de informar los descuentos), nunca sus datos.
"""

from __future__ import annotations

import re
import shutil
from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from agente.domain.asiento import AsientoContable
from agente.domain.asiento_venta import armar_asiento, leer_descuentos, verificar_cuadre
from agente.domain.clasificador import clasificar
from agente.domain.enums import CondicionPago, EstadoTransaccion, Naturaleza
from agente.domain.errors import RolesCuentasInvalidosError
from agente.domain.factura import AjusteValor, Factura, Impuesto, LineaFactura, Tercero
from agente.domain.puc import CatalogoPUC, CuentaPUC, ReglaIngreso
from agente.infrastructure.dian.parser import parsear_xml
from agente.infrastructure.roles_cuentas import catalogo_desde_csv, leer_roles_cuentas

RAIZ = Path(__file__).resolve().parents[2]
PUC = RAIZ / "data" / "puc"
D, C = "DEBITO", "CREDITO"
EMISOR = Tercero("900000001", "Almacén Sintético de Prueba SAS")
ADQUIRENTE = Tercero("222222222222", "Consumidor Ficticio")


@pytest.fixture
def con_roles() -> CatalogoPUC:
    """El catálogo de data/puc con los roles de data/puc/roles_cuentas.csv (inc 241010, servicios 417510)."""
    return catalogo_desde_csv(PUC)


def _sin_rol(catalogo: CatalogoPUC, rol: str) -> CatalogoPUC:
    roles = {r: c for r, c in catalogo.roles.items() if r != rol}
    return CatalogoPUC(list(catalogo.cuentas), list(catalogo.reglas), roles)


def _con(catalogo: CatalogoPUC, cuentas: list[CuentaPUC] = (), **roles: str) -> CatalogoPUC:
    return CatalogoPUC([*catalogo.cuentas, *cuentas], list(catalogo.reglas), {**catalogo.roles, **roles})


def _partidas(propuesta) -> list[tuple[str, str, Decimal]]:
    assert not propuesta.bloqueos, propuesta.bloqueos
    AsientoContable(propuesta.partidas)  # cuadra (débitos = créditos)
    return [(p.cuenta, p.naturaleza.value, p.valor) for p in propuesta.partidas]


def _iva(valor: str, base: str, porcentaje: str = "19") -> Impuesto:
    return Impuesto("01", Decimal(valor), Decimal(porcentaje), Decimal(base))


def _factura(lineas, impuestos, *, total, descuento_pie="0", medio_pago="10", numero="SINT-1", **extra) -> Factura:
    subtotal = sum((linea.valor_linea for linea in lineas), Decimal("0"))
    descuento = Decimal(descuento_pie)
    ajustes_pie = (AjusteValor(False, descuento, "Descuento"),) if descuento else ()
    return Factura(
        numero=numero,
        fecha=date(2026, 12, 10),
        tipo_documento="01",
        moneda="COP",
        emisor=EMISOR,
        adquirente=ADQUIRENTE,
        condicion_pago=CondicionPago.CONTADO,
        medio_pago=medio_pago,
        lineas=tuple(lineas),
        impuestos=tuple(impuestos),
        subtotal_lineas=subtotal,
        descuento_global=descuento,
        cargos_globales=Decimal("0"),
        base_gravable=subtotal - descuento,
        total_con_impuestos=Decimal(total) + descuento,
        total_a_pagar=Decimal(total),
        ajustes_pie=ajustes_pie,
        **extra,
    )


# --- La estructura de la factura del almacén de cadena: descuento de línea repetido al pie ---------------------

_XML_REPETIDO = """<?xml version="1.0" encoding="UTF-8"?>
<Invoice xmlns="urn:oasis:names:specification:ubl:schema:xsd:Invoice-2"
         xmlns:cac="urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2"
         xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2">
  <cbc:ID>SINT-REP-1</cbc:ID>
  <cbc:IssueDate>2026-12-10</cbc:IssueDate>
  <cbc:InvoiceTypeCode>01</cbc:InvoiceTypeCode>
  <cbc:DocumentCurrencyCode>COP</cbc:DocumentCurrencyCode>
  <cac:AccountingSupplierParty><cac:Party><cac:PartyTaxScheme>
    <cbc:RegistrationName>Almacén Sintético de Prueba SAS</cbc:RegistrationName>
    <cbc:CompanyID>900000001</cbc:CompanyID>
  </cac:PartyTaxScheme></cac:Party></cac:AccountingSupplierParty>
  <cac:AccountingCustomerParty><cac:Party><cac:PartyTaxScheme>
    <cbc:RegistrationName>Consumidor Ficticio</cbc:RegistrationName>
    <cbc:CompanyID>222222222222</cbc:CompanyID>
  </cac:PartyTaxScheme></cac:Party></cac:AccountingCustomerParty>
  <cac:PaymentMeans><cbc:ID>1</cbc:ID><cbc:PaymentMeansCode>31</cbc:PaymentMeansCode></cac:PaymentMeans>
  <cac:AllowanceCharge>
    <cbc:ChargeIndicator>false</cbc:ChargeIndicator><cbc:Amount currencyID="COP">2081.00</cbc:Amount>
  </cac:AllowanceCharge>
  <cac:TaxTotal>
    <cbc:TaxAmount currencyID="COP">1186.00</cbc:TaxAmount>
    <cac:TaxSubtotal>
      <cbc:TaxableAmount currencyID="COP">6241.00</cbc:TaxableAmount>
      <cbc:TaxAmount currencyID="COP">1186.00</cbc:TaxAmount>
      <cac:TaxCategory>
        <cbc:Percent>19.00</cbc:Percent><cac:TaxScheme><cbc:ID>01</cbc:ID></cac:TaxScheme></cac:TaxCategory>
    </cac:TaxSubtotal>
  </cac:TaxTotal>
  <cac:TaxTotal>
    <cbc:TaxAmount currencyID="COP">73.00</cbc:TaxAmount>
    <cac:TaxSubtotal>
      <cbc:TaxableAmount currencyID="COP">1830.00</cbc:TaxableAmount>
      <cbc:TaxAmount currencyID="COP">73.00</cbc:TaxAmount>
      <cac:TaxCategory>
        <cbc:Percent>4.00</cbc:Percent><cac:TaxScheme><cbc:ID>04</cbc:ID></cac:TaxScheme></cac:TaxCategory>
    </cac:TaxSubtotal>
  </cac:TaxTotal>
  <cac:LegalMonetaryTotal>
    <cbc:LineExtensionAmount currencyID="COP">8323.00</cbc:LineExtensionAmount>
    <cbc:TaxExclusiveAmount currencyID="COP">6241.00</cbc:TaxExclusiveAmount>
    <cbc:TaxInclusiveAmount currencyID="COP">9582.00</cbc:TaxInclusiveAmount>
    <cbc:AllowanceTotalAmount currencyID="COP">2081.00</cbc:AllowanceTotalAmount>
    <cbc:PayableAmount currencyID="COP">7501.00</cbc:PayableAmount>
  </cac:LegalMonetaryTotal>
  {lineas}
</Invoice>"""

_LINEA = """<cac:InvoiceLine>
    <cbc:ID>{id}</cbc:ID><cbc:InvoicedQuantity>1</cbc:InvoicedQuantity>
    <cbc:LineExtensionAmount currencyID="COP">{valor}</cbc:LineExtensionAmount>
    {descuento}
    <cac:TaxTotal>
      <cbc:TaxAmount currencyID="COP">{iva}</cbc:TaxAmount>
      <cac:TaxSubtotal>
        <cbc:TaxableAmount currencyID="COP">{base}</cbc:TaxableAmount>
        <cbc:TaxAmount currencyID="COP">{iva}</cbc:TaxAmount>
        <cac:TaxCategory>
          <cbc:Percent>19.00</cbc:Percent><cac:TaxScheme><cbc:ID>01</cbc:ID></cac:TaxScheme></cac:TaxCategory>
      </cac:TaxSubtotal>
    </cac:TaxTotal>
    <cac:TaxTotal>
      <cbc:TaxAmount currencyID="COP">{inc}</cbc:TaxAmount>
      <cac:TaxSubtotal>
        <cbc:TaxableAmount currencyID="COP">{base_inc}</cbc:TaxableAmount>
        <cbc:TaxAmount currencyID="COP">{inc}</cbc:TaxAmount>
        <cac:TaxCategory>
          <cbc:Percent>4.00</cbc:Percent><cac:TaxScheme><cbc:ID>04</cbc:ID></cac:TaxScheme></cac:TaxCategory>
      </cac:TaxSubtotal>
    </cac:TaxTotal>
    <cac:Item><cbc:Description>Recarga de datos de prueba</cbc:Description></cac:Item>
  </cac:InvoiceLine>"""

_DESCUENTO_LINEA = """<cac:AllowanceCharge>
      <cbc:ChargeIndicator>false</cbc:ChargeIndicator><cbc:Amount currencyID="COP">2081.00</cbc:Amount>
    </cac:AllowanceCharge>"""


def _factura_repetida() -> Factura:
    """Dos líneas de 4.162 y 4.161, descuento de 2.081 en la línea 2 repetido al pie, IVA 19 % e INC 4 %."""
    lineas = _LINEA.format(
        id=1, valor="4162.00", descuento="", iva="791.00", base="4161.00", inc="49.00", base_inc="1220.00"
    )
    lineas += _LINEA.format(
        id=2, valor="4161.00", descuento=_DESCUENTO_LINEA, iva="395.00", base="2080.00", inc="24.00", base_inc="610.00"
    )
    return parsear_xml(_XML_REPETIDO.format(lineas=lineas).encode("utf-8"))


def test_la_factura_con_descuento_repetido_cuadra_con_lo_que_informa_y_se_lee_como_repetida():
    factura = _factura_repetida()
    assert verificar_cuadre(factura) == []
    assert leer_descuentos(factura).repetido


def test_descuento_repetido_en_servicios_4145_el_descuento_una_sola_vez_en_417510(con_roles):
    propuesta = armar_asiento(_factura_repetida(), con_roles, {"1": "4145", "2": "4145"})
    assert _partidas(propuesta) == [
        ("1110", D, Decimal("7501.00")),
        ("417510", D, Decimal("2081.00")),
        ("4145", C, Decimal("8323.00")),
        ("24100502", C, Decimal("1186.00")),
        ("241010", C, Decimal("73.00")),
    ]
    (aviso,) = propuesta.avisos
    assert "El descuento al pie de $ 2.081 repite los descuentos de las líneas" in aviso


def test_descuento_repetido_en_bienes_4135_el_descuento_una_sola_vez_en_4175(con_roles):
    propuesta = armar_asiento(_factura_repetida(), con_roles, {"1": "4135", "2": "4135"})
    assert _partidas(propuesta) == [
        ("1110", D, Decimal("7501.00")),
        ("4175", D, Decimal("2081.00")),
        ("4135", C, Decimal("8323.00")),
        ("24100501", C, Decimal("1186.00")),
        ("241010", C, Decimal("73.00")),
    ]


def test_descuento_repetido_por_la_clasificacion_queda_en_alerta_con_el_asiento_propuesto(con_roles):
    regla = ReglaIngreso("R-PRUEBA-RECARGA", "4145", ("recarga",))
    catalogo = CatalogoPUC(list(con_roles.cuentas), [regla], con_roles.roles)
    resultado = clasificar(_factura_repetida(), catalogo)
    assert resultado.estado is EstadoTransaccion.EN_ALERTA and resultado.asiento is not None
    assert resultado.asiento.total_debitos == resultado.asiento.total_creditos == Decimal("9582.00")
    assert any("repite los descuentos de las líneas" in m for m in resultado.motivos_alerta)


def test_descuento_repetido_sin_cuenta_de_servicios_el_ingreso_de_servicios_va_neto(con_roles):
    catalogo = _sin_rol(con_roles, "descuentos_ventas_servicios")
    partidas = _partidas(armar_asiento(_factura_repetida(), catalogo, {"1": "4145", "2": "4145"}))
    assert ("4145", C, Decimal("6242.00")) in partidas  # 4.162 + (4.161 − 2.081), sin el descuento al pie
    assert not [p for p in partidas if p[0] in ("417510", "4175")]


def test_una_linea_sin_iva_no_es_evidencia_ni_a_favor_ni_en_contra(con_roles):
    factura = _factura_repetida()
    sin_iva = LineaFactura("3", "Bolsa de prueba", Decimal("1"), Decimal("777.00"))  # valor sin base con qué comparar
    factura = replace(
        factura,
        lineas=(*factura.lineas, sin_iva),
        subtotal_lineas=factura.subtotal_lineas + sin_iva.valor_linea,
        total_a_pagar=factura.total_a_pagar + sin_iva.valor_linea,
    )
    assert verificar_cuadre(factura) == []
    assert leer_descuentos(factura).repetido


def test_si_los_descuentos_no_coinciden_con_ninguna_lectura_queda_sin_asiento(con_roles):
    factura = _factura_repetida()  # el descuento de línea (2.081) ya no es igual al del pie (2.000)
    factura = replace(
        factura,
        descuento_global=Decimal("2000.00"),
        ajustes_pie=(AjusteValor(False, Decimal("2000.00")),),
        total_a_pagar=Decimal("7582.00"),
    )
    assert verificar_cuadre(factura) == []
    propuesta = armar_asiento(factura, con_roles, {"1": "4145", "2": "4145"})
    assert propuesta.partidas == ()
    (motivo,) = propuesta.bloqueos
    assert "no coinciden con ninguna lectura" in motivo
    assert "Línea 2: valor $ 4.161, descuento $ 2.081, base del IVA $ 2.080" in motivo


def test_sin_iva_para_comparar_y_descuentos_iguales_al_del_pie_no_se_adivina(con_roles):
    lineas = [
        LineaFactura("1", "Producto A", Decimal("1"), Decimal("10000"), (AjusteValor(False, Decimal("1000")),)),
        LineaFactura("2", "Producto B", Decimal("1"), Decimal("5000")),
    ]
    factura = _factura(lineas, [], total="14000", descuento_pie="1000")
    propuesta = armar_asiento(factura, con_roles, {"1": "4135", "2": "4135"})
    assert propuesta.partidas == ()
    assert "no se puede saber si el descuento al pie repite los de las líneas" in propuesta.bloqueos[0]


# --- Control: la estructura de una factura bien formada (valor de línea ya neto) no cambia ---------------------


def test_factura_bien_formada_con_descuento_por_linea_no_cambia(con_roles):
    lineas = [
        LineaFactura("1", "Producto sin IVA", Decimal("1"), Decimal("19160"), (AjusteValor(False, Decimal("4790")),)),
        LineaFactura(
            "2",
            "Producto con IVA",
            Decimal("1"),
            Decimal("27945.38"),
            (AjusteValor(False, Decimal("3105.04")),),
            (_iva("5309.62", "27945.38"),),
        ),
    ]
    factura = _factura(lineas, [_iva("5309.62", "27945.38")], total="52415", medio_pago="10")
    assert verificar_cuadre(factura) == []
    assert leer_descuentos(factura).repetido is False and leer_descuentos(factura).motivo is None
    propuesta = armar_asiento(factura, con_roles, {"1": "4135", "2": "4135"})
    assert _partidas(propuesta) == [
        ("1105", D, Decimal("52415")),
        ("4175", D, Decimal("7895.04")),
        ("4135", C, Decimal("55000.42")),
        ("24100501", C, Decimal("5309.62")),
    ]
    assert propuesta.avisos == ()


# --- Descuentos en venta de servicios (rol descuentos_ventas_servicios) ----------------------------------------


def test_el_descuento_de_una_linea_de_servicios_va_bruto_y_a_417510(con_roles):
    descuento = (AjusteValor(False, Decimal("10000")),)
    linea = LineaFactura("1", "Servicio", Decimal("1"), Decimal("90000"), descuento, (_iva("17100", "90000"),))
    factura = _factura([linea], [_iva("17100", "90000")], total="107100")
    assert _partidas(armar_asiento(factura, con_roles, {"1": "4170"})) == [
        ("1105", D, Decimal("107100")),
        ("417510", D, Decimal("10000")),
        ("4170", C, Decimal("100000")),
        ("24100502", C, Decimal("17100")),
    ]


def test_el_descuento_al_pie_de_una_factura_solo_de_servicios_va_a_417510(con_roles):
    linea = LineaFactura("1", "Servicio", Decimal("1"), Decimal("100000"), (), (_iva("19000", "100000"),))
    factura = _factura([linea], [_iva("19000", "100000")], total="114000", descuento_pie="5000")
    partidas = _partidas(armar_asiento(factura, con_roles, {"1": "4145"}))
    assert ("417510", D, Decimal("5000")) in partidas and ("4145", C, Decimal("100000")) in partidas


def test_el_descuento_al_pie_de_una_factura_mixta_se_reparte_y_cuadra_al_peso(con_roles):
    lineas = [
        LineaFactura("1", "Producto", Decimal("1"), Decimal("100000"), (), (_iva("19000", "100000"),)),
        LineaFactura("2", "Servicio", Decimal("1"), Decimal("50000"), (), (_iva("9500", "50000"),)),
    ]
    factura = _factura(lineas, [_iva("28500", "150000")], total="168500", descuento_pie="10000")
    assert verificar_cuadre(factura) == []
    partidas = _partidas(armar_asiento(factura, con_roles, {"1": "4135", "2": "4145"}))
    # 10.000 × 100.000 / 150.000 = 6.666,67 → 6.667 (al peso, como el descuento); el último tramo absorbe el resto.
    assert ("4175", D, Decimal("6667")) in partidas
    assert ("417510", D, Decimal("3333")) in partidas
    assert sum(p[2] for p in partidas if p[1] == D) == sum(p[2] for p in partidas if p[1] == C) == Decimal("178500")


def test_el_reparto_en_centavos_tambien_cuadra_exacto(con_roles):
    lineas = [
        LineaFactura("1", "Producto", Decimal("1"), Decimal("1000.00"), (), (_iva("190.00", "1000.00"),)),
        LineaFactura("2", "Servicio", Decimal("1"), Decimal("2000.00"), (), (_iva("380.00", "2000.00"),)),
    ]
    factura = _factura(lineas, [_iva("570.00", "3000.00")], total="3470.00", descuento_pie="100.00")
    partidas = _partidas(armar_asiento(factura, con_roles, {"1": "4135", "2": "4170"}))
    assert ("4175", D, Decimal("33.33")) in partidas and ("417510", D, Decimal("66.67")) in partidas


def test_sin_cuenta_de_servicios_el_descuento_al_pie_con_servicios_dice_la_linea_que_falta(con_roles):
    linea = LineaFactura("1", "Servicio", Decimal("1"), Decimal("100000"), (), (_iva("19000", "100000"),))
    factura = _factura([linea], [_iva("19000", "100000")], total="114000", descuento_pie="5000")
    propuesta = armar_asiento(factura, _sin_rol(con_roles, "descuentos_ventas_servicios"), {"1": "4145"})
    (motivo,) = propuesta.bloqueos
    assert "«descuentos_ventas_servicios»" in motivo
    assert "agregue en data/puc/roles_cuentas.csv la línea «descuentos_ventas_servicios,417510»" in motivo


# --- Tributos con rol propio: IBUA (34) e ICUI (35) ----------------------------------------------------------


@pytest.mark.parametrize(("codigo", "sigla"), [("34", "IBUA"), ("35", "ICUI")])
def test_un_tributo_saludable_sin_cuenta_queda_en_alerta_y_con_la_cuenta_arma_el_asiento(con_roles, codigo, sigla):
    tributo = Impuesto(codigo, Decimal("2000"), Decimal("20"), Decimal("10000"))
    linea = LineaFactura("1", "Producto", Decimal("1"), Decimal("10000"), (), (_iva("1900", "10000"), tributo))
    factura = _factura([linea], [_iva("1900", "10000"), tributo], total="13900")
    assert verificar_cuadre(factura) == []
    regla = ReglaIngreso("R-PRUEBA-PRODUCTO", "4135", ("producto",))

    sin_cuenta = clasificar(factura, CatalogoPUC(list(con_roles.cuentas), [regla], con_roles.roles))
    assert sin_cuenta.estado is EstadoTransaccion.EN_ALERTA and sin_cuenta.asiento is None
    (motivo,) = [m for m in sin_cuenta.motivos_alerta if f"tributo_{codigo}" in m]
    assert f"el tributo con código {codigo} ({sigla}," in motivo
    assert f"agregue en data/puc/roles_cuentas.csv la línea «tributo_{codigo},<cuenta>»" in motivo

    cuenta = CuentaPUC("249595", f"{sigla} por pagar (cuenta de prueba)", Naturaleza.CREDITO)
    base = CatalogoPUC(list(con_roles.cuentas), [regla], con_roles.roles)
    catalogo = _con(base, [cuenta], **{f"tributo_{codigo}": "249595"})
    con_cuenta = clasificar(factura, catalogo)
    assert con_cuenta.estado is EstadoTransaccion.APROBADA_AUTOMATICA, con_cuenta.motivos_alerta
    partidas = [(p.cuenta, p.naturaleza.value, p.valor, p.descripcion) for p in con_cuenta.asiento.partidas]
    assert ("249595", C, Decimal("2000"), f"{sigla} 20 %") in partidas


def test_otro_tributo_sin_nombre_verificado_se_nombra_por_su_codigo(con_roles):
    tributo = Impuesto("22", Decimal("60"))
    linea = LineaFactura("1", "Producto", Decimal("1"), Decimal("10000"), (), (tributo,))
    factura = _factura([linea], [tributo], total="10060")
    (motivo,) = armar_asiento(factura, con_roles, {"1": "4135"}).bloqueos
    assert motivo.startswith("La factura trae el tributo con código 22 por $ 60: el rol «tributo_22» no tiene cuenta")


# --- Redondeo, cargos al pie y anticipos con su rol ----------------------------------------------------------


def _servicio_con(**cambios) -> Factura:
    linea = LineaFactura("1", "Servicio", Decimal("1"), Decimal("100000"), (), (_iva("19000", "100000"),))
    return replace(_factura([linea], [_iva("19000", "100000")], total="119000"), **cambios)


def test_redondeo_cargos_y_anticipos_sin_rol_dicen_la_linea_que_falta(con_roles):
    factura = _servicio_con(
        redondeo=Decimal("4"),
        cargos_globales=Decimal("1000"),
        ajustes_pie=(AjusteValor(True, Decimal("1000"), "Flete"),),
        anticipo=Decimal("20000"),
        total_a_pagar=Decimal("100004"),
    )
    assert verificar_cuadre(factura) == []
    bloqueos = " ".join(armar_asiento(factura, con_roles, {"1": "4145"}).bloqueos)
    for rol in ("cargos_pie", "anticipos_clientes", "redondeo"):
        assert f"agregue en data/puc/roles_cuentas.csv la línea «{rol},<cuenta>»" in bloqueos


def test_redondeo_cargos_y_anticipos_con_rol_arman_el_asiento(con_roles):
    factura = _servicio_con(
        redondeo=Decimal("-4"),
        cargos_globales=Decimal("1000"),
        ajustes_pie=(AjusteValor(True, Decimal("1000"), "Flete"),),
        anticipo=Decimal("20000"),
        total_a_pagar=Decimal("99996"),
    )
    otros = CuentaPUC("429581", "Ajuste al peso (cuenta de prueba)", Naturaleza.CREDITO)
    catalogo = _con(
        con_roles, [otros], cargos_pie="4145", anticipos_clientes="290505", redondeo="429581"
    )
    partidas = _partidas(armar_asiento(factura, catalogo, {"1": "4145"}))
    assert ("290505", D, Decimal("20000")) in partidas  # el anticipo que el cliente ya pagó
    assert ("429581", D, Decimal("4")) in partidas  # el redondeo que resta del total
    assert ("4145", C, Decimal("100000")) in partidas and ("4145", C, Decimal("1000")) in partidas


# --- roles_cuentas.csv ----------------------------------------------------------------------------------------


def test_roles_cuentas_del_repositorio(con_roles):
    assert con_roles.roles == {"inc": "241010", "descuentos_ventas_servicios": "417510"}
    assert con_roles.resolver("inc") == "241010"
    assert con_roles.cuenta_de_rol("tributo_34") is None and con_roles.cuenta_de_rol("redondeo") is None


def _directorio_puc(tmp_path: Path, roles: str) -> Path:
    for nombre in ("cuentas_ventas.csv", "reglas_ingreso.csv"):
        shutil.copy(PUC / nombre, tmp_path / nombre)
    (tmp_path / "roles_cuentas.csv").write_text(roles, encoding="utf-8")
    return tmp_path


def test_roles_cuentas_apuntando_a_una_cuenta_que_no_existe_falla_con_mensaje_claro(tmp_path):
    directorio = _directorio_puc(tmp_path, "rol,cuenta\ninc,241010\ntributo_34,999999\n")
    with pytest.raises(RolesCuentasInvalidosError) as error:
        catalogo_desde_csv(directorio)
    mensaje = str(error.value)
    assert "data/puc/roles_cuentas.csv no es válido" in mensaje
    assert "el rol 'tributo_34' apunta a la cuenta 999999, que no existe en el catálogo" in mensaje
    assert "«tributo_34,999999»" in mensaje


@pytest.mark.parametrize(
    ("roles", "texto"),
    [
        ("rol,cuenta\ninventado,4135\n", "el rol 'inventado' no existe"),
        ("rol,cuenta\ntributo_04,241010\n", "el tributo 04 tiene su propio rol (inc)"),
        ("rol,cuenta\ninc,241010\ninc,241005\n", "el rol 'inc' está repetido"),
        ("rol,cuenta\ninc,\n", "la línea 2 está incompleta"),
        ("rol;cuenta\ninc;241010\n", "debe tener las columnas rol,cuenta"),
    ],
)
def test_roles_cuentas_invalido(tmp_path, roles, texto):
    with pytest.raises(RolesCuentasInvalidosError, match=re.escape(texto)):
        catalogo_desde_csv(_directorio_puc(tmp_path, roles))


def test_sin_roles_cuentas_se_mantiene_el_comportamiento_actual(tmp_path):
    for nombre in ("cuentas_ventas.csv", "reglas_ingreso.csv"):
        shutil.copy(PUC / nombre, tmp_path / nombre)
    assert leer_roles_cuentas(tmp_path / "roles_cuentas.csv") == {}
    catalogo = catalogo_desde_csv(tmp_path)
    assert catalogo.roles == {} and catalogo.cuenta_de_rol("descuentos_ventas_servicios") is None
    assert catalogo.resolver("inc") == "241010"  # por las preferencias, como siempre


def test_el_arranque_falla_si_roles_cuentas_apunta_a_una_cuenta_inexistente(tmp_path, monkeypatch):
    from agente import composicion
    from agente.config import get_settings
    from agente.interfaces.vigilante import proceso

    directorio = _directorio_puc(tmp_path, "rol,cuenta\nredondeo,999999\n")
    monkeypatch.setenv("FUENTE_CATALOGO", "csv")
    monkeypatch.setenv("DIRECTORIO_PUC", str(directorio))
    get_settings.cache_clear()
    composicion.invalidar_catalogo()
    try:
        with pytest.raises(composicion.CatalogoNoArrancaError, match="El agente no arranca: .*999999"):
            composicion.verificar_catalogo_al_arrancar()
        assert proceso.main(["--una-vez", "--sin-nlp"]) == 1  # el vigilante tampoco arranca
    finally:
        get_settings.cache_clear()
        composicion.invalidar_catalogo()


def test_el_arranque_no_falla_si_la_base_no_responde(monkeypatch):
    from agente import composicion
    from agente.infrastructure.db.transacciones import RepositorioNoDisponibleError

    def caida():
        raise RepositorioNoDisponibleError("sin base")

    monkeypatch.setattr(composicion, "catalogo_por_defecto", caida)
    composicion.verificar_catalogo_al_arrancar()  # la API responde 503 hasta que vuelva, como siempre
