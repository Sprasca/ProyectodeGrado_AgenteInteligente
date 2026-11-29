"""Las dependencias que los casos de uso usan cuando quien los llama no se las pasa.

La aplicación no importa la infraestructura: cuando un caso de uso necesita el catálogo, el lector de documentos o
el contexto del LLM y no se lo dieron por parámetro, lo pide aquí. La raíz de composición (agente.composicion) es
la única que registra los adaptadores concretos, al importarse; la importan la API, el vigilante, los scripts y las
pruebas. Si nadie la importó, el caso de uso falla con un mensaje claro (ComposicionPendienteError).

Cada dependencia se registra como una función sin estado propio: la composición decide si la guarda en caché.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from ..domain.conocimiento import TextoOficial
    from ..domain.enums import TipoDocumento
    from ..domain.factura import Factura
    from ..domain.puc import CatalogoPUC
    from .clasificar_con_nlp import ContextoNLP
    from .cola_llm import TrabajadorColaLLM
    from .puertos.conocimiento import GeneradorEmbeddings
    from .puertos.documentos import ArchivoLeido

# Las que registra agente.composicion (ver registrar()).
NOMBRES = (
    "catalogo",
    "invalidar_catalogo",
    "contexto_nlp",
    "leer_documento",
    "validar_documento",
    "leer_carpeta",
    "generar_xml_reporte",
    "textos_oficiales",
    "generador_embeddings",
    "trabajador_cola_llm",
)

_proveedores: dict[str, Callable[..., Any]] = {}


class ComposicionPendienteError(RuntimeError):
    """Un caso de uso pidió una dependencia que nadie registró (falta importar agente.composicion)."""


def registrar(**proveedores: Callable[..., Any]) -> None:
    """Lo llama agente.composicion al importarse. Solo acepta los nombres de NOMBRES."""
    desconocidos = set(proveedores) - set(NOMBRES)
    if desconocidos:
        raise ValueError(f"Dependencias desconocidas: {', '.join(sorted(desconocidos))}.")
    _proveedores.update(proveedores)


def _obtener(nombre: str) -> Callable[..., Any]:
    try:
        return _proveedores[nombre]
    except KeyError:
        raise ComposicionPendienteError(
            f"Falta la dependencia {nombre!r} de la aplicación: importe agente.composicion al iniciar el proceso "
            "(la API, el vigilante y los scripts ya lo hacen)."
        ) from None


def catalogo() -> CatalogoPUC:
    """El catálogo con el que se clasifica (según FUENTE_CATALOGO, en caché)."""
    return _obtener("catalogo")()


def invalidar_catalogo() -> None:
    """La siguiente clasificación vuelve a cargar el catálogo desde su fuente."""
    _obtener("invalidar_catalogo")()


def contexto_nlp() -> ContextoNLP:
    """Embeddings, base de conocimiento y LLM reales (RF03)."""
    return _obtener("contexto_nlp")()


def leer_documento(contenido: bytes, tipo: TipoDocumento) -> Factura:
    """Factura de dominio desde un XML UBL (o AttachedDocument) o un PDF."""
    return _obtener("leer_documento")(contenido, tipo)


def validar_documento(contenido: bytes, tipo: TipoDocumento, tamano_maximo: int) -> None:
    """DocumentoInvalidoError si el documento no tiene la estructura mínima (RF01 paso 4)."""
    _obtener("validar_documento")(contenido, tipo, tamano_maximo)


def leer_carpeta(
    carpeta: str | Path | None, recursivo: bool, raiz: Path | None, excluir: Iterable[Path]
) -> list[ArchivoLeido]:
    """Las facturas .xml y .pdf de una carpeta (un archivo defectuoso no detiene a los demás)."""
    return _obtener("leer_carpeta")(carpeta, recursivo, raiz, excluir)


def generar_xml_reporte(*args: Any) -> bytes:
    """El generador del XML del reporte diario para el ERP (RF07), validado contra su XSD."""
    return _obtener("generar_xml_reporte")(*args)


def textos_oficiales(ruta: Path) -> dict[str, TextoOficial]:
    """El texto oficial del Decreto 2650 de cada cuenta (data/puc/descripciones_puc.csv)."""
    return _obtener("textos_oficiales")(ruta)


def generador_embeddings() -> GeneradorEmbeddings:
    """El modelo de embeddings del proceso (se carga una vez)."""
    return _obtener("generador_embeddings")()


def trabajador_cola_llm(settings: Any) -> TrabajadorColaLLM:
    """El trabajador de la cola del LLM sobre la cola persistente."""
    return _obtener("trabajador_cola_llm")(settings)
