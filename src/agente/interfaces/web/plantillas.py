"""Las plantillas Jinja2 de la web y cómo se responde: una página, un fragmento (htmx) o una redirección."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import Request
from fastapi.responses import RedirectResponse, Response
from fastapi.templating import Jinja2Templates

from ...application.permisos import Permiso
from ...config import get_settings
from . import formato
from .permisos import menu_de, puede
from .sesion import es_htmx, leer_aviso, poner_aviso

DIRECTORIO = Path(__file__).parent
plantillas = Jinja2Templates(directory=DIRECTORIO / "plantillas")
plantillas.env.filters.update(formato.FILTROS)
plantillas.env.globals["Permiso"] = Permiso
plantillas.env.trim_blocks = True
plantillas.env.lstrip_blocks = True
VERSION_HTMX = "2.0.4"


def _contexto(request: Request, contexto: dict[str, Any] | None) -> dict[str, Any]:
    settings = get_settings()
    sesion = getattr(request.state, "sesion", None)
    usuario = sesion.usuario if sesion else None
    # Mientras el usuario escribe, app.js renueva la sesión a lo sumo cada tercio del tiempo de inactividad.
    renovar_ms = max(60_000, settings.sesion_web_inactividad_min * 60_000 // 3)
    return {
        "sesion": sesion,
        "usuario": usuario,
        "csrf": sesion.csrf if sesion else "",
        "menu": menu_de(usuario.rol) if usuario else [],
        "puede": (lambda permiso: puede(usuario.rol, permiso)) if usuario else (lambda _: False),
        "intervalo": settings.web_actualizacion_segundos,
        "inactividad_min": settings.sesion_web_inactividad_min,
        "renovar_ms": renovar_ms,
        "ruta_actual": request.url.path,
        "version_htmx": VERSION_HTMX,
        "aviso": leer_aviso(request),
    } | (contexto or {})


def pagina(
    request: Request,
    plantilla: str,
    contexto: dict[str, Any] | None = None,
    *,
    status_code: int = 200,
    headers: dict[str, str] | None = None,
) -> Response:
    """Una página completa o, en una petición htmx, el fragmento que se pidió (la misma plantilla)."""
    return plantillas.TemplateResponse(
        request, plantilla, _contexto(request, contexto), status_code=status_code, headers=headers
    )


def redirigir(request: Request, destino: str, aviso: str | None = None, clase: str = "exito") -> Response:
    """
    Después de una acción, a la pantalla que corresponde (POST, redirección y GET), con un aviso opcional.
    En htmx, con la cabecera HX-Redirect (htmx cambia de página); si no, con un 303.
    """
    respuesta: Response
    if es_htmx(request):
        respuesta = Response(status_code=200, headers={"HX-Redirect": destino})
    else:
        respuesta = RedirectResponse(destino, status_code=303)
    if aviso:
        poner_aviso(respuesta, aviso, clase)
    return respuesta
