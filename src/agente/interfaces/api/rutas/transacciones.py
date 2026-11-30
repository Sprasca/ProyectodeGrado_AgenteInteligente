"""Transacciones: consulta, documento original, trazabilidad (RF08) y resolución (RF05)."""

import uuid
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Body, HTTPException
from fastapi.encoders import jsonable_encoder
from fastapi.responses import Response

from ....application import transacciones
from ....domain.asiento import Partida
from ....domain.enums import (
    EstadoTransaccion,
    TipoDocumento,
)
from ..dependencias import (
    Autorizado,
    Repositorio,
)
from ..esquemas import (
    SolicitudAprobacion,
    SolicitudCorreccion,
    SolicitudRechazo,
)
from ..permisos import UsuarioAutorizado

router = APIRouter()


_TIPO_MIME = {TipoDocumento.XML: "application/xml", TipoDocumento.PDF: "application/pdf"}


@router.get("/transacciones", dependencies=[Autorizado])
def listar_transacciones(repositorio: Repositorio, estado: EstadoTransaccion | None = None):
    return jsonable_encoder(transacciones.listar_transacciones(repositorio, estado))


@router.get("/transacciones/{id_transaccion}", dependencies=[Autorizado])
def obtener_transaccion(id_transaccion: uuid.UUID, repositorio: Repositorio):
    transaccion = transacciones.obtener_transaccion(repositorio, id_transaccion)
    if transaccion is None:
        raise HTTPException(404, f"No existe la transacción {id_transaccion}.")
    return jsonable_encoder(transaccion)


@router.get("/transacciones/{id_transaccion}/documento", dependencies=[Autorizado])
def documento_transaccion(id_transaccion: uuid.UUID, repositorio: Repositorio) -> Response:
    """El archivo original tal como se recibió. Su SHA-256 va en la cabecera X-Contenido-SHA256."""
    documento = transacciones.documento_original(repositorio, id_transaccion)
    if documento is None:
        raise HTTPException(404, f"La transacción {id_transaccion} no tiene documento original guardado.")
    ascii_seguro = documento.nombre_archivo.encode("ascii", "ignore").decode().replace('"', "") or "documento"
    disposicion = f"attachment; filename=\"{ascii_seguro}\"; filename*=UTF-8''{quote(documento.nombre_archivo)}"
    return Response(
        content=documento.contenido,
        media_type=_TIPO_MIME[documento.tipo],
        headers={
            "Content-Disposition": disposicion,
            "X-Contenido-SHA256": documento.sha256,
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/transacciones/{id_transaccion}/eventos", dependencies=[Autorizado])
def eventos_transaccion(id_transaccion: uuid.UUID, repositorio: Repositorio):
    """Trazabilidad: quién hizo qué y cuándo, del evento más antiguo al más reciente."""
    return jsonable_encoder(transacciones.eventos_transaccion(repositorio, id_transaccion))


@router.post("/transacciones/{id_transaccion}/aprobar")
def aprobar_transaccion(
    id_transaccion: uuid.UUID,
    usuario: UsuarioAutorizado,
    repositorio: Repositorio,
    solicitud: Annotated[SolicitudAprobacion | None, Body()] = None,
):
    """El cuerpo es opcional: {"motivo": "..."}."""
    motivo = solicitud.motivo if solicitud is not None else None
    aprobada = transacciones.aprobar_transaccion(repositorio, id_transaccion, usuario_id=usuario.id, motivo=motivo)
    return jsonable_encoder(aprobada)


@router.post("/transacciones/{id_transaccion}/corregir")
def corregir_transaccion(
    id_transaccion: uuid.UUID, solicitud: SolicitudCorreccion, usuario: UsuarioAutorizado, repositorio: Repositorio
):
    partidas = [Partida(p.cuenta, p.naturaleza, p.valor, p.descripcion) for p in solicitud.partidas]
    return jsonable_encoder(
        transacciones.corregir_transaccion(
            repositorio, id_transaccion, partidas, motivo=solicitud.motivo, usuario_id=usuario.id
        )
    )


@router.post("/transacciones/{id_transaccion}/rechazar")
def rechazar_transaccion(
    id_transaccion: uuid.UUID, solicitud: SolicitudRechazo, usuario: UsuarioAutorizado, repositorio: Repositorio
):
    """EN_ALERTA o APROBADA_AUTOMATICA → RECHAZADA (final). Motivo de al menos 10 caracteres."""
    rechazada = transacciones.rechazar_transaccion(
        repositorio, id_transaccion, motivo=solicitud.motivo, usuario_id=usuario.id
    )
    return jsonable_encoder(rechazada)
