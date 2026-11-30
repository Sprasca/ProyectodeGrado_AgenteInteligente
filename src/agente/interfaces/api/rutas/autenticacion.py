"""Inicio de sesión (OAuth2 con contraseña): emite el token JWT."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm

from ....application import usuarios as usuarios_casos
from ....config import get_settings
from ..autenticacion import RepoUsuarios, crear_token

router = APIRouter()


@router.post("/auth/token")
def emitir_token(formulario: Annotated[OAuth2PasswordRequestForm, Depends()], usuarios: RepoUsuarios) -> dict:
    """OAuth2 con contraseña (campos username y password). 401 si no coinciden o el usuario está inactivo."""
    usuario = usuarios_casos.autenticar(usuarios, formulario.username, formulario.password)
    if usuario is None:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED, "Usuario o contraseña incorrectos.", headers={"WWW-Authenticate": "Bearer"}
        )
    minutos = get_settings().jwt_minutos
    return {"access_token": crear_token(usuario), "token_type": "bearer", "expires_in": minutos * 60}
