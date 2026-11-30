"""Auditoría (RF08): buscar transacciones por rango de fechas, jornada, estado, cuenta PUC y adquirente.

Cada resultado lleva a su detalle, con la trazabilidad completa (quién hizo qué y cuándo, y la resolución del
contador). Los filtros llegan como texto: uno vacío no filtra, y uno inválido se explica junto al formulario.
"""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Request
from fastapi.responses import Response

from ....application import transacciones
from ....domain.enums import EstadoTransaccion
from ....domain.errors import DatosInvalidosError
from ....domain.transacciones import CriteriosBusqueda
from ...api.dependencias import Repositorio
from ..permisos import SesionAutorizada
from ..plantillas import pagina

router = APIRouter()

# Lo que se muestra de una búsqueda: si hay más, se pide acotar los filtros.
MAXIMO_RESULTADOS = 500


def _fecha(texto: str | None, nombre: str, errores: list[str]) -> date | None:
    if not texto:
        return None
    try:
        return date.fromisoformat(texto)
    except ValueError:
        errores.append(f"{nombre} no es una fecha válida.")
        return None


@router.get("/auditoria")
def auditoria(
    request: Request,
    sesion: SesionAutorizada,
    repositorio: Repositorio,
    desde: str | None = None,
    hasta: str | None = None,
    fecha_jornada: str | None = None,
    estado: str | None = None,
    cuenta: str | None = None,
    adquirente: str | None = None,
) -> Response:
    filtros = {
        "desde": desde or "",
        "hasta": hasta or "",
        "fecha_jornada": fecha_jornada or "",
        "estado": estado or "",
        "cuenta": cuenta or "",
        "adquirente": adquirente or "",
    }
    contexto = {"filtros": filtros, "estados": list(EstadoTransaccion), "resultados": None, "errores": []}
    if not any(filtros.values()):
        return pagina(request, "auditoria.html", contexto)
    errores: list[str] = []
    criterios_fechas = {
        "desde": _fecha(desde, "La fecha inicial", errores),
        "hasta": _fecha(hasta, "La fecha final", errores),
        "fecha_jornada": _fecha(fecha_jornada, "La jornada", errores),
    }
    estado_elegido = None
    if estado:
        try:
            estado_elegido = EstadoTransaccion(estado)
        except ValueError:
            errores.append("El estado elegido no existe.")
    if not errores:
        try:
            criterios = CriteriosBusqueda(
                estado=estado_elegido, cuenta=cuenta, adquirente=adquirente, **criterios_fechas
            )
        except DatosInvalidosError as exc:
            errores.extend(exc.errores)
    if errores:
        return pagina(request, "auditoria.html", contexto | {"errores": errores}, status_code=422)
    resultados = transacciones.buscar_transacciones(repositorio, criterios, MAXIMO_RESULTADOS + 1)
    contexto |= {
        "resultados": resultados[:MAXIMO_RESULTADOS],
        "hay_mas": len(resultados) > MAXIMO_RESULTADOS,
        "maximo": MAXIMO_RESULTADOS,
        "valor_total": sum((t.valor_total for t in resultados[:MAXIMO_RESULTADOS]), 0),
    }
    return pagina(request, "auditoria.html", contexto)
