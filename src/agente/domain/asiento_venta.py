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
from .errors import CuentaNoExisteError
from .factura import (
    CODIGO_INC,
    CODIGO_IVA,
    CODIGO_RETE_FUENTE,
    CODIGO_RETE_ICA,
    CODIGO_RETE_IVA,
    MEDIO_PAGO_EFECTIVO,
    AjusteValor,
    Factura,
    Impuesto,
)
from .puc import CatalogoPUC
from .texto import pesos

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
            f"La factura no cuadra con lo que informa: las líneas suman {pesos(suma_lineas)}, pero el subtotal "
            f"(LineExtensionAmount) es {pesos(factura.subtotal_lineas)} "
            f"(diferencia {pesos(factura.subtotal_lineas - suma_lineas)})."
        )

    de_la_factura = _impuestos_por_codigo(factura.impuestos)
    if any(linea.impuestos for linea in factura.lineas):
        de_las_lineas = _impuestos_por_codigo(i for linea in factura.lineas for i in linea.impuestos)
        for codigo in sorted(set(de_la_factura) | set(de_las_lineas)):
            en_lineas, en_factura = de_las_lineas.get(codigo, CERO), de_la_factura.get(codigo, CERO)
            if en_lineas != en_factura:
                motivos.append(
                    f"La factura no cuadra con lo que informa: el tributo {codigo} suma {pesos(en_lineas)} en las "
                    f"líneas y {pesos(en_factura)} en el total de la factura "
                    f"(diferencia {pesos(en_factura - en_lineas)})."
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
            f"{pesos(factura.subtotal_lineas)} + impuestos {pesos(impuestos)} − descuentos al pie "
            f"{pesos(factura.descuento_global)} + cargos al pie {pesos(factura.cargos_globales)} − anticipos "
            f"{pesos(factura.anticipo)} + redondeo {pesos(factura.redondeo)} = {pesos(esperado)}, pero el total "
            f"a pagar (PayableAmount) es {pesos(factura.total_a_pagar)} "
            f"(diferencia {pesos(factura.total_a_pagar - esperado)})."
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


# Retenciones informadas en la factura (códigos por confirmar con el anexo técnico): rol en el catálogo y nombre.
_RETENCIONES = {
    CODIGO_RETE_FUENTE: ("retencion_fuente", "Retención en la fuente"),
    CODIGO_RETE_IVA: ("retencion_iva", "Retención de IVA"),
    CODIGO_RETE_ICA: ("retencion_ica", "Retención de ICA"),
}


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

    def total(self) -> Decimal:
        return sum(self._valores.values(), CERO)

    def partidas(self) -> list[Partida]:
        return [Partida(c, n, v, d) for (c, n, d), v in self._valores.items()]


def armar_asiento(
    factura: Factura, catalogo: CatalogoPUC, cuentas: Mapping[str, str], retenciones_a_credito: bool = False
) -> PropuestaAsiento:
    """
    cuentas: la cuenta de ingreso de cada línea clasificada (por id de línea). Las líneas sin cuenta no entran:
    el asiento no cuadrará y AsientoContable lo dirá. CuentaNoExisteError si falta una cuenta que se necesita.

    - Débito: caja, bancos o clientes (según la condición de pago y la cuenta de ingreso de mayor valor) por el
      total a pagar.
    - Crédito: el ingreso de cada línea en su cuenta.
    - Descuento comercial de una línea de bienes: el ingreso va bruto y el descuento al débito de 4175
      (devoluciones, rebajas y descuentos en venta de bienes). Una línea de servicios va neta: el catálogo no tiene
      cuenta de descuentos en venta de servicios. El descuento al pie va a 4175 si todas las líneas son de bienes.
      Un descuento condicionado (pronto pago, volumen) deja la factura EN_ALERTA: nace cuando se cumple la
      condición (530530, 530535), no en la factura.
    - IVA: en la cuenta de IVA por venta de bienes (24100501) o de servicios (24100502) según la cuenta de ingreso
      de la línea, una partida por tarifa. Las líneas exentas o excluidas no generan partida.
    - INC: en la cuenta del rol "inc" (241010, decisión del contador); si el catálogo no la tiene, sin asiento.
      Otro tributo: sin asiento (el agente no lo contabiliza).
    - Retenciones informadas (WithholdingTaxTotal): al débito de 170502 (renta), 171004 (IVA) y 171010 (ICA),
      y el cobro por el total menos las retenciones. En contado siempre; a crédito solo si retenciones_a_credito
      (RETENCIONES_EN_CREDITO=registrar); si no, el cliente queda por el total y se registran al recaudo.
    - Cargos al pie, anticipos y redondeo: el catálogo no tiene cuenta (decisión del contador): sin asiento.
    """
    bloqueos: list[str] = []
    avisos: list[str] = []
    credito = _Partidas()
    debito_descuentos = _Partidas()
    ingresos: dict[str, Decimal] = {}
    for linea in factura.lineas:
        cuenta = cuentas.get(linea.id)
        if cuenta is None:
            continue
        ingresos[cuenta] = ingresos.get(cuenta, CERO) + linea.valor_linea
        descuento = linea.descuento if catalogo.es_ingreso_de_bienes(cuenta) else CERO
        credito.sumar(cuenta, Naturaleza.CREDITO, linea.valor_linea + descuento, "Ingreso por venta")
        if descuento:
            cuenta_descuento = catalogo.resolver("descuentos_ventas")
            debito_descuentos.sumar(cuenta_descuento, Naturaleza.DEBITO, descuento, "Descuento comercial en la línea")
        avisos += [_aviso_condicionado(f"Línea {linea.id}", a) for a in linea.ajustes if a.condicionado]

    if factura.descuento_global:
        if all(catalogo.es_ingreso_de_bienes(c) for c in cuentas.values()):
            cuenta_descuento = catalogo.resolver("descuentos_ventas")
            debito_descuentos.sumar(
                cuenta_descuento, Naturaleza.DEBITO, factura.descuento_global, "Descuento comercial al pie"
            )
        else:
            bloqueos.append(
                f"Descuento al pie de {pesos(factura.descuento_global)} en una factura con servicios: el catálogo no "
                "tiene cuenta de descuentos en venta de servicios (decisión del contador)."
            )
    avisos += [_aviso_condicionado("Al pie", a) for a in factura.ajustes_pie if a.condicionado]
    bloqueos += _importes_sin_cuenta(factura)

    # Impuestos: por línea si la factura los informa por línea; si no, los de la factura. El IVA de la factura
    # solo se puede asignar si todas las líneas son del mismo tipo (bienes o servicios).
    inc_sin_cuenta = CERO
    otros: dict[str, Decimal] = {}

    def registrar(imp: Impuesto, bienes: bool) -> None:
        nonlocal inc_sin_cuenta
        if not imp.valor:
            return  # exenta o excluida: sin partida
        if imp.codigo == CODIGO_IVA:
            descripcion = f"IVA{_porcentaje(imp.porcentaje)} {_tipo(bienes)}"
            credito.sumar(catalogo.cuenta_iva(bienes), Naturaleza.CREDITO, imp.valor, descripcion)
        elif imp.codigo == CODIGO_INC:
            try:
                cuenta_inc = catalogo.resolver("inc")
            except CuentaNoExisteError:
                inc_sin_cuenta += imp.valor
                return
            credito.sumar(cuenta_inc, Naturaleza.CREDITO, imp.valor, f"INC{_porcentaje(imp.porcentaje)}")
        else:
            otros[imp.codigo] = otros.get(imp.codigo, CERO) + imp.valor

    if any(linea.impuestos for linea in factura.lineas):
        for linea in factura.lineas:
            cuenta = cuentas.get(linea.id)
            if cuenta is not None:
                for imp in linea.impuestos:
                    registrar(imp, catalogo.es_ingreso_de_bienes(cuenta))
    else:
        tipos = {catalogo.es_ingreso_de_bienes(c) for c in cuentas.values()}
        for imp in factura.impuestos:
            if imp.codigo == CODIGO_IVA and imp.valor and len(tipos) > 1:
                bloqueos.append(
                    "La factura vende bienes y servicios y no informa el IVA de cada línea: no se puede separar "
                    f"entre {catalogo.cuenta_iva(True)} (venta de bienes) y {catalogo.cuenta_iva(False)} "
                    "(venta de servicios)."
                )
                break
        else:
            for imp in factura.impuestos:
                registrar(imp, next(iter(tipos), True))
    if inc_sin_cuenta:
        bloqueos.append(
            f"La factura trae impuesto nacional al consumo (INC) por {pesos(inc_sin_cuenta)} y el catálogo no tiene "
            "cuenta para él (decisión del contador: por ejemplo, 241010 Impuesto nacional al consumo, de naturaleza "
            "CREDITO, en data/puc/cuentas_ventas.csv)."
        )
    for codigo, valor in sorted(otros.items()):
        bloqueos.append(
            f"La factura trae el tributo con código {codigo} por {pesos(valor)}: el agente no lo contabiliza "
            "(decisión del contador)."
        )

    if not ingresos:
        return PropuestaAsiento((), tuple(bloqueos))
    dominante = max(ingresos, key=ingresos.__getitem__)
    cuenta_cobro = catalogo.cuenta_debito_venta(
        a_credito=factura.condicion_pago is CondicionPago.CREDITO,
        efectivo=factura.medio_pago == MEDIO_PAGO_EFECTIVO,
        cuenta_ingreso=dominante,
    )
    retenciones = _Partidas()
    if factura.retenciones and (factura.condicion_pago is not CondicionPago.CREDITO or retenciones_a_credito):
        for retencion in factura.retenciones:
            if not retencion.valor:
                continue
            rol = _RETENCIONES.get(retencion.codigo)
            if rol is None:
                bloqueos.append(
                    f"La factura informa una retención con código {retencion.codigo} por {pesos(retencion.valor)}: el "
                    "agente no la contabiliza (decisión del contador)."
                )
                continue
            descripcion = f"{rol[1]}{_porcentaje(retencion.porcentaje)}"
            retenciones.sumar(catalogo.resolver(rol[0]), Naturaleza.DEBITO, retencion.valor, descripcion)
    if bloqueos:
        return PropuestaAsiento((), tuple(bloqueos), tuple(avisos))
    debito = _Partidas()
    cobro = factura.total_a_pagar - retenciones.total()
    debito.sumar(cuenta_cobro, Naturaleza.DEBITO, cobro, f"Cobro factura {factura.numero}")
    partidas = debito.partidas() + retenciones.partidas() + debito_descuentos.partidas() + credito.partidas()
    return PropuestaAsiento(tuple(partidas), tuple(bloqueos), tuple(avisos))


def _aviso_condicionado(donde: str, ajuste: AjusteValor) -> str:
    return (
        f"{donde}: descuento condicionado («{ajuste.motivo}») por {pesos(ajuste.valor)}. Un descuento condicionado "
        "(pronto pago, volumen) nace cuando se cumple la condición (530530, 530535), no en la factura: revise el "
        "asiento propuesto (decisión del contador)."
    )


def _importes_sin_cuenta(factura: Factura) -> list[str]:
    """Importes de la factura sin cuenta en el catálogo del experto: el contador decide cómo registrarlos."""
    motivos = []
    if factura.cargos_globales:
        cargos = "; ".join(a.motivo for a in factura.ajustes_pie if a.es_cargo and a.motivo)
        detalle = f" ({cargos})" if cargos else ""
        motivos.append(
            f"Cargo al pie de {pesos(factura.cargos_globales)}{detalle}: el catálogo no tiene cuenta para los cargos "
            "al pie (decisión del contador)."
        )
    if factura.anticipo:
        motivos.append(
            f"Anticipo (PrepaidAmount) de {pesos(factura.anticipo)}: el catálogo no tiene una cuenta definida para "
            "cruzar los anticipos de clientes (decisión del contador; candidata: 290505 De clientes)."
        )
    if factura.redondeo:
        motivos.append(
            f"Redondeo del total a pagar (PayableRoundingAmount) de {pesos(factura.redondeo)}: el catálogo no tiene "
            "cuenta para el redondeo (decisión del contador)."
        )
    return motivos
