"""El asiento de una venta (CU-06): cuadre de la factura con lo que informa.

Los valores se toman tal como los informa la factura (en Decimal, sin recalcular impuestos ni redondear). Antes
de armar el asiento se comprueba que la factura cuadre consigo misma; si no, va a EN_ALERTA con la diferencia
exacta: nunca se ajusta en silencio (manual, Tabla 8: "Ningún desbalance permitido").

Cuadre (anexo técnico de la DIAN, por confirmar):
    PayableAmount = LineExtensionAmount + impuestos (TaxTotal) − descuentos al pie (AllowanceTotalAmount)
                    + cargos al pie (ChargeTotalAmount) − anticipos (PrepaidAmount) + PayableRoundingAmount
Las retenciones (WithholdingTaxTotal) son informativas: no restan del PayableAmount.
"""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal

from .factura import Factura

CERO = Decimal("0")


def _impuestos_por_codigo(impuestos) -> dict[str, Decimal]:
    totales: dict[str, Decimal] = defaultdict(lambda: CERO)
    for i in impuestos:
        totales[i.codigo] += i.valor
    return dict(totales)


def verificar_cuadre(factura: Factura) -> list[str]:
    """Los motivos por los que la factura no cuadra con lo que informa (vacío si cuadra)."""
    motivos: list[str] = []
    suma_lineas = sum((linea.valor_linea for linea in factura.lineas), CERO)
    if suma_lineas != factura.subtotal_lineas:
        motivos.append(
            f"La factura no cuadra con lo que informa: las líneas suman {suma_lineas}, pero el subtotal "
            f"(LineExtensionAmount) es {factura.subtotal_lineas} (diferencia {factura.subtotal_lineas - suma_lineas})."
        )

    de_la_factura = _impuestos_por_codigo(factura.impuestos)
    if any(linea.impuestos for linea in factura.lineas):
        de_las_lineas = _impuestos_por_codigo(i for linea in factura.lineas for i in linea.impuestos)
        for codigo in sorted(set(de_la_factura) | set(de_las_lineas)):
            en_lineas, en_factura = de_las_lineas.get(codigo, CERO), de_la_factura.get(codigo, CERO)
            if en_lineas != en_factura:
                motivos.append(
                    f"La factura no cuadra con lo que informa: el tributo {codigo} suma {en_lineas} en las líneas y "
                    f"{en_factura} en el total de la factura (diferencia {en_factura - en_lineas})."
                )

    impuestos = sum(de_la_factura.values(), CERO)
    esperado = (
        factura.subtotal_lineas
        + impuestos
        - factura.descuento_global
        + factura.cargos_globales
        - factura.anticipo
        + factura.redondeo
    )
    if esperado != factura.total_a_pagar:
        motivos.append(
            "La factura no cuadra con lo que informa: subtotal "
            f"{factura.subtotal_lineas} + impuestos {impuestos} − descuentos al pie {factura.descuento_global} + "
            f"cargos al pie {factura.cargos_globales} − anticipos {factura.anticipo} + redondeo {factura.redondeo} = "
            f"{esperado}, pero el total a pagar (PayableAmount) es {factura.total_a_pagar} "
            f"(diferencia {factura.total_a_pagar - esperado})."
        )
    return motivos
