"""Flujo único para registrar una factura recibida, por la API o por la carpeta de entrada (RF01).

1. clasificar_documento: lee el XML o PDF y aplica las reglas; si alguna línea necesita al LLM, la factura
   queda EN_COLA_LLM y la cola del LLM (cola_llm.py) la termina sin hacer esperar a quien la envió.
2. guardar_documento: persiste la transacción con el documento original, el canal y el usuario,
   junto con sus eventos RECIBIDA y CLASIFICADA.
"""

import logging
import time
import uuid
from dataclasses import replace

from ..domain.documento import DocumentoOriginal
from ..domain.enums import CanalRecepcion, TipoDocumento
from ..domain.puc import CatalogoPUC
from ..domain.resultado import ResultadoClasificacion
from ..infrastructure.db.transacciones import RepositorioTransacciones
from ..infrastructure.dian.documentos import leer_documento
from .clasificar_con_nlp import clasificar_hibrido

log = logging.getLogger("agente.clasificacion")

# Requisito de rendimiento (p. 32 del manual): menos de 3 segundos por clasificación.
LIMITE_MS = 3000


def clasificar_documento(
    contenido: bytes,
    tipo: TipoDocumento,
    catalogo: CatalogoPUC | None = None,
    usar_nlp: bool = True,
    *,
    diferir_llm: bool = False,
    relanzar_llm: bool = False,
) -> ResultadoClasificacion:
    """
    Lanza los errores del lector (ParserUBLError, LectorPDFError) si el documento no se puede leer. Mide el
    procesamiento: desde que el documento está leído hasta la clasificación propuesta (incluye interpretarlo),
    sin la espera en la cola del LLM, y deja un WARNING si supera LIMITE_MS.

    diferir_llm=True: si alguna línea necesita al LLM, el resultado queda EN_COLA_LLM (lo usan la API y la
    carpeta al guardar). relanzar_llm=True: un error de Groq se propaga (lo usa la cola del LLM).
    """
    inicio = time.perf_counter()
    resultado = clasificar_hibrido(
        leer_documento(contenido, tipo),
        catalogo,
        usar_nlp=usar_nlp,
        relanzar_llm=relanzar_llm,
        diferir_llm=diferir_llm,
    )
    total_ms = round((time.perf_counter() - inicio) * 1000)
    tiempos = replace(resultado.tiempos, total_ms=total_ms) if resultado.tiempos else None
    if total_ms > LIMITE_MS:
        log.warning(
            "La clasificación de la factura %s tardó %d ms (LLM %d ms, embeddings %d ms): supera los %d ms.",
            resultado.factura.numero,
            total_ms,
            tiempos.llm_ms if tiempos else 0,
            tiempos.embeddings_ms if tiempos else 0,
            LIMITE_MS,
        )
    return replace(resultado, tiempos=tiempos)


def guardar_documento(
    resultado: ResultadoClasificacion,
    documento: DocumentoOriginal,
    repositorio: RepositorioTransacciones,
    *,
    canal: CanalRecepcion,
    usuario_id: int | None = None,
) -> uuid.UUID:
    """usuario_id es None en la recepción automática: no hay un usuario que la haga."""
    return repositorio.guardar(resultado, usuario_id=usuario_id, documento=documento, canal=canal)
