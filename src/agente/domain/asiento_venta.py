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
from decimal import ROUND_HALF_UP, Decimal

from .asiento import Partida
from .enums import CondicionPago, Naturaleza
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
from .puc import ARCHIVO_ROLES, NOMBRES_TRIBUTO, CatalogoPUC, linea_roles, rol_tributo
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


def _agregue(rol: str, sugerencia: str = "<cuenta>") -> str:
    """La instrucción para el contador: la línea exacta de roles_cuentas.csv que asigna la cuenta al rol."""
    return f"agregue en {ARCHIVO_ROLES} la línea «{linea_roles(rol, sugerencia)}»"


def _nombre_tributo(codigo: str) -> str:
    nombre = NOMBRES_TRIBUTO.get(codigo)
    return f"el tributo con código {codigo}" + (f" ({nombre})" if nombre else "")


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


# --- lectura de los descuentos --------------------------------------------------------------------------------

# Diferencia admitida entre el valor de una línea y la base de su IVA (redondeos del emisor).
TOLERANCIA_BASE = Decimal("1")


@dataclass(frozen=True)
class LecturaDescuentos:
    """
    Cómo informa la factura los descuentos de sus líneas cuando también trae descuento al pie.

    repetido: el emisor informa el valor de cada línea ANTES de su descuento y repite al pie la suma de los
    descuentos de las líneas (por ejemplo, algunos almacenes de cadena). El descuento se cuenta una sola vez.
    motivo: los valores no coinciden con ninguna de las dos lecturas (o no hay cómo distinguirlas): no se adivina.
    """

    repetido: bool = False
    motivo: str | None = None


def _base_iva(linea) -> Decimal | None:
    """La base del IVA de la línea (TaxableAmount), o None si la línea no informa IVA con base."""
    bases = [i.base for i in linea.impuestos if i.codigo == CODIGO_IVA and i.base is not None]
    return sum(bases, CERO) if bases else None


def leer_descuentos(factura: Factura) -> LecturaDescuentos:
    """
    Solo aplica si la factura tiene descuento al pie y alguna línea con descuento. Dos lecturas:

    - la de la DIAN: el valor de la línea ya es neto de su descuento, así que coincide con la base de su IVA;
    - descuento repetido: el valor de la línea menos su descuento coincide con la base de su IVA y la suma de los
      descuentos de las líneas es igual al descuento al pie.

    La comparación admite TOLERANCIA_BASE. Una línea sin IVA no se puede comparar con su base: no es evidencia ni
    a favor ni en contra. Si solo una lectura coincide, esa es la de la factura; si ninguna, o las dos (no hay
    evidencia), el motivo deja la factura sin asiento.
    """
    if not factura.descuento_global:
        return LecturaDescuentos()
    con_descuento = [linea for linea in factura.lineas if linea.descuento]
    if not con_descuento:
        return LecturaDescuentos()
    suma = sum((linea.descuento for linea in con_descuento), CERO)
    evidencia = [(linea, base) for linea in factura.lineas if (base := _base_iva(linea)) is not None]
    neta = all(abs(linea.valor_linea - base) <= TOLERANCIA_BASE for linea, base in evidencia)
    repetida = suma == factura.descuento_global and all(
        abs(linea.valor_linea - linea.descuento - base) <= TOLERANCIA_BASE for linea, base in evidencia
    )
    if neta and not repetida:
        return LecturaDescuentos()
    if repetida and not neta:
        return LecturaDescuentos(repetido=True)
    if neta and repetida:
        return LecturaDescuentos(
            motivo=(
                f"El descuento al pie de {pesos(factura.descuento_global)} es igual a la suma de los descuentos de "
                "las líneas y las líneas con descuento no informan IVA para comparar su valor con su base: no se "
                "puede saber si el descuento al pie repite los de las líneas o es otro descuento. Revise la factura "
                "(decisión del contador)."
            )
        )
    detalle = "; ".join(
        f"línea {linea.id}: valor {pesos(linea.valor_linea)}, descuento {pesos(linea.descuento)}, base del IVA "
        f"{pesos(base)}"
        for linea, base in evidencia
        if abs(linea.valor_linea - base) > TOLERANCIA_BASE
    )
    return LecturaDescuentos(
        motivo=(
            "Los descuentos de la factura no coinciden con ninguna lectura: ni el valor de las líneas es neto de su "
            "descuento (igual a la base del IVA) ni el descuento al pie "
            f"({pesos(factura.descuento_global)}) repite los de las líneas (suman {pesos(suma)}) con el valor de las "
            f"líneas antes del descuento. {detalle[:1].upper() + detalle[1:]}. Revise la factura: el agente no "
            "adivina cuál es el ingreso (decisión del contador)."
        )
    )


