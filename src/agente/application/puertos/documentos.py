"""Puerto de la lectura de documentos (XML UBL y PDF) y de carpetas de facturas."""

from dataclasses import dataclass
from pathlib import Path

from ...domain.factura import Factura


@dataclass(frozen=True)
class ArchivoLeido:
    ruta: Path
    factura: Factura | None
    error: str | None = None
