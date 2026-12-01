"""Carpeta vigilada relativa a RAIZ_CARPETAS_VIGILADAS

Hasta la 0015 la carpeta vigilada se guardaba con su ruta absoluta. Con la instalación con Docker y el modo de
desarrollo compartiendo la misma base, cada cambio de modo dejaba guardada una ruta que no existe en el otro
(C:/... dentro del contenedor, /facturas/... en Windows). Desde la 0016 se guarda relativa a la raíz ('' es la raíz)
y cada proceso la ubica con su propia RAIZ_CARPETAS_VIGILADAS.

Esta migración convierte las filas absolutas que quedan dentro de la RAIZ_CARPETAS_VIGILADAS del entorno donde corre
(la del .env en desarrollo, /facturas en Docker). Las demás quedan como estaban: el vigilante las ignora con un ERROR
y vigila DIRECTORIO_ENTRADA, como antes, hasta que se elija otra carpeta. No cambia el esquema.

Revision ID: 0016
Revises: 0015
"""

from pathlib import Path, PurePosixPath, PureWindowsPath

import sqlalchemy as sa
from alembic import op

from agente.config import get_settings

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def _raiz() -> Path:
    return get_settings().raiz_carpetas_vigiladas.resolve()


def upgrade() -> None:
    conexion = op.get_bind()
    raiz = _raiz()
    for id_, ruta in conexion.execute(sa.text("SELECT id, ruta FROM carpeta_vigilada")).all():
        absoluta = Path(ruta)
        if not absoluta.is_absolute():
            continue  # ya relativa, o absoluta de otro sistema (C:/... en Linux): queda igual
        destino = absoluta.resolve()
        if not destino.is_relative_to(raiz):
            continue
        relativa = destino.relative_to(raiz).as_posix()
        conexion.execute(
            sa.text("UPDATE carpeta_vigilada SET ruta = :ruta WHERE id = :id"),
            {"ruta": "" if relativa == "." else relativa, "id": id_},
        )


def _absoluta_en_algun_sistema(ruta: str) -> bool:
    return PurePosixPath(ruta).is_absolute() or PureWindowsPath(ruta).is_absolute()


def downgrade() -> None:
    """Las relativas vuelven a ser absolutas con la raíz del entorno donde corre; las absolutas quedan igual."""
    conexion = op.get_bind()
    raiz = _raiz()
    for id_, ruta in conexion.execute(sa.text("SELECT id, ruta FROM carpeta_vigilada")).all():
        if _absoluta_en_algun_sistema(ruta):
            continue
        conexion.execute(
            sa.text("UPDATE carpeta_vigilada SET ruta = :ruta WHERE id = :id"),
            {"ruta": str(raiz / ruta) if ruta else str(raiz), "id": id_},
        )
