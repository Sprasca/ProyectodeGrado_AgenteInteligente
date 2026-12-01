"""Carga manual de facturas (RF01: cuando la recepción automática no se produjo) y la carpeta que vigila la
recepción automática."""

from typing import Annotated

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.encoders import jsonable_encoder

from ....application import carpetas as carpetas_casos
from ....application.carpetas import LimitesCarpetas, carpeta_permitida
from ....application.clasificar_con_nlp import procesar_carpeta
from ....application.registrar_documento import clasificar_documento, guardar_documento
from ....config import get_settings
from ....domain.documento import DocumentoOriginal, tipo_por_nombre
from ....domain.enums import (
    CanalRecepcion,
)
from ..dependencias import (
    Autorizado,
    Catalogo,
    RepoCarpetaVigilada,
    Repositorio,
)
from ..esquemas import (
    CarpetaVigiladaEntrada,
    SolicitudCarpeta,
    carpeta_vigilada_respuesta,
)
from ..permisos import UsuarioAutorizado

router = APIRouter()


@router.post("/facturas/clasificar")
def clasificar_archivo(
    archivo: Annotated[UploadFile, File()],
    usuario: UsuarioAutorizado,
    repositorio: Repositorio,
    catalogo: Catalogo,
    usar_nlp: bool = True,
    guardar: bool = True,
):
    tipo = tipo_por_nombre(archivo.filename)
    if tipo is None:
        raise HTTPException(415, "Solo se aceptan archivos .xml o .pdf")
    limite = get_settings().tamano_maximo_documento
    contenido = archivo.file.read(limite + 1)  # nunca se lee más de lo permitido
    if len(contenido) > limite:
        raise HTTPException(
            413, f"El archivo supera el tamaño máximo de {get_settings().tamano_maximo_documento_mb} MB."
        )
    try:
        # Al guardar, la consulta al LLM se difiere a la cola: responde enseguida con EN_COLA_LLM y el id.
        # Sin guardar (vista previa), la consulta es síncrona.
        resultado = clasificar_documento(contenido, tipo, catalogo, usar_nlp=usar_nlp, diferir_llm=guardar)
    except Exception as exc:
        raise HTTPException(422, str(exc)) from exc

    respuesta = jsonable_encoder(resultado)
    if guardar:
        documento = DocumentoOriginal.recibido(archivo.filename, tipo, contenido)
        id_transaccion = guardar_documento(
            resultado, documento, repositorio, canal=CanalRecepcion.API, usuario_id=usuario.id
        )
        respuesta["id"] = str(id_transaccion)
    return respuesta


@router.post("/carpeta/procesar", dependencies=[Autorizado])
def clasificar_carpeta(solicitud: SolicitudCarpeta, catalogo: Catalogo):
    """
    Solo carpetas dentro de DIRECTORIO_ENTRADA; fuera (incluso con "..") → 403. Con recursivo=true
    se omiten recibidos/ y no_recibidos/ de la recepción automática.
    """
    settings = get_settings()
    entrada = settings.directorio_entrada
    carpeta = carpeta_permitida(solicitud.ruta, entrada, settings.directorio_facturas)
    try:
        # Con recursivo=true no se reprocesa lo que la recepción automática ya movió.
        excluir = (settings.directorio_recibidos, settings.directorio_no_recibidos)
        resultados = procesar_carpeta(
            str(carpeta), solicitud.recursivo, solicitud.usar_nlp, catalogo, raiz=entrada, excluir=excluir
        )
        return jsonable_encoder(resultados)
    except FileNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.get("/recepcion/carpeta", dependencies=[Autorizado])
def consultar_carpeta_vigilada(carpetas: RepoCarpetaVigilada):
    """La carpeta que vigila la recepción automática (sin ninguna elegida, DIRECTORIO_ENTRADA) y la raíz permitida."""
    limites = LimitesCarpetas.desde_settings(get_settings())
    vigente = carpetas_casos.carpeta_vigilada(carpetas, limites)
    return jsonable_encoder(carpeta_vigilada_respuesta(vigente) | {"raiz": str(limites.raiz.resolve())})


@router.get("/recepcion/carpeta/historial", dependencies=[Autorizado])
def historial_carpeta_vigilada(carpetas: RepoCarpetaVigilada):
    """Todas las carpetas elegidas con quién y cuándo, de la más reciente a la más antigua."""
    limites = LimitesCarpetas.desde_settings(get_settings())
    historial = carpetas_casos.historial_carpetas(carpetas, limites)
    return jsonable_encoder([carpeta_vigilada_respuesta(c) for c in historial])


@router.put("/recepcion/carpeta")
def cambiar_carpeta_vigilada(
    entrada: CarpetaVigiladaEntrada, usuario: UsuarioAutorizado, carpetas: RepoCarpetaVigilada
):
    """
    Solo el auxiliar. Una carpeta que exista dentro de RAIZ_CARPETAS_VIGILADAS y que no sea la de recibidos o no
    recibidos (si no, 422). El vigilante la toma en su próxima revisión, sin reiniciarse.
    """
    limites = LimitesCarpetas.desde_settings(get_settings())
    nueva = carpetas_casos.cambiar_carpeta_vigilada(carpetas, entrada.ruta, limites, usuario_id=usuario.id)
    return jsonable_encoder(carpeta_vigilada_respuesta(nueva))
