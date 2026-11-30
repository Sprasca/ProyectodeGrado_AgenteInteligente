"""Casos de uso de la bandeja de notificaciones (RF04): cada usuario solo ve, lee y atiende las suyas.

Qué notificación se puede atender a mano y cuál se atiende sola al resolver su causa lo decide el dominio
(validar_atencion_manual); el repositorio lo aplica sobre la copia del usuario.
"""

from __future__ import annotations

from ..domain.notificaciones import Notificacion
from .puertos.notificaciones import RepositorioNotificaciones


def listar_notificaciones(
    repositorio: RepositorioNotificaciones, usuario_id: int, *, no_leidas: bool = False, no_atendidas: bool = False
) -> list[Notificacion]:
    """Las del usuario, de la más reciente a la más antigua."""
    return repositorio.listar(usuario_id, no_leidas=no_leidas, no_atendidas=no_atendidas)


def contar_no_leidas(repositorio: RepositorioNotificaciones, usuario_id: int) -> int:
    return repositorio.contar_no_leidas(usuario_id)


def leer_notificacion(repositorio: RepositorioNotificaciones, usuario_id: int, id_notificacion: int) -> Notificacion:
    """Marca leída su copia. NotificacionNoEncontradaError si no existe o es de otro usuario."""
    return repositorio.leer(usuario_id, id_notificacion)


def leer_todas(repositorio: RepositorioNotificaciones, usuario_id: int) -> int:
    """Marca leídas todas sus copias sin leer. Devuelve cuántas marcó."""
    return repositorio.leer_todas(usuario_id)


def atender_notificacion(
    repositorio: RepositorioNotificaciones, usuario_id: int, id_notificacion: int
) -> Notificacion:
    """Solo las que no se resuelven solas (TransicionInvalidaError si no). De otro usuario → no encontrada."""
    return repositorio.atender(usuario_id, id_notificacion)
