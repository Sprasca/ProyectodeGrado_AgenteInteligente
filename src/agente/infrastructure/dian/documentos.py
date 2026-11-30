"""Lectura de un documento de factura (XML UBL o PDF) a partir de sus bytes."""

from ...domain.documento import EXTENSIONES_DOCUMENTO as EXTENSIONES
from ...domain.documento import tipo_por_nombre as tipo_por_nombre
from ...domain.enums import TipoDocumento
from ...domain.factura import Factura
from .lector_pdf import factura_desde_pdf
from .parser import parsear_xml

__all__ = ["EXTENSIONES", "leer_documento", "tipo_por_nombre"]


def leer_documento(contenido: bytes, tipo: TipoDocumento) -> Factura:
    """Factura de dominio desde el XML UBL (o AttachedDocument) o desde el texto del PDF."""
    return factura_desde_pdf(contenido) if tipo is TipoDocumento.PDF else parsear_xml(contenido)
