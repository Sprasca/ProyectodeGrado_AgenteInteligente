"""Reportes de transacciones diarias (RF06, RF07): consultarlos, exportarlos al ERP, anularlos y descargar el XML.

El contador verifica los totales por cuenta y subcuenta y autoriza: en el mismo paso se genera el XML (RF07). El
auxiliar consulta los reportes y descarga el XML para cargarlo en el ERP.
"""

from __future__ import annotations

import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import Response

from ....application import reportes as reportes_casos
from ....application import usuarios as usuarios_casos
from ....application.reportes import exportar_reporte
from ....domain.enums import EstadoReporte
from ...api.autenticacion import RepoUsuarios
from ...api.dependencias import Catalogo, RepoNotificaciones, RepoReportes
from ...api.rutas.reportes import respuesta_xml
from ..formato import etiqueta
from ..permisos import SesionAutorizada
from ..plantillas import pagina, redirigir

router = APIRouter()


@router.get("/reportes")
def listar(
    request: Request,
    sesion: SesionAutorizada,
    reportes: RepoReportes,
    estado: EstadoReporte | None = None,
    fecha_jornada: date | None = None,
) -> Response:
    lista = reportes_casos.listar_reportes(reportes, estado, fecha_jornada)
    contexto = {"reportes": lista, "estado": estado, "fecha_jornada": fecha_jornada, "estados": list(EstadoReporte)}
    return pagina(request, "reportes.html", contexto)


@router.get("/reportes/{id_reporte}")
def detalle(
    request: Request,
    id_reporte: uuid.UUID,
    sesion: SesionAutorizada,
    reportes: RepoReportes,
    usuarios: RepoUsuarios,
    catalogo: Catalogo,
) -> Response:
    reporte = reportes_casos.obtener_reporte(reportes, id_reporte)
    if reporte is None:
        raise HTTPException(404, "El reporte que busca no existe.")
    contexto = {
        "r": reporte,
        "eventos": reportes_casos.eventos_reporte(reportes, id_reporte),
        "nombres": usuarios_casos.nombres_por_id(usuarios),
        "cuentas": {c.codigo: c.nombre for c in catalogo.cuentas},
    }
    return pagina(request, "reporte.html", contexto)


@router.get("/reportes/{id_reporte}/xml")
def descargar_xml(id_reporte: uuid.UUID, sesion: SesionAutorizada, reportes: RepoReportes) -> Response:
    archivo = reportes_casos.archivo_exportado(reportes, id_reporte)
    if archivo is None:
        raise HTTPException(404, "El reporte no ha sido exportado: todavía no tiene XML.")
    return respuesta_xml(archivo)


@router.post("/reportes/{id_reporte}/exportar")
def exportar(
    request: Request,
    id_reporte: uuid.UUID,
    sesion: SesionAutorizada,
    reportes: RepoReportes,
    notificaciones: RepoNotificaciones,
) -> Response:
    """Como POST /reportes/{id}/exportar: ya exportado o anulado → 409; si falla la generación → 500."""
    exportado = exportar_reporte(reportes, id_reporte, usuario_id=sesion.usuario.id, notificaciones=notificaciones)
    aviso = (
        f"Se exportó el reporte {etiqueta(exportado.tipo).lower()} n.º {exportado.numero}: "
        "el XML queda disponible para cargarlo en el ERP."
    )
    return redirigir(request, f"/web/reportes/{id_reporte}", aviso)


@router.post("/reportes/{id_reporte}/anular")
def anular(
    request: Request,
    id_reporte: uuid.UUID,
    sesion: SesionAutorizada,
    reportes: RepoReportes,
    motivo: Annotated[str, Form()] = "",
) -> Response:
    """CONSOLIDADO → ANULADO con motivo (al menos 10 caracteres); sus transacciones quedan libres."""
    anulado = reportes_casos.anular_reporte(reportes, id_reporte, motivo=motivo, usuario_id=sesion.usuario.id)
    aviso = f"Se anuló el reporte n.º {anulado.numero}: sus transacciones vuelven a poder consolidarse."
    return redirigir(request, f"/web/reportes/{id_reporte}", aviso)
