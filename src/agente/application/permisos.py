"""Qué puede hacer cada rol (manual, 2.3.1 Seguridad). Lo comparten la API y la interfaz web.

- Permiso: las acciones que se autorizan.
- PERMISOS_POR_ROL: qué permisos tiene cada rol.

Cada interfaz decide qué permiso exige cada una de sus rutas (la API en interfaces/api/permisos.py y la web en
interfaces/web/permisos.py); ninguna define permisos propios.
"""

from __future__ import annotations

from enum import StrEnum

from ..domain.enums import Rol


class Permiso(StrEnum):
    LEER = "LEER"  # consultar transacciones, eventos, documentos, cuentas y reglas
    CARGAR_FACTURAS = "CARGAR_FACTURAS"
    RESOLVER_TRANSACCIONES = "RESOLVER_TRANSACCIONES"  # aprobar, corregir, rechazar
    ADMINISTRAR_CATALOGO = "ADMINISTRAR_CATALOGO"  # crear cuentas; crear, editar, activar y desactivar reglas
    ADMINISTRAR_USUARIOS = "ADMINISTRAR_USUARIOS"
    CONSOLIDAR_REPORTES = "CONSOLIDAR_REPORTES"  # cerrar la jornada (RF06)
    EXPORTAR_REPORTES = "EXPORTAR_REPORTES"  # autorizar y exportar en un solo paso (RF07)
    ANULAR_REPORTES = "ANULAR_REPORTES"  # anular un reporte CONSOLIDADO (ampliación del manual)
    CONFIGURAR_JORNADA = "CONFIGURAR_JORNADA"  # cambiar la hora de apertura y de cierre de la jornada
    # Cada usuario solo ve y atiende sus propias notificaciones (lo decide el repositorio, no la ruta).
    LEER_NOTIFICACIONES = "LEER_NOTIFICACIONES"
    ATENDER_NOTIFICACIONES = "ATENDER_NOTIFICACIONES"


PERMISOS_POR_ROL: dict[Rol, frozenset[Permiso]] = {
    Rol.CONTADOR: frozenset(
        {
            Permiso.LEER,
            Permiso.RESOLVER_TRANSACCIONES,
            Permiso.ADMINISTRAR_CATALOGO,
            Permiso.CONSOLIDAR_REPORTES,
            Permiso.EXPORTAR_REPORTES,
            Permiso.ANULAR_REPORTES,
            Permiso.CONFIGURAR_JORNADA,
            Permiso.LEER_NOTIFICACIONES,
            Permiso.ATENDER_NOTIFICACIONES,
        }
    ),
    Rol.AUXILIAR: frozenset(
        {
            Permiso.LEER,
            Permiso.CARGAR_FACTURAS,
            Permiso.CONSOLIDAR_REPORTES,
            Permiso.LEER_NOTIFICACIONES,
            Permiso.ATENDER_NOTIFICACIONES,
        }
    ),
    # El ADMIN administra usuarios y, como responsable de mantenimiento, recibe las notificaciones técnicas.
    # No lee ni resuelve transacciones ni edita reglas.
    Rol.ADMIN: frozenset({Permiso.ADMINISTRAR_USUARIOS, Permiso.LEER_NOTIFICACIONES, Permiso.ATENDER_NOTIFICACIONES}),
}


def tiene_permiso(rol: Rol, permiso: Permiso) -> bool:
    return permiso in PERMISOS_POR_ROL.get(rol, frozenset())
