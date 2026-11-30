"""Casos de uso de los usuarios: iniciar sesión y administrarlos (solo el ADMIN).

Las reglas (contraseña mínima, nombre único, no dejar el sistema sin un ADMIN activo) son del dominio y las
aplica el repositorio. La contraseña se guarda cifrada (Argon2id): la aplicación nunca la ve guardada.
"""

from __future__ import annotations

from ..domain.enums import Rol
from ..domain.usuarios import Usuario
from .puertos.usuarios import RepositorioUsuarios


def autenticar(repositorio: RepositorioUsuarios, nombre_usuario: str, contrasena: str) -> Usuario | None:
    """El usuario si la contraseña coincide y está activo; None si no (sin decir cuál de las dos falló)."""
    return repositorio.autenticar(nombre_usuario, contrasena)


def usuario_activo(repositorio: RepositorioUsuarios, id_usuario: int) -> Usuario | None:
    """El usuario de una sesión, si existe y sigue activo (si lo desactivaron, su sesión deja de servir)."""
    usuario = repositorio.obtener(id_usuario)
    return usuario if usuario is not None and usuario.activo else None


def nombres_por_id(repositorio: RepositorioUsuarios) -> dict[int, str]:
    """El nombre completo de cada usuario, para mostrar quién hizo cada cosa en la trazabilidad (RF08)."""
    return {u.id: u.nombre_completo for u in repositorio.listar()}


def listar_usuarios(repositorio: RepositorioUsuarios) -> list[Usuario]:
    return repositorio.listar()


def obtener_usuario(repositorio: RepositorioUsuarios, id_usuario: int) -> Usuario | None:
    """El usuario, activo o no (para administrarlo)."""
    return repositorio.obtener(id_usuario)


def crear_usuario(
    repositorio: RepositorioUsuarios,
    nombre_usuario: str,
    nombre_completo: str,
    contrasena: str,
    rol: Rol,
    email: str | None = None,
) -> Usuario:
    """UsuarioDuplicadoError si el nombre ya existe; UsuarioInvalidoError si los datos no sirven."""
    return repositorio.crear(nombre_usuario, nombre_completo, contrasena, rol, email=email)


def actualizar_usuario(
    repositorio: RepositorioUsuarios,
    id_usuario: int,
    *,
    rol: Rol | None = None,
    activo: bool | None = None,
    nombre_completo: str | None = None,
    email: str | None = None,
) -> Usuario:
    """Solo cambia lo que se pasa ("" en email lo quita). Sin un ADMIN activo → UltimoAdministradorError."""
    return repositorio.actualizar(id_usuario, rol=rol, activo=activo, nombre_completo=nombre_completo, email=email)
