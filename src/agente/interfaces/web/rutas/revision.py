"""Revisión del contador (RF05): la bandeja de alertas y resolver una alerta en no más de tres pasos.

1. La bandeja de alertas (fecha, valor, adquirente y motivo de cada una).
2. La transacción: el motivo arriba y la evidencia, sin más exploración (rutas/transacciones.py).
3. Aprobar, o corregir sobre el asiento propuesto ya cargado, o rechazar con motivo.

Las reglas (estado, motivo mínimo, asiento que cuadra, cuentas del catálogo) son las del dominio, iguales que en la
API; la pantalla solo ayuda a no equivocarse (el cuadre se ve antes de enviar).
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Form, Request
from fastapi.responses import Response

from ....application import transacciones
from ....domain.asiento import Partida
from ....domain.enums import EstadoTransaccion, Naturaleza
from ...api.dependencias import Repositorio
from ..errores import responder_error
from ..formato import leer_pesos
from ..permisos import SesionAutorizada
from ..plantillas import pagina, redirigir

router = APIRouter()


def _alertas(repositorio) -> dict:
    return {"alertas": transacciones.listar_transacciones(repositorio, EstadoTransaccion.EN_ALERTA)}


@router.get("/alertas")
def bandeja_de_alertas(request: Request, sesion: SesionAutorizada, repositorio: Repositorio) -> Response:
    return pagina(request, "alertas.html", _alertas(repositorio))


@router.get("/alertas/tabla")
def tabla_de_alertas(request: Request, sesion: SesionAutorizada, repositorio: Repositorio) -> Response:
    """La tabla de alertas (se actualiza sola)."""
    return pagina(request, "alertas/_tabla.html", _alertas(repositorio))


@router.get("/alertas/cantidad")
def cantidad_de_alertas(request: Request, sesion: SesionAutorizada, repositorio: Repositorio) -> Response:
    """El contador de alertas de la barra lateral (se actualiza solo, sin renovar la sesión)."""
    return pagina(request, "alertas/_contador.html", {"total": transacciones.contar_alertas(repositorio)})


def _resuelta(request: Request, numero: str, accion: str) -> Response:
    """De vuelta a la bandeja de alertas, para seguir con la siguiente."""
    return redirigir(request, "/web/alertas", f"La factura {numero} quedó {accion}.")


@router.post("/transacciones/{id_transaccion}/aprobar")
def aprobar(
    request: Request,
    id_transaccion: uuid.UUID,
    sesion: SesionAutorizada,
    repositorio: Repositorio,
    motivo: Annotated[str, Form()] = "",
) -> Response:
    aprobada = transacciones.aprobar_transaccion(
        repositorio, id_transaccion, usuario_id=sesion.usuario.id, motivo=motivo or None
    )
    return _resuelta(request, aprobada.numero_factura, "aprobada")


@router.post("/transacciones/{id_transaccion}/corregir")
def corregir(
    request: Request,
    id_transaccion: uuid.UUID,
    sesion: SesionAutorizada,
    repositorio: Repositorio,
    cuenta: Annotated[list[str], Form()],
    naturaleza: Annotated[list[str], Form()],
    valor: Annotated[list[str], Form()],
    descripcion: Annotated[list[str] | None, Form()] = None,
    motivo: Annotated[str, Form()] = "",
) -> Response:
    """Las partidas llegan como filas (cuenta, naturaleza, valor y descripción); las filas vacías no cuentan."""
    descripciones = list(descripcion or []) + [""] * len(cuenta)
    partidas, errores = [], []
    for numero, (c, n, v, d) in enumerate(zip(cuenta, naturaleza, valor, descripciones, strict=False), start=1):
        if not c.strip() and not v.strip():
            continue
        if not c.strip() or not v.strip() or n not in Naturaleza.__members__:
            errores.append(f"La partida {numero} está incompleta: necesita cuenta, débito o crédito y valor.")
            continue
        try:
            partidas.append(Partida(c.strip(), Naturaleza(n), leer_pesos(v), d.strip()))
        except ValueError as exc:
            errores.append(f"Partida {numero}: {exc}")
    if errores:
        return responder_error(request, 422, "Revise las partidas del asiento:", errores)
    corregida = transacciones.corregir_transaccion(
        repositorio, id_transaccion, partidas, motivo=motivo, usuario_id=sesion.usuario.id
    )
    return _resuelta(request, corregida.numero_factura, "corregida")


@router.post("/transacciones/{id_transaccion}/rechazar")
def rechazar(
    request: Request,
    id_transaccion: uuid.UUID,
    sesion: SesionAutorizada,
    repositorio: Repositorio,
    motivo: Annotated[str, Form()] = "",
) -> Response:
    rechazada = transacciones.rechazar_transaccion(
        repositorio, id_transaccion, motivo=motivo, usuario_id=sesion.usuario.id
    )
    return _resuelta(request, rechazada.numero_factura, "rechazada")
