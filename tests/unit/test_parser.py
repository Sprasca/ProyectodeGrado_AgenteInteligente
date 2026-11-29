import re
from decimal import Decimal
from pathlib import Path

import pytest

from agente.domain.enums import CondicionPago
from agente.infrastructure.dian.parser import ParserUBLError, parsear_xml

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def test_parsea_factura_comercio():
    xml = (FIXTURES / "factura_comercio_contado.xml").read_text(encoding="utf-8")
    factura = parsear_xml(xml)

    assert factura.numero == "FV-1001"
    assert factura.tipo_documento == "01"
    assert factura.es_venta is True
    assert factura.condicion_pago is CondicionPago.CONTADO
    assert factura.medio_pago == "10"
    assert len(factura.lineas) == 1
    assert "mercancía" in factura.lineas[0].descripcion.lower()
    assert factura.total_a_pagar == Decimal("119000.00")
    assert any(i.codigo == "01" for i in factura.impuestos)


def test_xml_invalido_lanza_error():
    with pytest.raises(ParserUBLError):
        parsear_xml("<no-es-factura></no-es-factura>")


def test_attached_document_extrae_igual_que_invoice_directo():
    directo = parsear_xml((FIXTURES / "factura_comercio_contado.xml").read_bytes())
    adjunto = parsear_xml((FIXTURES / "attached_document_comercio.xml").read_bytes())

    assert adjunto == directo
    assert adjunto.numero == "FV-1001"  # el del Invoice embebido, no el ID del contenedor
    assert adjunto.total_a_pagar == Decimal("119000.00")


def test_xml_sin_numero_recibe_numero_provisional():
    xml = (FIXTURES / "factura_comercio_contado.xml").read_text(encoding="utf-8")
    factura = parsear_xml(xml.replace("<cbc:ID>FV-1001</cbc:ID>", ""))
    assert re.fullmatch(r"SIN-NUMERO-[0-9a-f]{8}", factura.numero)
    assert factura.tiene_numero_provisional
    assert not parsear_xml(xml).tiene_numero_provisional


def test_attached_document_sin_invoice_lanza_error():
    xml = """<?xml version="1.0" encoding="UTF-8"?>
<AttachedDocument xmlns="urn:oasis:names:specification:ubl:schema:xsd:AttachedDocument-2"
    xmlns:cac="urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2"
    xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2">
  <cbc:ID>AD-VACIO</cbc:ID>
  <cac:Attachment>
    <cac:ExternalReference>
      <cbc:Description>Documento sin factura embebida</cbc:Description>
    </cac:ExternalReference>
  </cac:Attachment>
</AttachedDocument>"""
    with pytest.raises(ParserUBLError, match="no contiene un Invoice"):
        parsear_xml(xml)


# --- CUFE (cbc:UUID) ------------------------------------------------------------------------------

CUFE = "a" * 32 + "b" * 32 + "c" * 32  # 96 caracteres, como un SHA-384 en hexadecimal


def _con_cufe(xml: str) -> str:
    """Agrega cbc:UUID al Invoice (también al que viene embebido en un AttachedDocument)."""
    return xml.replace(
        "<cbc:ID>FV-1001</cbc:ID>", f'<cbc:ID>FV-1001</cbc:ID><cbc:UUID schemeName="CUFE-SHA384">{CUFE}</cbc:UUID>'
    )


def test_extrae_el_cufe_del_invoice():
    xml = _con_cufe((FIXTURES / "factura_comercio_contado.xml").read_text(encoding="utf-8"))
    assert parsear_xml(xml).cufe == CUFE


def test_extrae_el_cufe_del_invoice_dentro_de_attached_document():
    adjunto = _con_cufe((FIXTURES / "attached_document_comercio.xml").read_text(encoding="utf-8"))
    assert "<AttachedDocument" in adjunto and CUFE in adjunto
    factura = parsear_xml(adjunto)
    assert factura.cufe == CUFE
    assert factura.numero == "FV-1001"


def test_sin_cbc_uuid_el_cufe_es_none():
    assert parsear_xml((FIXTURES / "factura_comercio_contado.xml").read_bytes()).cufe is None
    assert parsear_xml((FIXTURES / "attached_document_comercio.xml").read_bytes()).cufe is None


