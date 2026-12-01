"""Entorno de la API y de la interfaz web para las pruebas unitarias: repositorios en memoria y tres usuarios."""

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from repositorio_carpeta_memoria import RepositorioCarpetaVigiladaMemoria
from repositorio_catalogo_memoria import RepositorioCatalogoMemoria
from repositorio_jornada_memoria import RepositorioHorarioMemoria
from repositorio_memoria import RepositorioMemoria
from repositorio_notificaciones_memoria import RepositorioNotificacionesMemoria
from repositorio_reportes_memoria import RepositorioReportesMemoria

from agente.api.main import app
from agente.application.clasificar_con_nlp import invalidar_catalogo
from agente.interfaces.api.autenticacion import get_repositorio_usuarios
from agente.interfaces.api.dependencias import (
    get_repositorio,
    get_repositorio_carpeta_vigilada,
    get_repositorio_catalogo,
    get_repositorio_horario,
    get_repositorio_notificaciones,
    get_repositorio_reportes,
)
from agente.interfaces.web.app import web


@pytest.fixture(autouse=True)
def base_que_responde(monkeypatch):
    """GET /salud consulta la base (SELECT 1): en las pruebas unitarias, sin PostgreSQL, responde que sí."""
    import agente.composicion as composicion

    monkeypatch.setattr(composicion, "base_responde", lambda: True)


@pytest.fixture
def entorno_api(catalogo, usuarios_api):
    horario = RepositorioHorarioMemoria()
    notificaciones = RepositorioNotificacionesMemoria(usuarios_api.listar)
    transacciones = RepositorioMemoria(catalogo, horario=horario, notificaciones=notificaciones)
    reglas = RepositorioCatalogoMemoria.desde_catalogo(catalogo, al_cambiar=invalidar_catalogo)
    app.dependency_overrides[get_repositorio] = lambda: transacciones
    app.dependency_overrides[get_repositorio_catalogo] = lambda: reglas
    reportes = RepositorioReportesMemoria(transacciones)
    app.dependency_overrides[get_repositorio_reportes] = lambda: reportes
    app.dependency_overrides[get_repositorio_horario] = lambda: horario
    app.dependency_overrides[get_repositorio_notificaciones] = lambda: notificaciones
    carpetas = RepositorioCarpetaVigiladaMemoria()
    app.dependency_overrides[get_repositorio_carpeta_vigilada] = lambda: carpetas
    yield SimpleNamespace(
        cliente=TestClient(app),
        transacciones=transacciones,
        reglas=reglas,
        usuarios=usuarios_api,
        reportes=reportes,
        horario=horario,
        notificaciones=notificaciones,
        carpetas=carpetas,
    )
    app.dependency_overrides.clear()


@pytest.fixture
def entorno_web(entorno_api):
    """El mismo entorno, para la interfaz web (/web): sus dependencias se reemplazan en la subaplicación web."""
    web.dependency_overrides.update(app.dependency_overrides)
    web.dependency_overrides[get_repositorio_usuarios] = lambda: entorno_api.usuarios
    entorno_api.cliente.follow_redirects = False
    yield entorno_api
    web.dependency_overrides.clear()
