"""Carga manual de facturas (RF01: cuando la recepción automática no se produjo), una o varias a la vez.

Cada archivo sigue el mismo flujo que POST /facturas/clasificar (clasificar_documento y guardar_documento, canal
"carga manual" y el usuario que la hizo): si alguna línea necesita al LLM, la factura queda en clasificación y la
cola la termina sin hacer esperar. Un archivo que falla no detiene a los demás.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, File, Request, UploadFile
from fastapi.responses import Response

from ....application.registrar_documento import clasificar_documento, guardar_documento
from ....config import get_settings
from ....domain.documento import DocumentoOriginal, tipo_por_nombre
from ....domain.enums import CanalRecepcion, EstadoTransaccion
from ....domain.errors import FacturaDuplicadaError
from ...api.dependencias import Catalogo, Repositorio
from ..permisos import SesionAutorizada
from ..plantillas import pagina

router = APIRouter()


@dataclass(frozen=True)
class ResultadoCarga:
    archivo: str
    id: uuid.UUID | None = None
    numero: str = ""
    estado: EstadoTransaccion | None = None
    valor: Decimal | None = None
    error: str | None = None


def _cargar_uno(archivo: UploadFile, usuario_id: int, repositorio, catalogo) -> ResultadoCarga:
    nombre = archivo.filename or "documento"
    tipo = tipo_por_nombre(archivo.filename)
    if tipo is None:
        return ResultadoCarga(nombre, error="Solo se aceptan archivos .xml o .pdf.")
    settings = get_settings()
    contenido = archivo.file.read(settings.tamano_maximo_documento + 1)  # nunca se lee más de lo permitido
    if len(contenido) > settings.tamano_maximo_documento:
        return ResultadoCarga(nombre, error=f"Supera el tamaño máximo de {settings.tamano_maximo_documento_mb} MB.")
    try:
        resultado = clasificar_documento(contenido, tipo, catalogo, usar_nlp=True, diferir_llm=True)
    except Exception as exc:  # el lector explica por qué no se pudo leer (como la API, 422)
        return ResultadoCarga(nombre, error=f"No se pudo leer la factura: {exc}")
    documento = DocumentoOriginal.recibido(archivo.filename, tipo, contenido)
    try:
        id_transaccion = guardar_documento(
            resultado, documento, repositorio, canal=CanalRecepcion.API, usuario_id=usuario_id
        )
    except FacturaDuplicadaError as exc:
        return ResultadoCarga(nombre, numero=resultado.factura.numero, error=str(exc))
    return ResultadoCarga(
        nombre, id_transaccion, resultado.factura.numero, resultado.estado, resultado.factura.total_a_pagar
    )


@router.get("/cargar")
def formulario_cargar(request: Request, sesion: SesionAutorizada) -> Response:
    return pagina(request, "cargar.html", {"resultados": None})


@router.post("/cargar")
def cargar(
    request: Request,
    sesion: SesionAutorizada,
    repositorio: Repositorio,
    catalogo: Catalogo,
    archivos: Annotated[list[UploadFile], File()],
) -> Response:
    resultados = [_cargar_uno(a, sesion.usuario.id, repositorio, catalogo) for a in archivos if a.filename]
    return pagina(request, "cargar.html", {"resultados": resultados})
