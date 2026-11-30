"""Usuarios (solo el ADMIN): crearlos, cambiar su rol, su nombre o su correo, y activarlos o desactivarlos.

Las reglas son las del dominio, como en la API: nombre de usuario único, contraseña de al menos 8 caracteres y
siempre al menos un ADMIN activo. Desactivar a alguien corta su sesión en la web y su token en la API.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import Response

from ....application import usuarios as usuarios_casos
from ....domain.enums import Rol
from ...api.autenticacion import RepoUsuarios
from ..errores import responder_error
from ..permisos import SesionAutorizada
from ..plantillas import pagina, redirigir

router = APIRouter()


def _rol(texto: str) -> Rol | None:
    return Rol(texto) if texto in Rol.__members__ else None


@router.get("/usuarios")
def listar(request: Request, sesion: SesionAutorizada, usuarios: RepoUsuarios) -> Response:
    contexto = {"usuarios": usuarios_casos.listar_usuarios(usuarios), "roles": list(Rol)}
    return pagina(request, "usuarios.html", contexto)


@router.post("/usuarios")
def crear(
    request: Request,
    sesion: SesionAutorizada,
    usuarios: RepoUsuarios,
    nombre_usuario: Annotated[str, Form()] = "",
    nombre_completo: Annotated[str, Form()] = "",
    contrasena: Annotated[str, Form()] = "",
    rol: Annotated[str, Form()] = "",
    email: Annotated[str, Form()] = "",
) -> Response:
    """Nombre repetido → 409; datos inválidos (p. ej. contraseña de menos de 8 caracteres) → 422."""
    rol_elegido = _rol(rol)
    if rol_elegido is None:
        return responder_error(request, 422, "Elija el rol del usuario.")
    creado = usuarios_casos.crear_usuario(
        usuarios, nombre_usuario.strip(), nombre_completo.strip(), contrasena, rol_elegido, email.strip() or None
    )
    return redirigir(request, "/web/usuarios", f"Se creó el usuario {creado.nombre_usuario}.")


@router.get("/usuarios/{id_usuario}")
def ver(request: Request, id_usuario: int, sesion: SesionAutorizada, usuarios: RepoUsuarios) -> Response:
    usuario = usuarios_casos.obtener_usuario(usuarios, id_usuario)
    if usuario is None:
        raise HTTPException(404, "El usuario que busca no existe.")
    return pagina(request, "usuario.html", {"u": usuario, "roles": list(Rol)})


@router.post("/usuarios/{id_usuario}")
def actualizar(
    request: Request,
    id_usuario: int,
    sesion: SesionAutorizada,
    usuarios: RepoUsuarios,
    rol: Annotated[str, Form()] = "",
    activo: Annotated[str, Form()] = "",
    nombre_completo: Annotated[str, Form()] = "",
    email: Annotated[str, Form()] = "",
) -> Response:
    """Dejar el sistema sin un ADMIN activo → 409. Un correo vacío lo quita."""
    rol_elegido = _rol(rol)
    if rol_elegido is None or activo not in ("true", "false"):
        return responder_error(request, 422, "Elija el rol y el estado del usuario.")
    actualizado = usuarios_casos.actualizar_usuario(
        usuarios,
        id_usuario,
        rol=rol_elegido,
        activo=activo == "true",
        nombre_completo=nombre_completo.strip() or None,
        email=email.strip(),
    )
    aviso = f"Se guardaron los cambios de {actualizado.nombre_usuario}."
    return redirigir(request, f"/web/usuarios/{id_usuario}", aviso)