def test_cbc_uuid_vacio_es_none():
    xml = (FIXTURES / "factura_comercio_contado.xml").read_text(encoding="utf-8").replace(
        "<cbc:ID>FV-1001</cbc:ID>", "<cbc:ID>FV-1001</cbc:ID><cbc:UUID>  </cbc:UUID>"
    )
    assert parsear_xml(xml).cufe is None


# --- Fase 6B: descuentos, cargos, impuestos por línea, retenciones, redondeo -------------------------------

FASE_6B = FIXTURES / "fase6b"


def _6b(nombre):
    return parsear_xml((FASE_6B / nombre).read_bytes())


def test_lee_el_descuento_de_la_linea_y_su_impuesto():
    f = _6b("a_descuento_linea.xml")
    (linea,) = f.lineas
    assert linea.valor_linea == Decimal("90000.00")  # LineExtensionAmount: ya neto del descuento
    (ajuste,) = linea.ajustes
    assert (ajuste.es_cargo, ajuste.valor, ajuste.motivo) == (False, Decimal("10000.00"), "Descuento comercial")
    assert not ajuste.condicionado
    assert linea.descuento == Decimal("10000.00")
    (iva,) = linea.impuestos
    assert (iva.codigo, iva.valor, iva.porcentaje, iva.base) == (
        "01",
        Decimal("17100.00"),
        Decimal("19.00"),
        Decimal("90000.00"),
    )


def test_lee_el_descuento_al_pie():
    f = _6b("b_descuento_pie.xml")
    (ajuste,) = f.ajustes_pie
    assert (ajuste.es_cargo, ajuste.valor) == (False, Decimal("5000.00"))
    assert not ajuste.condicionado  # "no condicionado"
    assert f.descuento_global == Decimal("5000.00")
    assert f.total_a_pagar == Decimal("233000.00")


def test_lee_varias_tarifas_de_iva_y_la_linea_exenta():
    f = _6b("c_iva_tarifas.xml")
    assert [(i.porcentaje, i.valor) for i in f.impuestos] == [
        (Decimal("19.00"), Decimal("19000.00")),
        (Decimal("5.00"), Decimal("10000.00")),
        (Decimal("0.00"), Decimal("0.00")),
    ]
    assert [linea.impuestos[0].porcentaje for linea in f.lineas] == [Decimal("19.00"), Decimal("5.00"), Decimal("0.00")]


def test_lee_las_retenciones_informadas():
    f = _6b("f_retenciones_contado.xml")
    assert [(r.codigo, r.valor, r.base) for r in f.retenciones] == [
        ("06", Decimal("40000.00"), Decimal("1000000.00")),
        ("05", Decimal("28500.00"), Decimal("190000.00")),
        ("07", Decimal("9660.00"), Decimal("1000000.00")),
    ]
    assert f.total_a_pagar == Decimal("1190000.00")  # PayableAmount no descuenta las retenciones
    assert f.condicion_pago is CondicionPago.CONTADO
    assert _6b("g_retenciones_credito.xml").condicion_pago is CondicionPago.CREDITO


def test_lee_el_redondeo_y_el_inc():
    f = _6b("h_redondeo.xml")
    assert (f.redondeo, f.total_con_impuestos, f.total_a_pagar) == (
        Decimal("4.00"),
        Decimal("9996.00"),
        Decimal("10000.00"),
    )
    assert [(i.codigo, i.valor) for i in _6b("e_inc.xml").impuestos] == [("04", Decimal("8000.00"))]


def test_sin_estos_elementos_quedan_vacios():
    f = parsear_xml((FIXTURES / "factura_comercio_contado.xml").read_bytes())
    assert (f.ajustes_pie, f.retenciones, f.redondeo, f.anticipo) == ((), (), Decimal("0"), Decimal("0"))
    assert (f.lineas[0].ajustes, f.lineas[0].impuestos) == ((), ())


@pytest.mark.parametrize(
    ("motivo", "condicionado"),
    [
        ("Descuento comercial", False),
        ("Descuento no condicionado", False),
        ("Descuento condicionado al volumen", True),
        ("Descuento por pronto pago", True),
    ],
)
def test_reconoce_el_descuento_condicionado_por_su_motivo(motivo, condicionado):
    from agente.domain.factura import AjusteValor

    assert AjusteValor(False, Decimal("1"), motivo).condicionado is condicionado
    assert AjusteValor(True, Decimal("1"), motivo).condicionado is False  # un cargo nunca
