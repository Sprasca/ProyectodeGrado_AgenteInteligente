"""Reportes de transacciones diarias (RF06, RF07), estado de la jornada y su horario.

Las rutas fijas (/reportes/jornada, /reportes/horario) van antes de /reportes/{id_reporte}, que si no las tomaría
como un id.
"""

import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Body, HTTPException, status
from fastapi.encoders import jsonable_encoder
from fastapi.responses import Response

from ....application import jornada as jornada_casos
from ....application import reportes as reportes_casos
from ....application.reportes import consolidar_reporte, estado_jornada, exportar_reporte
from ....domain.enums import (
    EstadoReporte,
)
from ....domain.jornada import hora_hhmm
from ....domain.reportes import ArchivoExportado
from ..dependencias import (
    Autorizado,
    RepoHorario,
    RepoNotificaciones,
    RepoReportes,
)
from ..esquemas import (
    HorarioEntrada,
    SolicitudAnulacion,
    SolicitudConsolidacion,
    horario_respuesta,
)
from ..permisos import UsuarioAutorizado

router = APIRouter()


@router.post("/reportes/consolidar", status_code=status.HTTP_201_CREATED)
def consolidar(
    usuario: UsuarioAutorizado,
    reportes: RepoReportes,
    horarios: RepoHorario,
    notificaciones: RepoNotificaciones,
    solicitud: Annotated[SolicitudConsolidacion | None, Body()] = None,
):
    """
    Cuerpo opcional {"tipo": "PARCIAL" | "CIERRE", "fecha_jornada": "AAAA-MM-DD"}; por defecto, un PARCIAL.
    PARCIAL: las transacciones aprobadas sin reporte de la jornada en curso, hasta ahora (máximo 4 vigentes).
    CIERRE: las de la jornada (por defecto, la última terminada), con corte a su HORA_CIERRE; uno solo.
    Alertas en la jornada → 409 con "pendientes". Jornada cerrada, límite de parciales, cierre antes de
    hora o nada que consolidar → 409. Débitos ≠ créditos → 500 (error de integridad).
    """
    solicitud = solicitud or SolicitudConsolidacion()
    reporte = consolidar_reporte(
        reportes,
        jornada_casos.horario_vigente(horarios),
        usuario_id=usuario.id,
        tipo=solicitud.tipo,
        fecha_jornada=solicitud.fecha_jornada,
        notificaciones=notificaciones,
    )
    return jsonable_encoder(reporte)


@router.get("/reportes", dependencies=[Autorizado])
def listar_reportes(reportes: RepoReportes, estado: EstadoReporte | None = None, fecha_jornada: date | None = None):
    return jsonable_encoder(reportes_casos.listar_reportes(reportes, estado, fecha_jornada))


@router.get("/reportes/jornada", dependencies=[Autorizado])
def jornada(reportes: RepoReportes, horarios: RepoHorario, fecha: date | None = None):
    """
    La jornada (por defecto, la en curso): horario, cuántos reportes lleva, si tiene cierre, alertas
    pendientes y si se puede consolidar un parcial o el cierre (con los motivos si no).
    """
    return jsonable_encoder(estado_jornada(reportes, jornada_casos.horario_vigente(horarios), fecha_jornada=fecha))


@router.get("/reportes/horario", dependencies=[Autorizado])
def consultar_horario(horarios: RepoHorario):
    return horario_respuesta(jornada_casos.horario_vigente(horarios))


@router.get("/reportes/horario/historial", dependencies=[Autorizado])
def historial_horario(horarios: RepoHorario):
    """Todos los horarios con quién los fijó y cuándo, del más reciente al más antiguo."""
    return [horario_respuesta(h) for h in jornada_casos.historial_horarios(horarios)]


@router.put("/reportes/horario")
def cambiar_horario(entrada: HorarioEntrada, usuario: UsuarioAutorizado, horarios: RepoHorario):
    """
    Solo el contador. Horas HH:MM de Colombia; la apertura antes del cierre (si no, 422). Un cambio que
    movería la jornada en curso → 409. Las transacciones ya recibidas conservan su jornada.
    """
    apertura = hora_hhmm(entrada.hora_apertura, "La hora de apertura")
    cierre = hora_hhmm(entrada.hora_cierre, "La hora de cierre")
    return horario_respuesta(jornada_casos.cambiar_horario(horarios, apertura, cierre, usuario_id=usuario.id))


@router.get("/reportes/{id_reporte}", dependencies=[Autorizado])
def obtener_reporte(id_reporte: uuid.UUID, reportes: RepoReportes):
    """Totales por cuenta y subcuenta, número de transacciones y valor total (RF07 paso 2)."""
    reporte = reportes_casos.obtener_reporte(reportes, id_reporte)
    if reporte is None:
        raise HTTPException(404, f"No existe el reporte {id_reporte}.")
    return jsonable_encoder(reporte)


@router.get("/reportes/{id_reporte}/eventos", dependencies=[Autorizado])
def eventos_reporte(id_reporte: uuid.UUID, reportes: RepoReportes):
    """Cambios de estado: quién (null si fue el cierre programado), cuándo y por qué."""
    return jsonable_encoder(reportes_casos.eventos_reporte(reportes, id_reporte))


@router.post("/reportes/{id_reporte}/exportar")
def exportar(
    id_reporte: uuid.UUID, usuario: UsuarioAutorizado, reportes: RepoReportes, notificaciones: RepoNotificaciones
):
    """
    El contador autoriza y en el mismo paso se genera el XML: CONSOLIDADO → EXPORTADO.
    Ya exportado, anulado o con transacciones no aprobadas → 409. Falla la generación → 500 y sigue CONSOLIDADO.
    """
    exportado = exportar_reporte(reportes, id_reporte, usuario_id=usuario.id, notificaciones=notificaciones)
    return jsonable_encoder(exportado)


@router.get("/reportes/{id_reporte}/xml", dependencies=[Autorizado])
def descargar_xml(id_reporte: uuid.UUID, reportes: RepoReportes) -> Response:
    """El XML exportado, para cargarlo en el ERP. Su SHA-256 va en la cabecera X-Contenido-SHA256."""
    archivo = reportes_casos.archivo_exportado(reportes, id_reporte)
    if archivo is None:
        raise HTTPException(404, f"El reporte {id_reporte} no ha sido exportado.")
    return respuesta_xml(archivo)


def respuesta_xml(archivo: ArchivoExportado) -> Response:
    """El XML para descargar, con su nombre y su SHA-256 (también la usa la interfaz web)."""
    return Response(
        content=archivo.contenido,
        media_type="application/xml",
        headers={
            "Content-Disposition": f'attachment; filename="{archivo.nombre}"',
            "X-Contenido-SHA256": archivo.sha256,
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post("/reportes/{id_reporte}/anular")
def anular(id_reporte: uuid.UUID, solicitud: SolicitudAnulacion, usuario: UsuarioAutorizado, reportes: RepoReportes):
    """CONSOLIDADO → ANULADO con motivo (mínimo 10 caracteres). Libera sus transacciones. EXPORTADO → 409."""
    return jsonable_encoder(
        reportes_casos.anular_reporte(reportes, id_reporte, motivo=solicitud.motivo, usuario_id=usuario.id)
    )
