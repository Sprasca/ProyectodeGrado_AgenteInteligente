"""Cómo se muestran los datos en la interfaz web: pesos, fechas y horas de Colombia, y textos en español.

- Pesos con separador de miles y sin decimales si no los hay: $ 1.190.000 (o $ 1.190.000,50).
- Fechas y horas en America/Bogota: 29/11/2026 y 29/11/2026 14:05.
- Cada estado, rol o tipo con su nombre en español (ETIQUETAS), nunca el código interno.

leer_pesos() hace lo contrario de pesos() con lo que escribe el contador; la misma regla está en estatico/app.js
para el cuadre en pantalla.
"""

from __future__ import annotations

import re
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from enum import Enum
from typing import Any

from ...domain.enums import (
    AccionHistorial,
    CanalRecepcion,
    ClaseNotificacion,
    CondicionPago,
    EstadoLinea,
    EstadoReporte,
    EstadoTransaccion,
    Naturaleza,
    Rol,
    TipoEvento,
    TipoNotificacion,
    TipoReporte,
)
from ...domain.factura import (
    CODIGO_ICA,
    CODIGO_INC,
    CODIGO_IVA,
    CODIGO_RETE_FUENTE,
    CODIGO_RETE_ICA,
    CODIGO_RETE_IVA,
)
from ...domain.jornada import ZONA_COLOMBIA

CENTAVO = Decimal("0.01")

ETIQUETAS: dict[Enum, str] = {
    EstadoTransaccion.APROBADA_AUTOMATICA: "Aprobada automáticamente",
    EstadoTransaccion.EN_ALERTA: "En alerta",
    EstadoTransaccion.EN_COLA_LLM: "En clasificación",
    EstadoTransaccion.APROBADA_CONTADOR: "Aprobada por el contador",
    EstadoTransaccion.CORREGIDA_CONTADOR: "Corregida por el contador",
    EstadoTransaccion.RECHAZADA: "Rechazada",
    EstadoReporte.CONSOLIDADO: "Consolidado",
    EstadoReporte.EXPORTADO: "Exportado",
    EstadoReporte.ANULADO: "Anulado",
    TipoReporte.PARCIAL: "Parcial",
    TipoReporte.CIERRE: "Cierre",
    Rol.CONTADOR: "Contador",
    Rol.AUXILIAR: "Auxiliar contable",
    Rol.ADMIN: "Administrador",
    Naturaleza.DEBITO: "Débito",
    Naturaleza.CREDITO: "Crédito",
    CondicionPago.CONTADO: "Contado",
    CondicionPago.CREDITO: "Crédito",
    CanalRecepcion.API: "Carga manual",
    CanalRecepcion.CARPETA: "Recepción automática",
    EstadoLinea.CLASIFICADA: "Clasificada por una regla",
    EstadoLinea.CLASIFICADA_LLM: "Sugerida por el modelo de lenguaje",
    EstadoLinea.SIN_REGLA: "Sin regla",
    EstadoLinea.AMBIGUA: "Ambigua (varias reglas)",
    TipoEvento.RECIBIDA: "Recibida",
    TipoEvento.CLASIFICADA: "Clasificada",
    TipoEvento.APROBADA: "Aprobada",
    TipoEvento.CORREGIDA: "Corregida",
    TipoEvento.RECHAZADA: "Rechazada",
    TipoEvento.CONSOLIDADA: "Incluida en un reporte",
    TipoEvento.LIBERADA: "Liberada (reporte anulado)",
    TipoEvento.EXPORTADA: "Exportada al ERP",
    AccionHistorial.CREAR: "Creada",
    AccionHistorial.EDITAR: "Editada",
    AccionHistorial.ACTIVAR: "Activada",
    AccionHistorial.DESACTIVAR: "Desactivada",
    ClaseNotificacion.CONTABLE: "Contable",
    ClaseNotificacion.TECNICA: "Técnica",
    TipoNotificacion.TRANSACCION_EN_ALERTA: "Transacción en alerta",
    TipoNotificacion.CONSOLIDACION_BLOQUEADA: "Consolidación bloqueada",
    TipoNotificacion.REPORTE_DISPONIBLE: "Reporte disponible",
    TipoNotificacion.FACTURA_DUPLICADA: "Factura duplicada",
    TipoNotificacion.DESCUADRE: "Descuadre",
    TipoNotificacion.EXPORTACION_FALLIDA: "Exportación fallida",
    TipoNotificacion.JORNADA_SIN_CIERRE: "Jornada sin cierre",
    TipoNotificacion.ARCHIVO_NO_RECIBIDO: "Archivo no recibido",
    TipoNotificacion.DIRECTORIO_NO_DISPONIBLE: "Carpeta de entrada no disponible",
    TipoNotificacion.ERROR_RECEPCION: "Error al recibir un archivo",
    TipoNotificacion.CORREO_NO_ENVIADO: "Correo no enviado",
    TipoNotificacion.LLM_NO_DISPONIBLE: "Modelo de lenguaje no disponible",
}

# Tributos y retenciones de la factura, por su código DIAN (ver agente.domain.factura).
TRIBUTOS = {
    CODIGO_IVA: "IVA",
    CODIGO_ICA: "ICA",
    CODIGO_INC: "Impuesto al consumo",
    CODIGO_RETE_IVA: "Retención de IVA",
    CODIGO_RETE_FUENTE: "Retención en la fuente",
    CODIGO_RETE_ICA: "Retención de ICA",
}


