"""Cómo responde la web a los errores: el mismo código HTTP que la API (CODIGO_POR_ERROR), con el mensaje en español.

- Sin sesión (o vencida): al inicio de sesión, y de vuelta a la pantalla en la que estaba después de entrar.
- En una petición htmx, el mensaje aparece en la zona de avisos (#mensajes) sin cambiar de página: el formulario
  conserva lo que el usuario escribió. Si no, una página de error.
"""

from __future__ import annotations

import logging
import re
from urllib.parse import urlencode, urlsplit

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import RedirectResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException

from ...application.puertos.errores import CuentaNoSembradaError, RepositorioNoDisponibleError
from ...domain.enums import EstadoReporte, EstadoTransaccion
from ...domain.errors import DatosInvalidosError, ErrorDeDominio
from ..api.errores import CODIGO_POR_ERROR
from .formato import etiqueta
from .permisos import AccesoDenegado
from .plantillas import pagina
from .sesion import CSRFInvalido, SesionRequerida, destino_seguro, es_htmx

log = logging.getLogger("agente.web")

_CODIGOS_DE_ESTADO = {e.value: e for e in (*EstadoTransaccion, *EstadoReporte)}
_RE_CODIGO = re.compile(r"\b(" + "|".join(sorted(_CODIGOS_DE_ESTADO, key=len, reverse=True)) + r")\b")

_TITULOS = {
    400: "Solicitud inválida",
    403: "Acceso no permitido",
    404: "No se encontró",
    405: "Acción no permitida",
    409: "No se pudo completar la acción",
    413: "Archivo demasiado grande",
    415: "Tipo de archivo no aceptado",
    422: "Revise los datos",
    500: "Error del sistema",
    503: "Servicio no disponible",
}


def en_espanol(texto: str) -> str:
    """Los mensajes del dominio nombran estados por su código (EN_ALERTA): aquí, por su nombre («En alerta»)."""
    return _RE_CODIGO.sub(lambda m: f"«{etiqueta(_CODIGOS_DE_ESTADO[m.group(1)])}»", texto)


def responder_error(request: Request, codigo: int, mensaje: str, detalles: list[str] | None = None) -> Response:
    mensaje = en_espanol(mensaje)
    detalles = [en_espanol(d) for d in detalles or []]
    contexto = {"aviso": ("error", mensaje), "detalles": detalles}
    if es_htmx(request):
        cabeceras = {"HX-Retarget": "#mensajes", "HX-Reswap": "innerHTML"}
        return pagina(request, "_aviso.html", contexto, status_code=codigo, headers=cabeceras)
    titulo = _TITULOS.get(codigo, "No se pudo completar la acción")
    return pagina(request, "error.html", contexto | {"titulo": titulo, "codigo": codigo}, status_code=codigo)


def _pantalla_actual(request: Request) -> str:
    """La pantalla a la que se vuelve después de iniciar sesión."""
    if es_htmx(request):
        actual = urlsplit(request.headers.get("HX-Current-URL", ""))
        ruta = actual.path + (f"?{actual.query}" if actual.query else "")
    elif request.method == "GET":
        ruta = request.url.path + (f"?{request.url.query}" if request.url.query else "")
    else:
        ruta = ""
    return destino_seguro(ruta)


def registrar_manejadores(web: FastAPI) -> None:
    @web.exception_handler(SesionRequerida)
    def _sin_sesion(request: Request, exc: SesionRequerida) -> Response:
        parametros = {"siguiente": _pantalla_actual(request)}
        if exc.motivo:
            parametros["motivo"] = exc.motivo
        destino = f"/web/entrar?{urlencode(parametros)}"
        if es_htmx(request):
            return Response(status_code=401, headers={"HX-Redirect": destino})
        return RedirectResponse(destino, status_code=303)

    @web.exception_handler(CSRFInvalido)
    def _csrf(request: Request, _: CSRFInvalido) -> Response:
        return responder_error(
            request,
            403,
            "La solicitud no se pudo verificar (la página venció o no vino de esta aplicación). "
            "Recargue la página e intente de nuevo.",
        )

    @web.exception_handler(AccesoDenegado)
    def _acceso(request: Request, exc: AccesoDenegado) -> Response:
        return responder_error(request, 403, f"Su rol ({etiqueta(exc.rol)}) no tiene permiso para esta pantalla.")

    @web.exception_handler(DatosInvalidosError)
    def _datos(request: Request, exc: DatosInvalidosError) -> Response:
        errores = list(exc.errores)
        if len(errores) == 1:
            return responder_error(request, 422, errores[0])
        return responder_error(request, 422, "Corrija lo siguiente:", errores)

    @web.exception_handler(ErrorDeDominio)
    def _dominio(request: Request, exc: ErrorDeDominio) -> Response:
        codigo = next((CODIGO_POR_ERROR[c] for c in type(exc).__mro__ if c in CODIGO_POR_ERROR), 422)
        return responder_error(request, codigo, str(exc))

    @web.exception_handler(RepositorioNoDisponibleError)
    def _sin_base(request: Request, exc: RepositorioNoDisponibleError) -> Response:
        return responder_error(request, 503, f"La base de datos no está disponible: {exc}")

    @web.exception_handler(CuentaNoSembradaError)
    def _no_sembrada(request: Request, exc: CuentaNoSembradaError) -> Response:
        return responder_error(request, 409, str(exc))

    @web.exception_handler(RequestValidationError)
    def _formulario(request: Request, exc: RequestValidationError) -> Response:
        campos = sorted({str(e["loc"][-1]) for e in exc.errors() if e.get("loc")})
        return responder_error(
            request, 422, "Revise los datos del formulario: hay campos vacíos o con un valor no válido.", campos
        )

    @web.exception_handler(StarletteHTTPException)
    def _http(request: Request, exc: StarletteHTTPException) -> Response:
        mensajes = {404: "La página o el registro que busca no existe.", 405: "Esa acción no se puede hacer así."}
        mensaje = mensajes.get(exc.status_code) if exc.detail in ("Not Found", "Method Not Allowed") else None
        return responder_error(request, exc.status_code, mensaje or str(exc.detail))

    @web.exception_handler(Exception)
    def _inesperado(request: Request, exc: Exception) -> Response:
        log.exception("Error inesperado en la interfaz web (%s %s)", request.method, request.url.path, exc_info=exc)
        return responder_error(request, 500, "Ocurrió un error inesperado. Si se repite, avise al administrador.")
