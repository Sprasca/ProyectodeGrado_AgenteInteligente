"""Casos de uso del horario de la jornada (lo fija el contador; lo consultan el contador y el auxiliar)."""

from __future__ import annotations

from datetime import time

from ..domain.jornada import Horario
from .puertos.jornada import RepositorioHorario


def horario_vigente(repositorio: RepositorioHorario) -> Horario:
    return repositorio.vigente()


def historial_horarios(repositorio: RepositorioHorario) -> list[Horario]:
    """Todos los horarios con quién los fijó y cuándo, del más reciente al más antiguo."""
    return repositorio.historial()


def cambiar_horario(repositorio: RepositorioHorario, apertura: time, cierre: time, *, usuario_id: int) -> Horario:
    """
    La apertura antes del cierre (HorarioInvalidoError). Un cambio que movería la jornada en curso:
    TransicionInvalidaError.
    """
    return repositorio.cambiar(apertura, cierre, usuario_id=usuario_id)
