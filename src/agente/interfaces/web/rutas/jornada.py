"""La jornada (RF06): qué lleva la jornada en curso y la última terminada, y consolidar un parcial o el cierre."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Annotated

from fastapi import APIRouter, Form, Request
from fastapi.responses import Response

from ....application import jornada as jornada_casos
from ....application.reportes import consolidar_reporte, estado_jornada
from ....domain.enums import TipoReporte
from ....domain.jornada import ultima_jornada_terminada
from ...api.dependencias import RepoHorario, RepoNotificaciones, RepoReportes
from ..formato import etiqueta, fecha, pesos
from ..permisos import SesionAutorizada
from ..plantillas import pagina, redirigir

router = APIRouter()


def _estados(reportes, horarios) -> dict:
    horario = jornada_casos.horario_vigente(horarios)
    ahora = datetime.now(UTC)
    en_curso = estado_jornada(reportes, horario, ahora=ahora)
    anterior = estado_jornada(
        reportes, horario, fecha_jornada=ultima_jornada_terminada(ahora, horario.hora_cierre), ahora=ahora
    )
    return {"en_curso": en_curso, "anterior": anterior, "horario": horario}


@router.get("/jornada")
def ver_jornada(request: Request, sesion: SesionAutorizada, reportes: RepoReportes, horarios: RepoHorario) -> Response:
    return pagina(request, "jornada.html", _estados(reportes, horarios))


@router.get("/jornada/estado")
def estado(request: Request, sesion: SesionAutorizada, reportes: RepoReportes, horarios: RepoHorario) -> Response:
    """El panel de la jornada (se actualiza solo)."""
    return pagina(request, "jornada/_estado.html", _estados(reportes, horarios))


@router.post("/jornada/consolidar")
def consolidar(
    request: Request,
    sesion: SesionAutorizada,
    reportes: RepoReportes,
    horarios: RepoHorario,
    notificaciones: RepoNotificaciones,
    tipo: Annotated[TipoReporte, Form()] = TipoReporte.PARCIAL,
    fecha_jornada: Annotated[date | None, Form()] = None,
) -> Response:
    """Como POST /reportes/consolidar: con alertas pendientes, la jornada cerrada o nada que consolidar → 409."""
    reporte = consolidar_reporte(
        reportes,
        jornada_casos.horario_vigente(horarios),
        usuario_id=sesion.usuario.id,
        tipo=tipo,
        fecha_jornada=fecha_jornada,
        notificaciones=notificaciones,
    )
    aviso = (
        f"Se consolidó el reporte {etiqueta(reporte.tipo).lower()} n.º {reporte.numero} de la jornada "
        f"{fecha(reporte.fecha_jornada)}: {reporte.numero_transacciones} transacciones "
        f"por {pesos(reporte.valor_total)}."
    )
    return redirigir(request, "/web/jornada", aviso)
