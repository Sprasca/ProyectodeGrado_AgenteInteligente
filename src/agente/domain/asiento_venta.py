"""El asiento de una venta (CU-06): cuadre de la factura con lo que informa y las partidas del asiento.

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
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal

from .asiento import Partida
from .enums import CondicionPago, Naturaleza
from .factura import CODIGO_IVA, MEDIO_PAGO_EFECTIVO, Factura
from .puc import CatalogoPUC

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


# --- el asiento ---------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class PropuestaAsiento:
    """
    partidas: las del asiento (aún sin validar que cuadre: AsientoContable lo hace).
    bloqueos: motivos por los que no se puede proponer el asiento (falta una cuenta en el catálogo...).
    avisos: motivos que dejan la factura EN_ALERTA aunque el asiento se proponga (decisión del contador).
    """

    partidas: tuple[Partida, ...]
    bloqueos: tuple[str, ...] = ()
    avisos: tuple[str, ...] = ()


def _porcentaje(porcentaje: Decimal | None) -> str:
    return "" if porcentaje is None else " " + format(porcentaje.normalize(), "f") + " %"


def _tipo(bienes: bool) -> str:
    return "venta de bienes" if bienes else "venta de servicios"


class _Partidas:
    """Acumula valores por (cuenta, naturaleza, descripción), en el orden en que aparecen."""

    def __init__(self) -> None:
        self._valores: dict[tuple[str, Naturaleza, str], Decimal] = {}

    def sumar(self, cuenta: str, naturaleza: Naturaleza, valor: Decimal, descripcion: str) -> None:
        if valor:
            clave = (cuenta, naturaleza, descripcion)
            self._valores[clave] = self._valores.get(clave, CERO) + valor

    def partidas(self) -> list[Partida]:
        return [Partida(c, n, v, d) for (c, n, d), v in self._valores.items()]


def armar_asiento(factura: Factura, catalogo: CatalogoPUC, cuentas: Mapping[str, str]) -> PropuestaAsiento:
    """
    cuentas: la cuenta de ingreso de cada línea clasificada (por id de línea). Las líneas sin cuenta no entran:
    el asiento no cuadrará y AsientoContable lo dirá. CuentaNoExisteError si falta una cuenta que se necesita.

    - Débito: caja, bancos o clientes (según la condición de pago y la cuenta de ingreso de mayor valor) por el
      total a pagar.
    - Crédito: el ingreso de cada línea en su cuenta.
    - IVA: en la cuenta de IVA por venta de bienes (24100501) o de servicios (24100502) según la cuenta de ingreso
      de la línea, una partida por tarifa. Las líneas exentas o excluidas no generan partida.
    """
    bloqueos: list[str] = []
    credito = _Partidas()
    ingresos: dict[str, Decimal] = {}
    for linea in factura.lineas:
        cuenta = cuentas.get(linea.id)
        if cuenta is None:
            continue
        ingresos[cuenta] = ingresos.get(cuenta, CERO) + linea.valor_linea
        credito.sumar(cuenta, Naturaleza.CREDITO, linea.valor_linea, "Ingreso por venta")

    # IVA: por línea si la factura lo informa por línea; si no, el de la factura, si todas las líneas son del
    # mismo tipo (bienes o servicios).
    if any(linea.impuestos for linea in factura.lineas):
        for linea in factura.lineas:
            cuenta = cuentas.get(linea.id)
            if cuenta is None:
                continue
            bienes = catalogo.es_ingreso_de_bienes(cuenta)
            for imp in linea.impuestos:
                if imp.codigo == CODIGO_IVA:
                    descripcion = f"IVA{_porcentaje(imp.porcentaje)} {_tipo(bienes)}"
                    credito.sumar(catalogo.cuenta_iva(bienes), Naturaleza.CREDITO, imp.valor, descripcion)
    elif ivas := [i for i in factura.impuestos if i.codigo == CODIGO_IVA and i.valor]:
        tipos = {catalogo.es_ingreso_de_bienes(c) for c in cuentas.values()}
        if len(tipos) > 1:
            bloqueos.append(
                "La factura vende bienes y servicios y no informa el IVA de cada línea: no se puede separar entre "
                f"{catalogo.cuenta_iva(True)} (venta de bienes) y {catalogo.cuenta_iva(False)} (venta de servicios)."
            )
        elif tipos:
            bienes = tipos.pop()
            for imp in ivas:
                descripcion = f"IVA{_porcentaje(imp.porcentaje)} {_tipo(bienes)}"
                credito.sumar(catalogo.cuenta_iva(bienes), Naturaleza.CREDITO, imp.valor, descripcion)

    if not ingresos:
        return PropuestaAsiento((), tuple(bloqueos))
    dominante = max(ingresos, key=ingresos.__getitem__)
    cuenta_cobro = catalogo.cuenta_debito_venta(
        a_credito=factura.condicion_pago is CondicionPago.CREDITO,
        efectivo=factura.medio_pago == MEDIO_PAGO_EFECTIVO,
        cuenta_ingreso=dominante,
    )
    debito = _Partidas()
    debito.sumar(cuenta_cobro, Naturaleza.DEBITO, factura.total_a_pagar, f"Cobro factura {factura.numero}")
    return PropuestaAsiento(tuple(debito.partidas() + credito.partidas()), tuple(bloqueos))
