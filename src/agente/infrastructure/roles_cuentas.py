"""Lectura de data/puc/roles_cuentas.csv: la cuenta que el contador asigna a cada rol contable (columnas rol,cuenta).

El archivo es opcional: si no existe, ningún rol tiene cuenta asignada y el catálogo resuelve los roles como siempre.
La validación (rol conocido, cuenta en el catálogo) la hace el CatalogoPUC al recibir los roles.
"""

from __future__ import annotations

import csv
from pathlib import Path

from ..domain.errors import RolesCuentasInvalidosError
from ..domain.puc import ARCHIVO_ROLES, CatalogoPUC

NOMBRE_ARCHIVO = "roles_cuentas.csv"


def leer_roles_cuentas(ruta: Path) -> dict[str, str]:
    """rol → cuenta. Ignora las filas vacías; un rol repetido o una fila incompleta es un error claro."""
    if not ruta.is_file():
        return {}
    roles: dict[str, str] = {}
    errores: list[str] = []
    with ruta.open(encoding="utf-8", newline="") as f:
        lector = csv.DictReader(f)
        if lector.fieldnames is None or {"rol", "cuenta"} - set(lector.fieldnames):
            raise RolesCuentasInvalidosError(f"{ARCHIVO_ROLES} debe tener las columnas rol,cuenta.")
        for numero, fila in enumerate(lector, start=2):
            rol, cuenta = (fila.get("rol") or "").strip(), (fila.get("cuenta") or "").strip()
            if not rol and not cuenta:
                continue
            if not rol or not cuenta:
                errores.append(f"la línea {numero} está incompleta (rol {rol!r}, cuenta {cuenta!r})")
            elif rol in roles:
                errores.append(f"el rol {rol!r} está repetido (línea {numero})")
            else:
                roles[rol] = cuenta
    if errores:
        raise RolesCuentasInvalidosError(f"{ARCHIVO_ROLES} no es válido: {'; '.join(errores)}.")
    return roles


def roles_de(directorio: Path) -> dict[str, str]:
    """Los roles de <directorio>/roles_cuentas.csv (data/puc)."""
    return leer_roles_cuentas(directorio / NOMBRE_ARCHIVO)


def catalogo_desde_csv(directorio: Path) -> CatalogoPUC:
    """Catálogo completo de data/puc: cuentas, reglas y roles (FUENTE_CATALOGO=csv)."""
    return CatalogoPUC.desde_csv(directorio, roles_de(directorio))
