"""La interfaz web (Fase 7B): Jinja2 y htmx sobre los mismos casos de uso que la API.

Se sirve en /web desde la misma aplicación de la API (interfaces/api/app.py la monta), con el comando de siempre:
    uv run uvicorn agente.api.main:app --reload       →  http://127.0.0.1:8000/web/
"""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles

from ..enrutamiento import registrar_plano
from .errores import registrar_manejadores
from .plantillas import DIRECTORIO
from .rutas import auditoria as rutas_auditoria
from .rutas import bandeja as rutas_bandeja
from .rutas import cargar as rutas_cargar
from .rutas import catalogo as rutas_catalogo
from .rutas import horario as rutas_horario
from .rutas import jornada as rutas_jornada
from .rutas import reportes as rutas_reportes
from .rutas import revision as rutas_revision
from .rutas import sesion as rutas_sesion
from .rutas import transacciones as rutas_transacciones
from .rutas import usuarios as rutas_usuarios
from .sesion import COOKIE_AVISO, COOKIE_SESION, RUTA_COOKIES, renovar

# Solo recursos propios: htmx y app.js se sirven desde estatico/ (sin CDN), sin scripts ni estilos en línea.
POLITICA_DE_CONTENIDO = (
    "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    "form-action 'self'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'"
)

web = FastAPI(title="Agente inteligente PUC: interfaz web", docs_url=None, redoc_url=None, openapi_url=None)
web.mount("/estatico", StaticFiles(directory=DIRECTORIO / "estatico"), name="estatico")
registrar_manejadores(web)


@web.middleware("http")
async def _sesion_y_cabeceras(request: Request, call_next):
    respuesta = await call_next(request)
    cookies = respuesta.headers.getlist("set-cookie")
    if not any(c.startswith(f"{COOKIE_SESION}=") for c in cookies):
        renovar(request, respuesta)
    if getattr(request.state, "borrar_aviso", False) and not any(c.startswith(f"{COOKIE_AVISO}=") for c in cookies):
        respuesta.delete_cookie(COOKIE_AVISO, path=RUTA_COOKIES)
    respuesta.headers.setdefault("Content-Security-Policy", POLITICA_DE_CONTENIDO)
    respuesta.headers.setdefault("X-Content-Type-Options", "nosniff")
    respuesta.headers.setdefault("X-Frame-Options", "DENY")
    respuesta.headers.setdefault("Referrer-Policy", "same-origin")
    if not request.url.path.startswith("/web/estatico/"):
        # Las pantallas muestran datos contables: no se guardan en la caché del navegador.
        respuesta.headers.setdefault("Cache-Control", "no-store")
    return respuesta


# Un router por tema (rutas/).
RUTAS = (
    rutas_sesion,
    rutas_bandeja,
    rutas_jornada,
    rutas_cargar,
    rutas_transacciones,
    rutas_revision,
    rutas_reportes,
    rutas_auditoria,
    rutas_catalogo,
    rutas_horario,
    rutas_usuarios,
)
for _modulo in RUTAS:
    registrar_plano(web, _modulo.router)
