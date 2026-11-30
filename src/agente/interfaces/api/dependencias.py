"""Dependencias de las rutas: el catálogo y los repositorios (de la raíz de composición).

Las pruebas las reemplazan con app.dependency_overrides. Toda ruta exige un token válido (401) y el permiso de
su rol (403), excepto /salud y /auth/token: Autorizado (ver permisos.py)."""

from typing import Annotated

from fastapi import Depends

from ... import composicion
from ...application.clasificar_con_nlp import catalogo_por_defecto
from ...application.puertos.catalogo import RepositorioCatalogo
from ...application.puertos.jornada import RepositorioHorario
from ...application.puertos.notificaciones import RepositorioNotificaciones
from ...application.puertos.recepcion import RepositorioCarpetaVigilada
from ...application.puertos.reportes import RepositorioReportes
from ...application.puertos.transacciones import RepositorioTransacciones
from ...domain.puc import CatalogoPUC
from .permisos import autorizar

# Toda ruta exige un token válido (401) y el permiso de su rol (403), excepto /salud y /auth/token.
Autorizado = Depends(autorizar)


def get_catalogo() -> CatalogoPUC:
    """Catálogo según FUENTE_CATALOGO (en caché). Sin base de datos con "bd" → 503."""
    return catalogo_por_defecto()


Catalogo = Annotated[CatalogoPUC, Depends(get_catalogo)]


def get_repositorio(catalogo: Catalogo) -> RepositorioTransacciones:
    """Repositorio de transacciones. Las pruebas lo reemplazan con app.dependency_overrides."""
    return composicion.repositorio_transacciones(catalogo)


Repositorio = Annotated[RepositorioTransacciones, Depends(get_repositorio)]


def get_repositorio_catalogo() -> RepositorioCatalogo:
    """Cuentas y reglas en PostgreSQL. Cada cambio invalida la caché del catálogo de clasificación."""
    return composicion.repositorio_catalogo()


RepoCatalogo = Annotated[RepositorioCatalogo, Depends(get_repositorio_catalogo)]


def get_repositorio_reportes() -> RepositorioReportes:
    """Reportes diarios en PostgreSQL. Las pruebas lo reemplazan con app.dependency_overrides."""
    return composicion.repositorio_reportes()


RepoReportes = Annotated[RepositorioReportes, Depends(get_repositorio_reportes)]


def get_repositorio_horario() -> RepositorioHorario:
    """Horario de la jornada en PostgreSQL. Las pruebas lo reemplazan con app.dependency_overrides."""
    return composicion.repositorio_horario()


RepoHorario = Annotated[RepositorioHorario, Depends(get_repositorio_horario)]


def get_repositorio_carpeta_vigilada() -> RepositorioCarpetaVigilada:
    """Carpeta vigilada por la recepción automática, en PostgreSQL. Las pruebas la reemplazan."""
    return composicion.repositorio_carpeta_vigilada()


RepoCarpetaVigilada = Annotated[RepositorioCarpetaVigilada, Depends(get_repositorio_carpeta_vigilada)]


def get_repositorio_notificaciones() -> RepositorioNotificaciones:
    """Notificaciones en PostgreSQL. Las pruebas lo reemplazan con app.dependency_overrides."""
    return composicion.repositorio_notificaciones()


RepoNotificaciones = Annotated[RepositorioNotificaciones, Depends(get_repositorio_notificaciones)]
