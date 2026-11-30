"""Registro de rutas que comparten la API y la interfaz web."""

import inspect

from fastapi import APIRouter, FastAPI
from fastapi.routing import APIRoute


def registrar_plano(app: FastAPI, router: APIRouter) -> None:
    """
    Registra cada ruta del router directamente en la aplicación, con los mismos parámetros con que se declaró.
    Desde FastAPI 0.16x, include_router agrega el router como un solo elemento de app.routes; aquí cada ruta queda
    en app.routes, que recorren las matrices de permisos (api/permisos.py, web/permisos.py) y sus pruebas.
    """
    parametros = inspect.signature(APIRouter.add_api_route).parameters
    for ruta in router.routes:
        assert isinstance(ruta, APIRoute), ruta
        opciones = {
            p: getattr(ruta, p) for p in parametros if p not in ("self", "path", "endpoint") and hasattr(ruta, p)
        }
        app.router.add_api_route(ruta.path, ruta.endpoint, **opciones)