def _repartir(total: Decimal, pesos_por_tramo: list[Decimal]) -> list[Decimal]:
    """
    Reparte total en proporción a pesos_por_tramo, redondeado a la precisión de total (pesos o centavos). El último
    tramo absorbe el redondeo, para que la suma sea exactamente total.
    """
    cuanto = Decimal(1).scaleb(min(total.as_tuple().exponent, 0))  # type: ignore[arg-type]
    suma = sum(pesos_por_tramo, CERO)
    tramos: list[Decimal] = []
    for peso in pesos_por_tramo[:-1]:
        tramos.append((total * peso / suma).quantize(cuanto, rounding=ROUND_HALF_UP) if suma else CERO)
    tramos.append(total - sum(tramos, CERO))
    return tramos


# --- el asiento ---------------------------------------------------------------------------------------------


def armar_asiento(
    factura: Factura, catalogo: CatalogoPUC, cuentas: Mapping[str, str], retenciones_a_credito: bool = False
) -> PropuestaAsiento:
    """
    cuentas: la cuenta de ingreso de cada línea clasificada (por id de línea). Las líneas sin cuenta no entran:
    el asiento no cuadrará y AsientoContable lo dirá. CuentaNoExisteError si falta una cuenta que se necesita.

    Las cuentas por rol salen del catálogo (roles_cuentas.csv o las preferencias). Si un importe necesita un rol
    sin cuenta, la factura queda sin asiento y el motivo dice la línea exacta que hay que agregar en
    roles_cuentas.csv.

    - Débito: caja, bancos o clientes (según la condición de pago y la cuenta de ingreso de mayor valor) por el
      total a pagar.
    - Crédito: el ingreso de cada línea en su cuenta.
    - Descuento comercial de una línea: el ingreso va bruto y el descuento al débito de la cuenta de descuentos de su
      tipo: 4175 (rol descuentos_ventas) para bienes, la del rol descuentos_ventas_servicios (417510) para
      servicios. Sin cuenta para servicios, la línea de servicios va neta.
    - Descuento al pie: a 4175 si todas las líneas son de bienes; a descuentos_ventas_servicios si son de
      servicios; si mezcla, se reparte entre las dos en proporción al ingreso de cada tipo (el último tramo, el de
      servicios, absorbe el redondeo). Con servicios y sin cuenta para ellos: sin asiento.
    - Descuento repetido (leer_descuentos): el valor de la línea ya es bruto, el descuento se cuenta una sola vez
      (el de la línea) y el asiento lleva un aviso. Si los descuentos no coinciden con ninguna lectura: sin asiento.
    - Un descuento condicionado (pronto pago, volumen) deja la factura EN_ALERTA: nace cuando se cumple la
      condición (530530, 530535), no en la factura.
    - IVA: en la cuenta de IVA por venta de bienes (24100501) o de servicios (24100502) según la cuenta de ingreso
      de la línea, una partida por tarifa. Las líneas exentas o excluidas no generan partida.
    - INC: en la cuenta del rol "inc" (241010). Otro tributo: en la del rol tributo_<código> (tributo_34 IBUA,
      tributo_35 ICUI...); sin cuenta, sin asiento.
    - Retenciones informadas (WithholdingTaxTotal): al débito de 170502 (renta), 171004 (IVA) y 171010 (ICA),
      y el cobro por el total menos las retenciones. En contado siempre; a crédito solo si retenciones_a_credito
      (RETENCIONES_EN_CREDITO=registrar); si no, el cliente queda por el total y se registran al recaudo.
    - Cargos al pie (rol cargos_pie): al crédito. Anticipos (rol anticipos_clientes): al débito, porque el cliente
      ya los pagó. Redondeo (rol redondeo): al crédito si suma al total, al débito si resta. Sin cuenta, sin asiento.
    """
    bloqueos: list[str] = []
    avisos: list[str] = []
    credito = _Partidas()
    debito_descuentos = _Partidas()
    debito_otros = _Partidas()
    ingresos: dict[str, Decimal] = {}
    ingreso_por_tipo = {True: CERO, False: CERO}  # neto de bienes (True) y de servicios (False)
    cuenta_descuento_servicios = catalogo.cuenta_de_rol("descuentos_ventas_servicios")

    lectura = leer_descuentos(factura)
    if lectura.motivo:
        bloqueos.append(lectura.motivo)
    descuento_pie = CERO if lectura.repetido else factura.descuento_global
    if lectura.repetido:
        avisos.append(
            f"El descuento al pie de {pesos(factura.descuento_global)} repite los descuentos de las líneas: el emisor "
            "informa el valor de cada línea antes de su descuento. El descuento se contó una sola vez (el de cada "
            "línea) y el ingreso va bruto. Revise el asiento propuesto (decisión del contador)."
        )

    for linea in factura.lineas:
        cuenta = cuentas.get(linea.id)
        if cuenta is None:
            continue
        bienes = catalogo.es_ingreso_de_bienes(cuenta)
        neto = linea.valor_linea - linea.descuento if lectura.repetido else linea.valor_linea
        ingresos[cuenta] = ingresos.get(cuenta, CERO) + neto
        ingreso_por_tipo[bienes] += neto
        cuenta_descuento = None
        if linea.descuento:
            cuenta_descuento = catalogo.resolver("descuentos_ventas") if bienes else cuenta_descuento_servicios
        descuento = linea.descuento if cuenta_descuento else CERO
        credito.sumar(cuenta, Naturaleza.CREDITO, neto + descuento, "Ingreso por venta")
        if cuenta_descuento and descuento:
            debito_descuentos.sumar(cuenta_descuento, Naturaleza.DEBITO, descuento, "Descuento comercial en la línea")
        avisos += [_aviso_condicionado(f"Línea {linea.id}", a) for a in linea.ajustes if a.condicionado]

    if descuento_pie:
        hay_servicios = any(not catalogo.es_ingreso_de_bienes(c) for c in cuentas.values())
        hay_bienes = any(catalogo.es_ingreso_de_bienes(c) for c in cuentas.values())
        if not hay_servicios:
            debito_descuentos.sumar(
                catalogo.resolver("descuentos_ventas"), Naturaleza.DEBITO, descuento_pie, "Descuento comercial al pie"
            )
        elif cuenta_descuento_servicios is None:
            bloqueos.append(
                f"Descuento al pie de {pesos(descuento_pie)} en una factura con servicios: el rol "
                "«descuentos_ventas_servicios» no tiene cuenta (decisión del contador). Para registrarlo, "
                f"{_agregue('descuentos_ventas_servicios', '417510')} (la cuenta debe estar en el catálogo)."
            )
        elif not hay_bienes:
            debito_descuentos.sumar(
                cuenta_descuento_servicios, Naturaleza.DEBITO, descuento_pie, "Descuento comercial al pie"
            )
        else:
            bienes, servicios = _repartir(descuento_pie, [ingreso_por_tipo[True], ingreso_por_tipo[False]])
            cuenta_bienes = catalogo.resolver("descuentos_ventas")
            debito_descuentos.sumar(cuenta_bienes, Naturaleza.DEBITO, bienes, "Descuento comercial al pie (bienes)")
            debito_descuentos.sumar(
                cuenta_descuento_servicios, Naturaleza.DEBITO, servicios, "Descuento comercial al pie (servicios)"
            )
    avisos += [_aviso_condicionado("Al pie", a) for a in factura.ajustes_pie if a.condicionado]
    bloqueos += _importes_del_pie(factura, catalogo, credito, debito_otros)

    # Impuestos: por línea si la factura los informa por línea; si no, los de la factura. El IVA de la factura
    # solo se puede asignar si todas las líneas son del mismo tipo (bienes o servicios).
    sin_cuenta: dict[str, Decimal] = {}  # código de tributo → valor sin cuenta

    def registrar(imp: Impuesto, bienes: bool) -> None:
        if not imp.valor:
            return  # exenta o excluida: sin partida
        if imp.codigo == CODIGO_IVA:
            descripcion = f"IVA{_porcentaje(imp.porcentaje)} {_tipo(bienes)}"
            credito.sumar(catalogo.cuenta_iva(bienes), Naturaleza.CREDITO, imp.valor, descripcion)
            return
        if imp.codigo == CODIGO_INC:
            cuenta, descripcion = catalogo.cuenta_de_rol("inc"), f"INC{_porcentaje(imp.porcentaje)}"
        else:
            nombre = NOMBRES_TRIBUTO.get(imp.codigo, f"Tributo {imp.codigo}").split(",")[0]
            cuenta = catalogo.cuenta_de_rol(rol_tributo(imp.codigo))
            descripcion = f"{nombre}{_porcentaje(imp.porcentaje)}"
        if cuenta is None:
            sin_cuenta[imp.codigo] = sin_cuenta.get(imp.codigo, CERO) + imp.valor
        else:
            credito.sumar(cuenta, Naturaleza.CREDITO, imp.valor, descripcion)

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
    for codigo, valor in sorted(sin_cuenta.items()):
        if codigo == CODIGO_INC:
            bloqueos.append(
                f"La factura trae impuesto nacional al consumo (INC) por {pesos(valor)} y el catálogo no tiene "
                "cuenta para él: el rol «inc» no tiene cuenta (decisión del contador). Para registrarlo, "
                f"{_agregue('inc', '241010')} (241010 Impuesto nacional al consumo, CREDITO, en "
                "data/puc/cuentas_ventas.csv)."
            )
        else:
            rol = rol_tributo(codigo)
            bloqueos.append(
                f"La factura trae {_nombre_tributo(codigo)} por {pesos(valor)}: el rol «{rol}» no tiene cuenta "
                f"(decisión del contador). Para registrarlo, {_agregue(rol)} con la cuenta que decida el contador "
                "(debe estar en el catálogo)."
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
    partidas = (
        debito.partidas()
        + retenciones.partidas()
        + debito_otros.partidas()
        + debito_descuentos.partidas()
        + credito.partidas()
    )
    return PropuestaAsiento(tuple(partidas), tuple(bloqueos), tuple(avisos))


def _aviso_condicionado(donde: str, ajuste: AjusteValor) -> str:
    return (
        f"{donde}: descuento condicionado («{ajuste.motivo}») por {pesos(ajuste.valor)}. Un descuento condicionado "
        "(pronto pago, volumen) nace cuando se cumple la condición (530530, 530535), no en la factura: revise el "
        "asiento propuesto (decisión del contador)."
    )


def _importes_del_pie(factura: Factura, catalogo: CatalogoPUC, credito: _Partidas, debito: _Partidas) -> list[str]:
    """
    Cargos al pie, anticipos y redondeo: a la cuenta de su rol (cargos_pie, anticipos_clientes, redondeo). Sin
    cuenta, el motivo (el contador decide cómo registrarlos y dónde).
    """
    motivos = []
    if factura.cargos_globales:
        cargos = "; ".join(a.motivo for a in factura.ajustes_pie if a.es_cargo and a.motivo)
        detalle = f" ({cargos})" if cargos else ""
        if cuenta := catalogo.cuenta_de_rol("cargos_pie"):
            credito.sumar(cuenta, Naturaleza.CREDITO, factura.cargos_globales, f"Cargo al pie{detalle}")
        else:
            motivos.append(
                f"Cargo al pie de {pesos(factura.cargos_globales)}{detalle}: el rol «cargos_pie» no tiene cuenta "
                f"(decisión del contador). Para registrarlo, {_agregue('cargos_pie')}."
            )
    if factura.anticipo:
        if cuenta := catalogo.cuenta_de_rol("anticipos_clientes"):
            debito.sumar(cuenta, Naturaleza.DEBITO, factura.anticipo, "Anticipo del cliente aplicado")
        else:
            motivos.append(
                f"Anticipo (PrepaidAmount) de {pesos(factura.anticipo)}: el rol «anticipos_clientes» no tiene cuenta "
                f"para cruzar los anticipos de clientes (decisión del contador; candidata: 290505 De clientes). Para "
                f"registrarlo, {_agregue('anticipos_clientes')}."
            )
    if factura.redondeo:
        if cuenta := catalogo.cuenta_de_rol("redondeo"):
            if factura.redondeo > 0:
                credito.sumar(cuenta, Naturaleza.CREDITO, factura.redondeo, "Redondeo del total a pagar")
            else:
                debito.sumar(cuenta, Naturaleza.DEBITO, -factura.redondeo, "Redondeo del total a pagar")
        else:
            motivos.append(
                f"Redondeo del total a pagar (PayableRoundingAmount) de {pesos(factura.redondeo)}: el rol «redondeo» "
                f"no tiene cuenta (decisión del contador). Para registrarlo, {_agregue('redondeo')}."
            )
    return motivos
