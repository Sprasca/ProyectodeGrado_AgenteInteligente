"""Puerto de la carpeta vigilada por la recepción automática."""

from __future__ import annotations

from typing import Protocol

from ...domain.recepcion import CarpetaVigilada


class RepositorioCarpetaVigilada(Protocol):
    def vigente(self) -> CarpetaVigilada | None:
        """La carpeta elegida más reciente; None si nunca se eligió una (se vigila DIRECTORIO_ENTRADA)."""
        ...

    def cambiar(self, ruta: str, *, usuario_id: int | None) -> CarpetaVigilada:
        """Guarda la carpeta nueva (ya validada) y deja registro de quién y cuándo."""
        ...

    def historial(self) -> list[CarpetaVigilada]:
        """Todas las carpetas elegidas, de la más reciente a la más antigua."""
        ...
