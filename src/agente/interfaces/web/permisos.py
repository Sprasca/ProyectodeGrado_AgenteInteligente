"""Permisos de la interfaz web: ÚNICO lugar donde se decide qué permiso exige cada pantalla y cada acción.

Los permisos de cada rol son los mismos de la API (agente.application.permisos). PERMISO_POR_PANTALLA usa las
rutas relativas a /web. None: basta con haber iniciado sesión (inicio, salir, renovar la sesión). Una ruta que no
esté aquí queda negada para todos (403). MENU es lo que ve cada rol en la barra de navegación.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Request

from ...application.permisos import Permiso, tiene_permiso
from ...domain.enums import Rol
from .sesion import Sesion, SesionActual

PERMISO_POR_PANTALLA: dict[tuple[str, str], Permiso | None] = {
    # Sesión
    ("GET", "/"): None,
    ("POST", "/salir"): None,
    ("POST", "/sesion/renovar"): None,
    # Bandeja de notificaciones (RF04): los tres roles, cada uno con las suyas.
    ("GET", "/bandeja"): Permiso.LEER_NOTIFICACIONES,
    ("GET", "/bandeja/no-leidas"): Permiso.LEER_NOTIFICACIONES,
    ("POST", "/bandeja/leer-todas"): Permiso.LEER_NOTIFICACIONES,
    ("POST", "/bandeja/{id_notificacion}/leer"): Permiso.LEER_NOTIFICACIONES,
    ("POST", "/bandeja/{id_notificacion}/atender"): Permiso.ATENDER_NOTIFICACIONES,
    # Jornada (RF06): la consultan el contador y el auxiliar; consolidan los dos.
    ("GET", "/jornada"): Permiso.LEER,
    ("GET", "/jornada/estado"): Permiso.LEER,
    ("POST", "/jornada/consolidar"): Permiso.CONSOLIDAR_REPORTES,
    # Carga manual de facturas (RF01): el auxiliar.
    ("GET", "/cargar"): Permiso.CARGAR_FACTURAS,
    ("POST", "/cargar"): Permiso.CARGAR_FACTURAS,
    ("POST", "/cargar/carpeta"): Permiso.CARGAR_FACTURAS,  # la carpeta que vigila la recepción automática
    # Transacciones del día, cola del LLM y detalle (solo lectura): el contador y el auxiliar.
    ("GET", "/transacciones"): Permiso.LEER,
    ("GET", "/transacciones/tabla"): Permiso.LEER,
    ("GET", "/transacciones/{id_transaccion}"): Permiso.LEER,
    ("GET", "/transacciones/{id_transaccion}/documento"): Permiso.LEER,
    # Revisión (RF05): la bandeja de alertas y aprobar, corregir o rechazar, solo el contador.
    ("GET", "/alertas"): Permiso.RESOLVER_TRANSACCIONES,
    ("GET", "/alertas/tabla"): Permiso.RESOLVER_TRANSACCIONES,
    ("GET", "/alertas/cantidad"): Permiso.RESOLVER_TRANSACCIONES,
    ("POST", "/transacciones/{id_transaccion}/aprobar"): Permiso.RESOLVER_TRANSACCIONES,
    ("POST", "/transacciones/{id_transaccion}/corregir"): Permiso.RESOLVER_TRANSACCIONES,
    ("POST", "/transacciones/{id_transaccion}/rechazar"): Permiso.RESOLVER_TRANSACCIONES,
    # Reportes (RF06, RF07): los consultan y descargan el contador y el auxiliar; solo el contador los exporta
    # y los anula.
    ("GET", "/reportes"): Permiso.LEER,
    ("GET", "/reportes/{id_reporte}"): Permiso.LEER,
    ("GET", "/reportes/{id_reporte}/xml"): Permiso.LEER,
    ("POST", "/reportes/{id_reporte}/exportar"): Permiso.EXPORTAR_REPORTES,
    ("POST", "/reportes/{id_reporte}/anular"): Permiso.ANULAR_REPORTES,
    # Auditoría (RF08): es lectura, como GET /transacciones en la API (el contador y el auxiliar).
    ("GET", "/auditoria"): Permiso.LEER,
    # Catálogo (RF09): lo consultan el contador y el auxiliar; solo el contador lo cambia.
    ("GET", "/reglas"): Permiso.LEER,
    ("GET", "/reglas/nueva"): Permiso.ADMINISTRAR_CATALOGO,
    ("POST", "/reglas"): Permiso.ADMINISTRAR_CATALOGO,
    ("GET", "/reglas/{codigo}"): Permiso.LEER,
    ("POST", "/reglas/{codigo}"): Permiso.ADMINISTRAR_CATALOGO,
    ("POST", "/reglas/{codigo}/activar"): Permiso.ADMINISTRAR_CATALOGO,
    ("POST", "/reglas/{codigo}/desactivar"): Permiso.ADMINISTRAR_CATALOGO,
    ("GET", "/cuentas"): Permiso.LEER,
    ("POST", "/cuentas"): Permiso.ADMINISTRAR_CATALOGO,
    # Horario de la jornada: lo consultan el contador y el auxiliar; solo el contador lo cambia.
    ("GET", "/horario"): Permiso.LEER,
    ("POST", "/horario"): Permiso.CONFIGURAR_JORNADA,
    # Usuarios: solo el ADMIN.
    ("GET", "/usuarios"): Permiso.ADMINISTRAR_USUARIOS,
    ("POST", "/usuarios"): Permiso.ADMINISTRAR_USUARIOS,
    ("GET", "/usuarios/{id_usuario}"): Permiso.ADMINISTRAR_USUARIOS,
    ("POST", "/usuarios/{id_usuario}"): Permiso.ADMINISTRAR_USUARIOS,
}

# Sin sesión: el formulario de entrada.
RUTAS_PUBLICAS: frozenset[tuple[str, str]] = frozenset({("GET", "/entrar"), ("POST", "/entrar")})


@dataclass(frozen=True)
class EntradaMenu:
    etiqueta: str
    ruta: str  # relativa a /web
    permiso: Permiso


MENU: tuple[EntradaMenu, ...] = (
    EntradaMenu("Alertas", "/alertas", Permiso.RESOLVER_TRANSACCIONES),
    EntradaMenu("Jornada", "/jornada", Permiso.LEER),
    EntradaMenu("Cargar facturas", "/cargar", Permiso.CARGAR_FACTURAS),
    EntradaMenu("Transacciones del día", "/transacciones", Permiso.LEER),
    EntradaMenu("Reportes", "/reportes", Permiso.LEER),
    EntradaMenu("Auditoría", "/auditoria", Permiso.LEER),
    EntradaMenu("Reglas y cuentas", "/reglas", Permiso.LEER),
    EntradaMenu("Horario", "/horario", Permiso.CONFIGURAR_JORNADA),
    EntradaMenu("Usuarios", "/usuarios", Permiso.ADMINISTRAR_USUARIOS),
    EntradaMenu("Notificaciones", "/bandeja", Permiso.LEER_NOTIFICACIONES),
)


def menu_de(rol: Rol) -> list[EntradaMenu]:
    return [e for e in MENU if tiene_permiso(rol, e.permiso)]


def puede(rol: Rol, permiso: Permiso) -> bool:
    return tiene_permiso(rol, permiso)


class AccesoDenegado(Exception):  # noqa: N818  (se responde con la página 403)
    def __init__(self, rol: Rol) -> None:
        super().__init__(rol)
        self.rol = rol


def autorizar_web(request: Request, sesion: SesionActual) -> Sesion:
    """Sin sesión → al inicio de sesión (en sesion_actual). Rol sin el permiso de la pantalla → 403."""
    metodo = "GET" if request.method == "HEAD" else request.method
    clave = (metodo, request.scope["route"].path)
    if clave not in PERMISO_POR_PANTALLA:
        raise AccesoDenegado(sesion.usuario.rol)
    permiso = PERMISO_POR_PANTALLA[clave]
    if permiso is not None and not tiene_permiso(sesion.usuario.rol, permiso):
        raise AccesoDenegado(sesion.usuario.rol)
    return sesion


SesionAutorizada = Annotated[Sesion, Depends(autorizar_web)]
