"""Puerto de las notificaciones (RF04): la bandeja de cada usuario y los envíos por correo."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime
from typing import Protocol

from ...domain.enums import TipoNotificacion
from ...domain.notificaciones import (
    Causa,
    EnvioPendiente,
    Notificacion,
)


class RepositorioNotificaciones(Protocol):
    def registrar(self, causa: Causa) -> int:
        """notificar_en_sesion en su propia transacción (para las causas que son fallas)."""
        ...

    def atender_causa(self, tipos: TipoNotificacion | Iterable[TipoNotificacion], clave: str, resolucion: str) -> int:
        """atender_en_sesion en su propia transacción."""
        ...

    def existe(self, tipo: TipoNotificacion, clave: str) -> bool:
        """¿Hubo alguna vez una notificación de esa causa (atendida o no)?"""
        ...

    def listar(self, usuario_id: int, *, no_leidas: bool = False, no_atendidas: bool = False) -> list[Notificacion]:
        """Las del usuario, de la más reciente a la más antigua."""
        ...

    def contar_no_leidas(self, usuario_id: int) -> int: ...

    def leer(self, usuario_id: int, id_notificacion: int) -> Notificacion:
        """Marca leída su copia. NotificacionNoEncontradaError si no existe o no es suya."""
        ...

    def leer_todas(self, usuario_id: int) -> int:
        """Marca leídas todas sus copias sin leer. Devuelve cuántas marcó."""
        ...

    def atender(self, usuario_id: int, id_notificacion: int) -> Notificacion:
        """
        Atención a mano, solo de las que no se resuelven solas (TransicionInvalidaError si no;
        NotificacionNoEncontradaError si no es suya).
        """
        ...

    # --- correo (canal opcional) -------------------------------------------------------------------------

    def envios_pendientes(self, ahora: datetime, limite: int = 20) -> list[EnvioPendiente]:
        """Los PENDIENTES cuyo próximo intento ya llegó, del más antiguo al más reciente."""
        ...

    def marcar_enviado(self, id_envio: int, ahora: datetime) -> None: ...

    def marcar_fallo(self, id_envio: int, error: str, proximo_intento: datetime | None) -> None:
        """Suma un intento. Con proximo_intento sigue PENDIENTE; sin él queda FALLIDA (no se reintenta)."""
        ...
