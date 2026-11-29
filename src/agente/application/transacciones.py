"""Casos de uso de las transacciones: consultarlas (RF08) y resolverlas (RF05: aprobar, corregir, rechazar).

Las reglas (estados permitidos, motivo mínimo, asiento balanceado, cuentas del catálogo vigente) son del dominio
y el repositorio las aplica en la misma transacción de base de datos que el cambio y su evento de trazabilidad.
La API y la interfaz web llaman a estos casos de uso, nunca al repositorio.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence

from ..domain.asiento import Partida
from ..domain.documento import DocumentoOriginal
from ..domain.enums import EstadoTransaccion
from .puertos.transacciones import EventoTransaccion, RepositorioTransacciones, TransaccionRegistrada


def listar_transacciones(
    repositorio: RepositorioTransacciones, estado: EstadoTransaccion | None = None
) -> list[TransaccionRegistrada]:
    return repositorio.listar(estado)


def obtener_transaccion(
    repositorio: RepositorioTransacciones, id_transaccion: uuid.UUID
) -> TransaccionRegistrada | None:
    return repositorio.obtener(id_transaccion)


def documento_original(repositorio: RepositorioTransacciones, id_transaccion: uuid.UUID) -> DocumentoOriginal | None:
    """El archivo tal como se recibió (None si no se guardó). TransaccionNoEncontradaError si no existe."""
    return repositorio.documento(id_transaccion)


def eventos_transaccion(repositorio: RepositorioTransacciones, id_transaccion: uuid.UUID) -> list[EventoTransaccion]:
    """Trazabilidad: quién hizo qué y cuándo, del evento más antiguo al más reciente."""
    return repositorio.eventos(id_transaccion)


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
