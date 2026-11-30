"""Puerto de los usuarios y sus roles."""

from __future__ import annotations

from typing import Protocol

from ...domain.enums import Rol
from ...domain.usuarios import (
    Usuario,
)


class RepositorioUsuarios(Protocol):
    def crear(
        self, nombre_usuario: str, nombre_completo: str, contrasena: str, rol: Rol, email: str | None = None
    ) -> Usuario:
        """UsuarioInvalidoError con datos inválidos; UsuarioDuplicadoError si el nombre ya existe."""
        ...

    def obtener(self, id_usuario: int) -> Usuario | None: ...

    def listar(self) -> list[Usuario]: ...

    def actualizar(
        self,
        id_usuario: int,
        *,
        rol: Rol | None = None,
        activo: bool | None = None,
        nombre_completo: str | None = None,
        email: str | None = None,
    ) -> Usuario:
        """
        Cambia rol, estado, nombre o correo (email "" lo quita). UltimoAdministradorError si dejaría el sistema
        sin ADMIN activo.
        """
        ...

    def autenticar(self, nombre_usuario: str, contrasena: str) -> Usuario | None:
        """El usuario si existe, está activo y la contraseña coincide; si no, None."""
        ...
