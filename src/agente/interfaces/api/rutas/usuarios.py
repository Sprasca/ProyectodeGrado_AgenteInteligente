"""Usuarios (solo el ADMIN)."""

from fastapi import APIRouter, HTTPException, status
from fastapi.encoders import jsonable_encoder

from ....application import usuarios as usuarios_casos
from ..autenticacion import RepoUsuarios
from ..dependencias import (
    Autorizado,
)
from ..esquemas import (
    UsuarioEdicion,
    UsuarioEntrada,
)

router = APIRouter()


@router.get("/usuarios", dependencies=[Autorizado])
def listar_usuarios(usuarios: RepoUsuarios):
    return jsonable_encoder(usuarios_casos.listar_usuarios(usuarios))


@router.post("/usuarios", status_code=status.HTTP_201_CREATED, dependencies=[Autorizado])
def crear_usuario(usuario: UsuarioEntrada, usuarios: RepoUsuarios):
    """Nombre repetido → 409. Datos inválidos (p. ej. contraseña de menos de 8 caracteres) → 422."""
    creado = usuarios_casos.crear_usuario(
        usuarios, usuario.nombre_usuario, usuario.nombre_completo, usuario.contrasena, usuario.rol, usuario.email
    )
    return jsonable_encoder(creado)


@router.put("/usuarios/{id_usuario}", dependencies=[Autorizado])
def actualizar_usuario(id_usuario: int, cambios: UsuarioEdicion, usuarios: RepoUsuarios):
    """
    Cambia rol, estado (activo), nombre completo o correo ("email": "" lo quita). Dejar el sistema sin ADMIN
    activo → 409.
    """
    if cambios.rol is None and cambios.activo is None and cambios.nombre_completo is None and cambios.email is None:
        raise HTTPException(422, "Envíe al menos uno de: rol, activo, nombre_completo, email.")
    actualizado = usuarios_casos.actualizar_usuario(
        usuarios,
        id_usuario,
        rol=cambios.rol,
        activo=cambios.activo,
        nombre_completo=cambios.nombre_completo,
        email=cambios.email,
    )
    return jsonable_encoder(actualizado)
