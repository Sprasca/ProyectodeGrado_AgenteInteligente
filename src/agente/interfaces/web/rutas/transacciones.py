"""Transacciones: las del día con la cola del LLM (se actualizan solas) y el detalle de cada una (RF05, RF08).

El detalle muestra primero por qué quedó en alerta, luego la factura legible (leída del documento original, con el
enlace para descargarlo), la clasificación propuesta con su evidencia y la trazabilidad. Para el contador, el
mismo detalle es la pantalla de revisión (rutas/revision.py agrega aprobar, corregir y rechazar).
"""

from __future__ import annotations

import uuid
from collections import Counter
from datetime import UTC, date, datetime

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response

from ....application import jornada as jornada_casos
from ....application import transacciones
from ....application import usuarios as usuarios_casos
from ....domain.enums import EstadoTransaccion
from ....domain.errors import ErrorDeDominio
from ....domain.jornada import jornada_de
from ....domain.transacciones import ESTADOS_CORREGIBLES, ESTADOS_RECHAZABLES, CriteriosBusqueda
from ...api.autenticacion import RepoUsuarios
from ...api.dependencias import Catalogo, RepoHorario, RepoNotificaciones, Repositorio
from ...api.rutas.transacciones import respuesta_documento
from ..permisos import SesionAutorizada
from ..plantillas import pagina

router = APIRouter()


def _del_dia(repositorio, horarios, fecha_jornada: date | None) -> dict:
    horario = jornada_casos.horario_vigente(horarios)
    en_curso = jornada_de(datetime.now(UTC), horario.hora_cierre)
    jornada = fecha_jornada or en_curso
    lista = transacciones.buscar_transacciones(repositorio, CriteriosBusqueda(fecha_jornada=jornada))
    return {
        "fecha_jornada": jornada,
        "es_la_jornada_en_curso": jornada == en_curso,
        "transacciones": list(reversed(lista)),  # las más recientes primero
        "en_cola": [t for t in lista if t.estado is EstadoTransaccion.EN_COLA_LLM],
        "por_estado": Counter(t.estado for t in lista),
        "ahora": datetime.now(UTC),
    }


@router.get("/transacciones")
def del_dia(
    request: Request,
    sesion: SesionAutorizada,
    repositorio: Repositorio,
    horarios: RepoHorario,
    fecha_jornada: date | None = None,
) -> Response:
    return pagina(request, "transacciones.html", _del_dia(repositorio, horarios, fecha_jornada))


@router.get("/transacciones/tabla")
def tabla_del_dia(
    request: Request,
    sesion: SesionAutorizada,
    repositorio: Repositorio,
    horarios: RepoHorario,
    fecha_jornada: date | None = None,
) -> Response:
    """La tabla y la cola del LLM (se actualizan solas)."""
    return pagina(request, "transacciones/_del_dia.html", _del_dia(repositorio, horarios, fecha_jornada))


def contexto_detalle(id_transaccion: uuid.UUID, repositorio, usuarios, catalogo, notificaciones) -> dict:
    """Todo lo que muestra el detalle de una transacción (lo comparte la revisión del contador)."""
    transaccion = transacciones.obtener_transaccion(repositorio, id_transaccion)
    if transaccion is None:
        raise HTTPException(404, "La transacción que busca no existe.")
    error_factura = None
    try:
        factura = transacciones.factura_del_documento(repositorio, id_transaccion)
    except ErrorDeDominio as exc:  # el documento ya no se puede leer: se ofrece descargarlo
        factura, error_factura = None, f"No se pudo leer el documento original: {exc}"
    trazabilidad = transacciones.consultar_trazabilidad(repositorio, notificaciones, id_transaccion)
    return {
        "t": transaccion,
        "factura": factura,
        "error_factura": error_factura,
        "eventos": trazabilidad.eventos,
        "aviso_trazabilidad": trazabilidad.aviso,
        "nombres": usuarios_casos.nombres_por_id(usuarios),
        "cuentas": {c.codigo: c.nombre for c in catalogo.cuentas},
        "se_puede_aprobar": transaccion.estado is EstadoTransaccion.EN_ALERTA and bool(transaccion.partidas),
        "se_puede_corregir": transaccion.estado in ESTADOS_CORREGIBLES and transaccion.reporte_id is None,
        "se_puede_rechazar": transaccion.estado in ESTADOS_RECHAZABLES and transaccion.reporte_id is None,
    }


@router.get("/transacciones/{id_transaccion}")
def detalle(
    request: Request,
    id_transaccion: uuid.UUID,
    sesion: SesionAutorizada,
    repositorio: Repositorio,
    usuarios: RepoUsuarios,
    catalogo: Catalogo,
    notificaciones: RepoNotificaciones,
) -> Response:
    contexto = contexto_detalle(id_transaccion, repositorio, usuarios, catalogo, notificaciones)
    return pagina(request, "transaccion.html", contexto)


@router.get("/transacciones/{id_transaccion}/documento")
def documento(id_transaccion: uuid.UUID, sesion: SesionAutorizada, repositorio: Repositorio) -> Response:
    """El archivo original tal como se recibió (XML o PDF), para descargarlo."""
    original = transacciones.documento_original(repositorio, id_transaccion)
    if original is None:
        raise HTTPException(404, "La transacción no tiene el documento original guardado.")
    return respuesta_documento(original)
