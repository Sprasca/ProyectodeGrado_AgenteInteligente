"""Sesiones web de prueba por rol (sin pasar por el formulario de entrada).

sesion_web(cliente, rol) pone en el cliente la cookie de sesión del usuario de prueba de ese rol y devuelve los
encabezados con su token CSRF (los que htmx envía en cada petición).
"""

import re

from autenticacion_pruebas import USUARIOS

from agente.domain.enums import Rol
from agente.interfaces.web.sesion import COOKIE_SESION, crear_token_sesion


def csrf_de(rol: Rol) -> str:
    return f"csrf-de-prueba-{rol.value.lower()}-0123456789"


def sesion_web(cliente, rol: Rol, **opciones) -> dict[str, str]:
    token = crear_token_sesion(USUARIOS[rol], csrf_de(rol), **opciones)
    cliente.cookies.set(COOKIE_SESION, token, domain="testserver.local", path="/web")
    return {"X-CSRF-Token": csrf_de(rol)}


def htmx(encabezados: dict[str, str] | None = None, **otros: str) -> dict[str, str]:
    """Encabezados de una petición htmx (con los de la sesión, si se pasan)."""
    return {"HX-Request": "true", **(encabezados or {}), **otros}


def campo_csrf(html: str) -> str:
    return re.search(r'name="csrf" value="([^"]+)"', html).group(1)
