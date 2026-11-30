"""La carpeta que vigila la recepción automática (RF01), elegida por el auxiliar en la interfaz web.

Se guarda en la base con quién la eligió y cuándo; la vigente es la más reciente. Sin ninguna elegida se vigila
DIRECTORIO_ENTRADA.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class CarpetaVigilada:
    ruta: str  # absoluta, tal como la resolvió el servidor
    # Quién y cuándo la eligió (None: la de la configuración, DIRECTORIO_ENTRADA).
    actualizado_por: int | None = None
    actualizado_en: datetime | None = None
