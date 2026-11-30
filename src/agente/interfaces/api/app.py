"""La aplicación FastAPI: ciclo de vida, CORS, manejo de errores y los routers de cada tema.

Se ejecuta con: uv run uvicorn agente.api.main:app --reload (agente.api.main la reexporta) o
uv run uvicorn agente.interfaces.api.app:app --reload."""

import inspect
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.routing import APIRoute

from ...application.cola_llm import iniciar_trabajador
from ...application.conocimiento import precalentar_en_segundo_plano
from ...config import get_settings
from .autenticacion import validar_secreto
from .errores import registrar_manejadores
from .rutas import autenticacion, catalogo, facturas, notificaciones, reportes, transacciones, usuarios

# Sin JWT_SECRETO (o con uno demasiado corto) la API no arranca.
validar_secreto(get_settings())


@asynccontextmanager
async def _ciclo_de_vida(_: FastAPI):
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
def salud() -> dict:
    return {"estado": "ok"}


def _registrar_plano(app: FastAPI, router: APIRouter) -> None:
    """
    Registra cada ruta del router directamente en la aplicación, con los mismos parámetros con que se declaró.
    Desde FastAPI 0.16x, include_router agrega el router como un solo elemento de app.routes; aquí cada ruta queda
    en app.routes, que recorren la matriz de permisos (permisos.py) y sus pruebas.
    """
    parametros = inspect.signature(APIRouter.add_api_route).parameters
    for ruta in router.routes:
        assert isinstance(ruta, APIRoute), ruta
        opciones = {
            p: getattr(ruta, p) for p in parametros if p not in ("self", "path", "endpoint") and hasattr(ruta, p)
        }
        app.router.add_api_route(ruta.path, ruta.endpoint, **opciones)


# Un router por tema (rutas/), en este orden.
for _modulo in (autenticacion, facturas, transacciones, catalogo, reportes, notificaciones, usuarios):
    _registrar_plano(app, _modulo.router)
