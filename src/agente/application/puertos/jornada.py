"""Puerto del horario de la jornada."""

from __future__ import annotations

from datetime import datetime, time
from typing import Protocol

from ...domain.jornada import Horario


class RepositorioHorario(Protocol):
    def vigente(self) -> Horario: ...

    def cambiar(
        self, apertura: time, cierre: time, *, usuario_id: int | None, ahora: datetime | None = None
    ) -> Horario:
        """
        Fija un horario nuevo y deja registro de quién y cuándo. HorarioInvalidoError si la apertura no es
        anterior al cierre; TransicionInvalidaError si el cambio movería la jornada en curso.
        """
        ...

    def historial(self) -> list[Horario]:
        """Todos los horarios, del más reciente al más antiguo."""
        ...
