"""Permisos de la API: ÚNICO lugar donde se decide qué permiso exige cada ruta.

- PERMISOS_POR_ROL (qué puede hacer cada rol) está en agente.application.permisos, compartido con la web.
- PERMISO_POR_RUTA: qué permiso exige cada (método, ruta).
Una ruta protegida que no esté en PERMISO_POR_RUTA queda negada para todos (403).
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, HTTPException, Request, status

from ...application.permisos import PERMISOS_POR_ROL as PERMISOS_POR_ROL
from ...application.permisos import Permiso as Permiso
from ...application.permisos import tiene_permiso as tiene_permiso
from ...domain.usuarios import Usuario
from .autenticacion import usuario_actual

PERMISO_POR_RUTA: dict[tuple[str, str], Permiso] = {
    # Facturas
    ("POST", "/facturas/clasificar"): Permiso.CARGAR_FACTURAS,
    ("POST", "/carpeta/procesar"): Permiso.CARGAR_FACTURAS,
    # Carpeta vigilada por la recepción automática: la consultan el contador y el auxiliar; la cambia el auxiliar.
    ("GET", "/recepcion/carpeta"): Permiso.LEER,
    ("GET", "/recepcion/carpeta/historial"): Permiso.LEER,
    ("PUT", "/recepcion/carpeta"): Permiso.CARGAR_FACTURAS,
    # Transacciones
    ("GET", "/transacciones"): Permiso.LEER,
    ("GET", "/transacciones/{id_transaccion}"): Permiso.LEER,
    ("GET", "/transacciones/{id_transaccion}/eventos"): Permiso.LEER,
    ("GET", "/transacciones/{id_transaccion}/documento"): Permiso.LEER,
    ("POST", "/transacciones/{id_transaccion}/aprobar"): Permiso.RESOLVER_TRANSACCIONES,
    ("POST", "/transacciones/{id_transaccion}/corregir"): Permiso.RESOLVER_TRANSACCIONES,
    ("POST", "/transacciones/{id_transaccion}/rechazar"): Permiso.RESOLVER_TRANSACCIONES,
    # Catálogo y reglas (RF09)
    ("GET", "/catalogo/cuentas"): Permiso.LEER,
    ("POST", "/catalogo/cuentas"): Permiso.ADMINISTRAR_CATALOGO,
    ("GET", "/reglas"): Permiso.LEER,
    ("GET", "/reglas/{codigo}"): Permiso.LEER,
    ("GET", "/reglas/{codigo}/historial"): Permiso.LEER,
    ("POST", "/reglas"): Permiso.ADMINISTRAR_CATALOGO,
    ("PUT", "/reglas/{codigo}"): Permiso.ADMINISTRAR_CATALOGO,
    ("POST", "/reglas/{codigo}/activar"): Permiso.ADMINISTRAR_CATALOGO,
    ("POST", "/reglas/{codigo}/desactivar"): Permiso.ADMINISTRAR_CATALOGO,
    # Reportes diarios (RF06, RF07). La descarga del XML es lectura: el auxiliar lo carga en el ERP.
    # El horario lo consultan el contador y el auxiliar; solo el contador lo cambia.
    ("POST", "/reportes/consolidar"): Permiso.CONSOLIDAR_REPORTES,
    ("GET", "/reportes"): Permiso.LEER,
    ("GET", "/reportes/jornada"): Permiso.LEER,
    ("GET", "/reportes/horario"): Permiso.LEER,
    ("GET", "/reportes/horario/historial"): Permiso.LEER,
    ("PUT", "/reportes/horario"): Permiso.CONFIGURAR_JORNADA,
    ("GET", "/reportes/{id_reporte}"): Permiso.LEER,
    ("GET", "/reportes/{id_reporte}/eventos"): Permiso.LEER,
    ("GET", "/reportes/{id_reporte}/xml"): Permiso.LEER,
    ("POST", "/reportes/{id_reporte}/exportar"): Permiso.EXPORTAR_REPORTES,
    ("POST", "/reportes/{id_reporte}/anular"): Permiso.ANULAR_REPORTES,
    # Notificaciones (RF04): los tres roles, cada uno con las suyas.
    ("GET", "/notificaciones"): Permiso.LEER_NOTIFICACIONES,
    ("GET", "/notificaciones/no-leidas/total"): Permiso.LEER_NOTIFICACIONES,
    ("POST", "/notificaciones/leer-todas"): Permiso.LEER_NOTIFICACIONES,
    ("POST", "/notificaciones/{id_notificacion}/leer"): Permiso.LEER_NOTIFICACIONES,
    ("POST", "/notificaciones/{id_notificacion}/atender"): Permiso.ATENDER_NOTIFICACIONES,
    # Usuarios
    ("GET", "/usuarios"): Permiso.ADMINISTRAR_USUARIOS,
    ("POST", "/usuarios"): Permiso.ADMINISTRAR_USUARIOS,
    ("PUT", "/usuarios/{id_usuario}"): Permiso.ADMINISTRAR_USUARIOS,
}

# Rutas sin token.
RUTAS_PUBLICAS: frozenset[tuple[str, str]] = frozenset({("GET", "/salud"), ("POST", "/auth/token")})


def autorizar(request: Request, usuario: Annotated[Usuario, Depends(usuario_actual)]) -> Usuario:
    """Sin token → 401 (en usuario_actual). Rol sin el permiso de la ruta → 403."""
    metodo = "GET" if request.method == "HEAD" else request.method
    ruta = request.scope["route"].path
    permiso = PERMISO_POR_RUTA.get((metodo, ruta))
    if permiso is None or not tiene_permiso(usuario.rol, permiso):
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"El rol {usuario.rol} no tiene permiso para {metodo} {ruta}.")
    return usuario


UsuarioAutorizado = Annotated[Usuario, Depends(autorizar)]
