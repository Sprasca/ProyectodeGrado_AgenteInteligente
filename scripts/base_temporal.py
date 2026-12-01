"""Base temporal para las mediciones (scripts/medir_clasificacion.py --cola y scripts/prueba_carga.py).

Crea una base vacía en el mismo servidor de DATABASE_URL, la migra a head y hace que el proceso apunte a ella. La
función que devuelve la borra y deja DATABASE_URL como estaba: la base de trabajo nunca se toca. El usuario de
DATABASE_URL necesita permiso para crear bases de datos (como en las pruebas de integración).
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Callable
from pathlib import Path

import agente.composicion as composicion
from agente.config import get_settings

RAIZ = Path(__file__).resolve().parents[1]


def _olvidar_configuracion() -> None:
    """Lo que quedó en caché con la DATABASE_URL anterior (configuración, conexión, catálogo y contexto)."""
    from agente.infrastructure.db.session import fabrica_compartida

    get_settings.cache_clear()
    fabrica_compartida.cache_clear()
    composicion.catalogo_por_defecto.cache_clear()
    composicion.contexto_por_defecto.cache_clear()


def crear_base_temporal(prefijo: str = "agente_medicion") -> Callable[[], None]:
    """Base vacía y migrada en el servidor de DATABASE_URL, que pasa a apuntar a ella. Devuelve cómo borrarla."""
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, text
    from sqlalchemy.engine import make_url

    from agente.infrastructure.db.session import fabrica_compartida

    anterior = os.environ.get("DATABASE_URL")
    original = make_url(get_settings().database_url)
    nombre = f"{prefijo}_{uuid.uuid4().hex[:12]}"
    administracion = create_engine(original, isolation_level="AUTOCOMMIT")
    with administracion.connect() as conexion:
        conexion.execute(text(f'CREATE DATABASE "{nombre}"'))
    os.environ["DATABASE_URL"] = original.set(database=nombre).render_as_string(hide_password=False)
    _olvidar_configuracion()
    alembic = Config(str(RAIZ / "alembic.ini"))
    alembic.set_main_option("script_location", str(RAIZ / "migrations"))
    command.upgrade(alembic, "head")

    def borrar() -> None:
        fabrica_compartida().kw["bind"].dispose()
        if anterior is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = anterior
        _olvidar_configuracion()
        with administracion.connect() as conexion:
            conexion.execute(text(f'DROP DATABASE IF EXISTS "{nombre}" WITH (FORCE)'))
        administracion.dispose()

    return borrar
