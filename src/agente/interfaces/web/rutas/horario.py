"""Horario de la jornada: lo consultan el contador y el auxiliar; solo el contador lo cambia.

Las horas son de Colombia (HH:MM) y la apertura va antes del cierre. Un cambio que movería la jornada en curso no
se permite (409, como en la API); las transacciones ya recibidas conservan su jornada.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Form, Request
from fastapi.responses import Response

from ....application import jornada as jornada_casos
from ....application import usuarios as usuarios_casos
from ....domain.jornada import hora_hhmm
from ...api.autenticacion import RepoUsuarios
from ...api.dependencias import RepoHorario
from ..permisos import SesionAutorizada
from ..plantillas import pagina, redirigir

router = APIRouter()


@router.get("/horario")
def ver_horario(request: Request, sesion: SesionAutorizada, horarios: RepoHorario, usuarios: RepoUsuarios) -> Response:
    contexto = {
        "vigente": jornada_casos.horario_vigente(horarios),
        "historial": jornada_casos.historial_horarios(horarios),
        "nombres": usuarios_casos.nombres_por_id(usuarios),
    }
    return pagina(request, "horario.html", contexto)


@router.post("/horario")
def cambiar_horario(
    request: Request,
    sesion: SesionAutorizada,
    horarios: RepoHorario,
    hora_apertura: Annotated[str, Form()] = "",
    hora_cierre: Annotated[str, Form()] = "",
) -> Response:
    apertura = hora_hhmm(hora_apertura, "La hora de apertura")
    cierre = hora_hhmm(hora_cierre, "La hora de cierre")
    nuevo = jornada_casos.cambiar_horario(horarios, apertura, cierre, usuario_id=sesion.usuario.id)
    aviso = f"El horario de la jornada ahora es de {nuevo.hora_apertura:%H:%M} a {nuevo.hora_cierre:%H:%M}."
    return redirigir(request, "/web/horario", aviso)
