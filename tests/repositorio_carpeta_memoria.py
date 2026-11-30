"""Carpeta vigilada en memoria. SOLO para pruebas; misma interfaz que la de SQL."""

from datetime import UTC, datetime

from agente.domain.recepcion import CarpetaVigilada


class RepositorioCarpetaVigiladaMemoria:
    def __init__(self) -> None:
        self._carpetas: list[CarpetaVigilada] = []

    def vigente(self) -> CarpetaVigilada | None:
        return self._carpetas[-1] if self._carpetas else None

    def cambiar(self, ruta: str, *, usuario_id: int | None) -> CarpetaVigilada:
        self._carpetas.append(CarpetaVigilada(ruta, usuario_id, datetime.now(UTC)))
        return self._carpetas[-1]

    def historial(self) -> list[CarpetaVigilada]:
        return list(reversed(self._carpetas))
