"""La carpeta que vigila la recepción automática (RF01), elegida por el auxiliar en la interfaz web.

Se guarda en la base con quién la eligió y cuándo; la vigente es la más reciente. Sin ninguna elegida se vigila
DIRECTORIO_ENTRADA.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class CarpetaVigilada:
    # Relativa a RAIZ_CARPETAS_VIGILADAS ('' es la raíz), para que valga en Docker y en desarrollo con la misma
    # base. Las guardadas antes de la migración 0016 que no quedaron dentro de la raíz siguen absolutas.
    ruta: str
    # Quién y cuándo la eligió (None: la de la configuración, DIRECTORIO_ENTRADA).
    actualizado_por: int | None = None
    actualizado_en: datetime | None = None
