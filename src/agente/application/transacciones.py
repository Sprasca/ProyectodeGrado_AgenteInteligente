"""Casos de uso de las transacciones: consultarlas (RF08) y resolverlas (RF05: aprobar, corregir, rechazar).

Las reglas (estados permitidos, motivo mínimo, asiento balanceado, cuentas del catálogo vigente) son del dominio
y el repositorio las aplica en la misma transacción de base de datos que el cambio y su evento de trazabilidad.
La API y la interfaz web llaman a estos casos de uso, nunca al repositorio.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Sequence
from dataclasses import dataclass

from ..domain.asiento import Partida
from ..domain.documento import DocumentoOriginal
from ..domain.enums import EstadoTransaccion
from ..domain.factura import Factura
from ..domain.notificaciones import aviso_sin_trazabilidad, causa_transaccion_sin_trazabilidad
from ..domain.transacciones import CriteriosBusqueda
from . import dependencias
from .puertos.errores import RepositorioNoDisponibleError
from .puertos.notificaciones import RepositorioNotificaciones
from .puertos.transacciones import EventoTransaccion, RepositorioTransacciones, TransaccionRegistrada

log = logging.getLogger("agente.transacciones")


def listar_transacciones(
    repositorio: RepositorioTransacciones, estado: EstadoTransaccion | None = None
) -> list[TransaccionRegistrada]:
    return repositorio.listar(estado)


def contar_alertas(repositorio: RepositorioTransacciones) -> int:
    """Cuántas transacciones esperan la revisión del contador (en alerta). Solo lee."""
    return len(repositorio.listar(EstadoTransaccion.EN_ALERTA))


def buscar_transacciones(
    repositorio: RepositorioTransacciones, criterios: CriteriosBusqueda, limite: int | None = None
) -> list[TransaccionRegistrada]:
    """RF08: por rango de fechas de la factura, jornada, estado, cuenta PUC y adquirente (ver CriteriosBusqueda)."""
    return repositorio.buscar(criterios, limite)


def obtener_transaccion(
    repositorio: RepositorioTransacciones, id_transaccion: uuid.UUID
) -> TransaccionRegistrada | None:
    return repositorio.obtener(id_transaccion)


def documento_original(repositorio: RepositorioTransacciones, id_transaccion: uuid.UUID) -> DocumentoOriginal | None:
    """El archivo tal como se recibió (None si no se guardó). TransaccionNoEncontradaError si no existe."""
    return repositorio.documento(id_transaccion)


def factura_del_documento(repositorio: RepositorioTransacciones, id_transaccion: uuid.UUID) -> Factura | None:
    """
    El documento original leído como factura (para mostrarla legible: número, emisor, adquirente, líneas,
    impuestos, retenciones y total), con el mismo lector de la recepción. None si no se guardó el documento.
    TransaccionNoEncontradaError si no existe; los errores del lector si el documento ya no se puede leer.
    """
    documento = repositorio.documento(id_transaccion)
    if documento is None:
        return None
    return dependencias.leer_documento(documento.contenido, documento.tipo)


@dataclass(frozen=True)
class Trazabilidad:
    eventos: list[EventoTransaccion]
    aviso: str | None = None  # RF08 situación 2: la inconsistencia, si la transacción no tiene eventos


def consultar_trazabilidad(
    repositorio: RepositorioTransacciones, notificaciones: RepositorioNotificaciones, id_transaccion: uuid.UUID
) -> Trazabilidad:
    """
    RF08 paso 4. Toda transacción registrada tiene al menos su evento RECIBIDA; si no tiene ninguno (situación 2),
    la consulta lleva el aviso de la inconsistencia y se crea una alerta técnica para el ADMIN, una sola abierta
    por transacción. Si la notificación no se puede registrar, la consulta responde igual con el aviso.
    TransaccionNoEncontradaError si no existe.
    """
    eventos = repositorio.eventos(id_transaccion)
    if eventos:
        return Trazabilidad(eventos)
    transaccion = repositorio.obtener(id_transaccion)
    numero = transaccion.numero_factura if transaccion is not None else str(id_transaccion)
    jornada = transaccion.fecha_jornada if transaccion is not None else None
    try:
        notificaciones.registrar(causa_transaccion_sin_trazabilidad(id_transaccion, numero, jornada))
    except RepositorioNoDisponibleError as exc:
        log.error("No se pudo registrar la alerta técnica de la transacción %s sin trazabilidad: %s", numero, exc)
    log.error("La transacción %s (factura %s) no tiene eventos de trazabilidad.", id_transaccion, numero)
    return Trazabilidad(eventos, aviso_sin_trazabilidad(numero))


def aprobar_transaccion(
    repositorio: RepositorioTransacciones, id_transaccion: uuid.UUID, *, usuario_id: int, motivo: str | None = None
) -> TransaccionRegistrada:
    """EN_ALERTA con asiento → APROBADA_CONTADOR (RF05 paso 6)."""
    return repositorio.aprobar(id_transaccion, usuario_id=usuario_id, motivo=motivo)


def corregir_transaccion(
    repositorio: RepositorioTransacciones,
    id_transaccion: uuid.UUID,
    partidas: Sequence[Partida],
    *,
    motivo: str,
    usuario_id: int,
) -> TransaccionRegistrada:
    """Reemplaza el asiento (balanceado y con cuentas del catálogo vigente) → CORREGIDA_CONTADOR (RF05 pasos 6-7)."""
    return repositorio.corregir(id_transaccion, partidas, motivo=motivo, usuario_id=usuario_id)


def rechazar_transaccion(
    repositorio: RepositorioTransacciones, id_transaccion: uuid.UUID, *, motivo: str, usuario_id: int
) -> TransaccionRegistrada:
    """EN_ALERTA o APROBADA_AUTOMATICA → RECHAZADA (final), con motivo de al menos 10 caracteres."""
    return repositorio.rechazar(id_transaccion, motivo=motivo, usuario_id=usuario_id)
