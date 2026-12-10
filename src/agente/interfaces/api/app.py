"""La aplicación FastAPI: ciclo de vida, CORS, manejo de errores, los routers de cada tema y la interfaz web (/web).

Se ejecuta con: uv run uvicorn agente.api.main:app --reload (agente.api.main la reexporta) o
uv run uvicorn agente.interfaces.api.app:app --reload."""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse

from ... import composicion
from ...application.cola_llm import iniciar_trabajador
from ...application.conocimiento import precalentar_en_segundo_plano
from ...config import get_settings
from ..enrutamiento import registrar_plano
from ..web.app import web
from .autenticacion import validar_secreto
from .errores import registrar_manejadores
from .rutas import autenticacion, catalogo, facturas, notificaciones, reportes, transacciones, usuarios

# Sin JWT_SECRETO (o con uno demasiado corto) la API no arranca.
validar_secreto(get_settings())


@asynccontextmanager
async def _ciclo_de_vida(_: FastAPI):
    # Un catálogo inválido (roles_cuentas.csv apunta a una cuenta que no existe...) impide arrancar, con el mensaje.
    composicion.verificar_catalogo_al_arrancar()
    # El modelo de embeddings se carga en segundo plano al arrancar (RF03: menos de 3 s por clasificación).
    precalentar_en_segundo_plano(get_settings())
    # Trabajador de la cola del LLM (si el vigilante también corre, el candado de la base deja trabajar a uno).
    trabajador = iniciar_trabajador(get_settings())
    yield
    if trabajador is not None:
        hilo, detener = trabajador
        detener.set()
        hilo.join(timeout=15)


app = FastAPI(title="Agente inteligente PUC", version="0.3.0", lifespan=_ciclo_de_vida)
# CORS solo para los orígenes de CORS_ORIGENES (vacío por defecto: ningún navegador de otro origen).
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origenes,
    allow_methods=["GET", "POST", "PUT"],
    allow_headers=["Authorization", "Content-Type"],
    expose_headers=["Content-Disposition", "X-Contenido-SHA256"],
)
registrar_manejadores(app)


@app.get("/salud")
def salud():
    """Sin token (healthcheck del contenedor): {"estado": "ok"} si la base responde; si no, 503 sin detalles."""
    if composicion.base_responde():
        return {"estado": "ok"}
    return JSONResponse({"estado": "no disponible"}, status_code=503)


# Un router por tema (rutas/), en este orden.
for _modulo in (autenticacion, facturas, transacciones, catalogo, reportes, notificaciones, usuarios):
    registrar_plano(app, _modulo.router)

# La interfaz web (Jinja2 y htmx) en /web, con los mismos casos de uso. No es parte de la API: no tiene rutas en
# app.routes (la matriz de permisos de la API no cambia) ni aparece en /docs.
app.mount("/web", web)


def _a_la_web(_request) -> RedirectResponse:
    return RedirectResponse("/web/", status_code=307)


app.router.add_route("/", _a_la_web, include_in_schema=False)