def etiqueta(valor: Any) -> str:
    """El nombre en español de un estado, rol o tipo. Lo que no está en ETIQUETAS se muestra tal cual."""
    if valor is None:
        return ""
    return ETIQUETAS.get(valor, str(valor)) if isinstance(valor, Enum) else str(valor)


def tributo(codigo: str) -> str:
    return TRIBUTOS.get(codigo, f"Tributo {codigo}")


def _miles(entero: int) -> str:
    return f"{entero:,}".replace(",", ".")


def pesos(valor: Any) -> str:
    """Decimal('1190000') → '$ 1.190.000'; Decimal('1190000.5') → '$ 1.190.000,50'; None → ''."""
    if valor is None or valor == "":
        return ""
    numero = Decimal(str(valor)).quantize(CENTAVO, rounding=ROUND_HALF_UP)
    signo = "-" if numero < 0 else ""
    entero, centavos = divmod(abs(numero) * 100, 100)
    texto = f"{signo}$ {_miles(int(entero))}"
    return f"{texto},{int(centavos):02d}" if centavos else texto


def numero(valor: Any) -> str:
    """Una cantidad con separador de miles y coma decimal, sin ceros de sobra: 1.500 o 2,5."""
    if valor is None:
        return ""
    texto = f"{Decimal(str(valor)).normalize():f}"
    entero, _, decimales = texto.partition(".")
    signo = "-" if entero.startswith("-") else ""
    entero = _miles(int(entero.lstrip("-") or "0"))
    return f"{signo}{entero},{decimales}" if decimales else f"{signo}{entero}"


def porcentaje(valor: Any, *, fraccion: bool = False) -> str:
    """19 → '19 %'; con fraccion=True, 0.85 → '85 %' (la confianza va de 0 a 1)."""
    if valor is None or valor == "":
        return ""
    cifra = Decimal(str(valor)) * (100 if fraccion else 1)
    return f"{numero(cifra.quantize(CENTAVO, rounding=ROUND_HALF_UP))} %"


def _a_colombia(momento: datetime) -> datetime:
    # Las fechas sin zona salen de la base en UTC.
    return (momento if momento.tzinfo else momento.replace(tzinfo=UTC)).astimezone(ZONA_COLOMBIA)


def fecha(valor: date | datetime | str | None) -> str:
    """'29/11/2026'. Un datetime se pasa antes a la hora de Colombia."""
    if valor is None or valor == "":
        return ""
    if isinstance(valor, str):
        valor = date.fromisoformat(valor)
    if isinstance(valor, datetime):
        valor = _a_colombia(valor)
    return f"{valor:%d/%m/%Y}"


def fecha_hora(valor: datetime | str | None) -> str:
    """'29/11/2026 14:05', en hora de Colombia."""
    if valor is None or valor == "":
        return ""
    if isinstance(valor, str):
        valor = datetime.fromisoformat(valor)
    return f"{_a_colombia(valor):%d/%m/%Y %H:%M}"


def hora(valor: Any) -> str:
    return f"{valor:%H:%M}" if valor is not None else ""


_SOLO_DIGITOS_Y_SEPARADORES = re.compile(r"^-?[\d.,]+$")


def leer_pesos(texto: str | None) -> Decimal:
    """
    Lo que escribe el contador, en formato colombiano: '1.190.000', '1190000', '1.190.000,50' o '1190000,5'.
    La coma es el separador decimal. Sin coma, un punto seguido de exactamente tres dígitos separa miles
    ('1.190' son mil ciento noventa); con otra cantidad de dígitos es decimal ('1190.5'). Se aceptan '$' y espacios.
    ValueError (en español) si no es un valor en pesos con hasta dos decimales.
    """
    limpio = (texto or "").replace("$", "").replace(" ", "").replace(" ", "")
    if not limpio or not _SOLO_DIGITOS_Y_SEPARADORES.match(limpio):
        raise ValueError(f"«{texto}» no es un valor en pesos (por ejemplo, 1.190.000 o 1.190.000,50).")
    if "," in limpio:
        entero, _, decimales = limpio.rpartition(",")
        if "," in entero:
            raise ValueError(f"«{texto}» tiene más de una coma decimal.")
        normal = entero.replace(".", "") + "." + decimales
    else:
        grupos = limpio.split(".")
        if len(grupos) > 1 and all(len(g) == 3 for g in grupos[1:]):
            normal = "".join(grupos)
        elif len(grupos) <= 2:
            normal = limpio
        else:
            raise ValueError(f"«{texto}» no es un valor en pesos (por ejemplo, 1.190.000 o 1.190.000,50).")
    try:
        valor = Decimal(normal)
    except InvalidOperation:
        raise ValueError(f"«{texto}» no es un valor en pesos (por ejemplo, 1.190.000 o 1.190.000,50).") from None
    if valor != valor.quantize(CENTAVO):
        raise ValueError(f"«{texto}» tiene más de dos decimales.")
    return valor


def para_editar(valor: Any) -> str:
    """El valor tal como se escribe en un campo del formulario: 1.190.000 o 1.190.000,50 (sin '$')."""
    return pesos(valor).replace("$ ", "")


FILTROS = {
    "pesos": pesos,
    "numero": numero,
    "porcentaje": porcentaje,
    "fecha": fecha,
    "fecha_hora": fecha_hora,
    "hora": hora,
    "etiqueta": etiqueta,
    "tributo": tributo,
    "para_editar": para_editar,
}
