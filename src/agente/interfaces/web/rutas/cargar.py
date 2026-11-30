"""Carga manual de facturas (RF01: cuando la recepción automática no se produjo), una o varias a la vez.

Cada archivo sigue el mismo flujo que POST /facturas/clasificar (clasificar_documento y guardar_documento, canal
"carga manual" y el usuario que la hizo): si alguna línea necesita al LLM, la factura queda en clasificación y la
cola la termina sin hacer esperar. Un archivo que falla no detiene a los demás.

En la misma pantalla el auxiliar elige la carpeta que vigila la recepción automática, con un explorador de las
carpetas que hay dentro de RAIZ_CARPETAS_VIGILADAS (los mismos casos de uso que GET y PUT /recepcion/carpeta).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, File, Form, Request, UploadFile
from fastapi.responses import Response

from ....application import carpetas as carpetas_casos
from ....application import usuarios as usuarios_casos
from ....application.carpetas import LimitesCarpetas
from ....application.registrar_documento import clasificar_documento, guardar_documento
from ....config import get_settings
from ....domain.documento import DocumentoOriginal, tipo_por_nombre
from ....domain.enums import CanalRecepcion, EstadoTransaccion
from ....domain.errors import CarpetaInvalidaError, FacturaDuplicadaError
from ...api.autenticacion import RepoUsuarios
from ...api.dependencias import Catalogo, RepoCarpetaVigilada, Repositorio
from ..permisos import SesionAutorizada
from ..plantillas import pagina, redirigir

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


def _recepcion_automatica(carpetas, usuarios, explorar: str | None) -> dict:
    """La carpeta vigilada, su historial y el explorador (en `explorar`, o donde está la vigilada)."""
    limites = LimitesCarpetas.desde_settings(get_settings())
    vigilada = carpetas_casos.carpeta_vigilada(carpetas, limites)
    actual = Path(vigilada.ruta)
    error_explorar = None
    if explorar is None:
        explorar = (
            carpetas_casos.relativa_a_la_raiz(actual, limites) if actual.is_relative_to(limites.raiz.resolve()) else ""
        )
    exploracion = None
    for intento in (explorar, ""):  # si no se puede abrir la pedida, la raíz
        try:
            exploracion = carpetas_casos.explorar(intento, limites)
            break
        except CarpetaInvalidaError as exc:
            error_explorar = error_explorar or exc.errores[0]
    return {
        "vigilada": vigilada,
        "es_la_vigilada": exploracion is not None and exploracion.carpeta == actual.resolve(),
        "exploracion": exploracion,
        "error_explorar": error_explorar,
        "maximo_subcarpetas": carpetas_casos.MAXIMO_SUBCARPETAS,
        "raiz": limites.raiz.resolve(),
        "recibidos": limites.excluidas,
        "historial_carpetas": carpetas_casos.historial_carpetas(carpetas)[:10],
        "nombres": usuarios_casos.nombres_por_id(usuarios),
    }


@router.get("/cargar")
def formulario_cargar(
    request: Request,
    sesion: SesionAutorizada,
    carpetas: RepoCarpetaVigilada,
    usuarios: RepoUsuarios,
    explorar: str | None = None,
) -> Response:
    contexto = {"resultados": None} | _recepcion_automatica(carpetas, usuarios, explorar)
    return pagina(request, "cargar.html", contexto)


@router.post("/cargar/carpeta")
def vigilar_carpeta(
    request: Request,
    sesion: SesionAutorizada,
    carpetas: RepoCarpetaVigilada,
    ruta: Annotated[str, Form()] = "",
) -> Response:
    """La carpeta (relativa a la raíz) que vigilará la recepción automática; el vigilante la toma al revisar."""
    limites = LimitesCarpetas.desde_settings(get_settings())
    nueva = carpetas_casos.cambiar_carpeta_vigilada(carpetas, ruta, limites, usuario_id=sesion.usuario.id)
    aviso = f"La recepción automática ahora vigila {nueva.ruta}. El vigilante cambia de carpeta en su próxima revisión."
    return redirigir(request, "/web/cargar", aviso)


@router.post("/cargar")
def cargar(
    request: Request,
    sesion: SesionAutorizada,
    repositorio: Repositorio,
    catalogo: Catalogo,
    carpetas: RepoCarpetaVigilada,
    usuarios: RepoUsuarios,
    archivos: Annotated[list[UploadFile], File()],
) -> Response:
    resultados = [_cargar_uno(a, sesion.usuario.id, repositorio, catalogo) for a in archivos if a.filename]
    contexto = {"resultados": resultados} | _recepcion_automatica(carpetas, usuarios, None)
    return pagina(request, "cargar.html", contexto)
