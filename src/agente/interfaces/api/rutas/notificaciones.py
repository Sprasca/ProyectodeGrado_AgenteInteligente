"""Notificaciones (RF04): cada usuario solo ve, lee y atiende las suyas."""

from fastapi import APIRouter

from ....application import bandeja
from ..dependencias import (
    RepoNotificaciones,
)
from ..esquemas import (
    notificacion_respuesta,
)
from ..permisos import UsuarioAutorizado

router = APIRouter()


@router.get("/notificaciones")
def listar_notificaciones(
    usuario: UsuarioAutorizado, notificaciones: RepoNotificaciones, no_leidas: bool = False, no_atendidas: bool = False
):
    """Las del usuario autenticado, de la más reciente a la más antigua. Filtros opcionales."""
    vistas = bandeja.listar_notificaciones(notificaciones, usuario.id, no_leidas=no_leidas, no_atendidas=no_atendidas)
    return [notificacion_respuesta(n) for n in vistas]


@router.get("/notificaciones/no-leidas/total")
def total_no_leidas(usuario: UsuarioAutorizado, notificaciones: RepoNotificaciones) -> dict:
    return {"no_leidas": bandeja.contar_no_leidas(notificaciones, usuario.id)}


@router.post("/notificaciones/leer-todas")
def leer_todas(usuario: UsuarioAutorizado, notificaciones: RepoNotificaciones) -> dict:
    return {"marcadas": bandeja.leer_todas(notificaciones, usuario.id)}


@router.post("/notificaciones/{id_notificacion}/leer")
def leer_notificacion(id_notificacion: int, usuario: UsuarioAutorizado, notificaciones: RepoNotificaciones):
    """Marca leída su copia. Una notificación de otro usuario responde 404."""
    return notificacion_respuesta(bandeja.leer_notificacion(notificaciones, usuario.id, id_notificacion))


@router.post("/notificaciones/{id_notificacion}/atender")
def atender_notificacion(id_notificacion: int, usuario: UsuarioAutorizado, notificaciones: RepoNotificaciones):
    """
    Solo las que no se resuelven solas: descuadre, archivo no recibido, factura duplicada, error inesperado y
    correo no enviado. Las demás (transacción en alerta, bloqueo de jornada, reporte disponible, jornada sin
    cierre, exportación fallida, directorio no disponible) responden 409: se atienden resolviendo su causa.
    Una copia informativa (el auxiliar en una transacción en alerta) también responde 409. De otro usuario → 404.
    """
    return notificacion_respuesta(bandeja.atender_notificacion(notificaciones, usuario.id, id_notificacion))
