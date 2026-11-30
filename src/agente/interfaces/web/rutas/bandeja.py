"""Bandeja de notificaciones (RF04): cada usuario ve, lee y atiende solo las suyas; el ADMIN, las técnicas."""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import Response

from ....application import bandeja
from ...api.dependencias import RepoNotificaciones
from ..permisos import SesionAutorizada
from ..plantillas import pagina, redirigir
from ..sesion import es_htmx

router = APIRouter()

# El contador del encabezado escucha este evento para actualizarse en cuanto cambia la bandeja.
EVENTO_CAMBIO = "notificaciones-cambiaron"


@router.get("/bandeja")
def ver_bandeja(
    request: Request,
    sesion: SesionAutorizada,
    notificaciones: RepoNotificaciones,
    no_leidas: bool = False,
    no_atendidas: bool = False,
) -> Response:
    vistas = bandeja.listar_notificaciones(
        notificaciones, sesion.usuario.id, no_leidas=no_leidas, no_atendidas=no_atendidas
    )
    contexto = {"notificaciones": vistas, "no_leidas": no_leidas, "no_atendidas": no_atendidas}
    return pagina(request, "bandeja.html", contexto)


@router.get("/bandeja/no-leidas")
def contador_no_leidas(request: Request, sesion: SesionAutorizada, notificaciones: RepoNotificaciones) -> Response:
    """El contador del encabezado (se actualiza solo)."""
    total = bandeja.contar_no_leidas(notificaciones, sesion.usuario.id)
    return pagina(request, "bandeja/_contador.html", {"total": total})


def _fila(request: Request, vista) -> Response:
    if es_htmx(request):
        return pagina(request, "bandeja/_fila.html", {"n": vista}, headers={"HX-Trigger": EVENTO_CAMBIO})
    return redirigir(request, "/web/bandeja")


@router.post("/bandeja/leer-todas")
def leer_todas(request: Request, sesion: SesionAutorizada, notificaciones: RepoNotificaciones) -> Response:
    marcadas = bandeja.leer_todas(notificaciones, sesion.usuario.id)
    texto = "No había notificaciones sin leer." if not marcadas else f"Se marcaron {marcadas} como leídas."
    return redirigir(request, "/web/bandeja", texto, "info")


@router.post("/bandeja/{id_notificacion}/leer")
def leer(
    request: Request, id_notificacion: int, sesion: SesionAutorizada, notificaciones: RepoNotificaciones
) -> Response:
    return _fila(request, bandeja.leer_notificacion(notificaciones, sesion.usuario.id, id_notificacion))


@router.post("/bandeja/{id_notificacion}/atender")
def atender(
    request: Request, id_notificacion: int, sesion: SesionAutorizada, notificaciones: RepoNotificaciones
) -> Response:
    """Solo las que se atienden a mano; las demás se atienden resolviendo su causa (409, como en la API)."""
    return _fila(request, bandeja.atender_notificacion(notificaciones, sesion.usuario.id, id_notificacion))
