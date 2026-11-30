"""Iniciar y cerrar sesión, renovarla mientras el usuario escribe, y la pantalla de inicio de cada rol."""

from __future__ import annotations

import secrets
from typing import Annotated

from fastapi import APIRouter, Form, Request
from fastapi.responses import Response

from ....application import usuarios as usuarios_casos
from ....application.usuarios import usuario_activo
from ...api.autenticacion import RepoUsuarios
from ..permisos import SesionAutorizada
from ..plantillas import pagina, redirigir
from ..sesion import (
    COOKIE_CSRF_ENTRADA,
    COOKIE_SESION,
    SesionRequerida,
    cerrar_sesion,
    destino_seguro,
    iguales,
    iniciar_sesion,
    leer_token_sesion,
    poner_cookie,
)

router = APIRouter()

MOTIVOS = {
    "inactividad": "Su sesión se cerró por inactividad. Inicie sesión de nuevo: lo que estaba escribiendo se recupera "
    "al volver a la pantalla.",
    "inactivo": "Su usuario está inactivo o ya no existe. Consulte con el administrador.",
}


def _con_sesion_valida(request: Request, usuarios) -> bool:
    token = request.cookies.get(COOKIE_SESION)
    if not token:
        return False
    try:
        return usuario_activo(usuarios, int(leer_token_sesion(token)["sub"])) is not None
    except (SesionRequerida, ValueError):
        return False


def _formulario_entrada(
    request: Request, siguiente: str, error: str | None = None, motivo: str | None = None, status_code: int = 200
) -> Response:
    csrf = secrets.token_urlsafe(32)
    contexto = {"csrf_entrada": csrf, "siguiente": siguiente, "error": error, "motivo": MOTIVOS.get(motivo or "")}
    respuesta = pagina(request, "entrar.html", contexto, status_code=status_code)
    poner_cookie(respuesta, COOKIE_CSRF_ENTRADA, csrf, max_age=3600, samesite="strict")
    return respuesta


@router.get("/entrar")
def formulario_entrar(request: Request, usuarios: RepoUsuarios, siguiente: str = "", motivo: str = "") -> Response:
    if _con_sesion_valida(request, usuarios):
        return redirigir(request, destino_seguro(siguiente))
    return _formulario_entrada(request, destino_seguro(siguiente), motivo=motivo)


@router.post("/entrar")
def entrar(
    request: Request,
    usuarios: RepoUsuarios,
    usuario: Annotated[str, Form()] = "",
    contrasena: Annotated[str, Form()] = "",
    csrf: Annotated[str, Form()] = "",
    siguiente: Annotated[str, Form()] = "",
) -> Response:
    """Usuario y contraseña (los mismos de la API). Si no coinciden, el mismo mensaje sin decir cuál falló."""
    destino = destino_seguro(siguiente)
    if not iguales(csrf, request.cookies.get(COOKIE_CSRF_ENTRADA, "")):
        return _formulario_entrada(
            request, destino, "El formulario venció. Escriba de nuevo su usuario y contraseña.", status_code=403
        )
    autenticado = usuarios_casos.autenticar(usuarios, usuario.strip(), contrasena) if usuario and contrasena else None
    if autenticado is None:
        return _formulario_entrada(request, destino, "Usuario o contraseña incorrectos.", status_code=401)
    respuesta = redirigir(request, destino)
    iniciar_sesion(respuesta, autenticado)
    respuesta.delete_cookie(COOKIE_CSRF_ENTRADA, path="/web")
    return respuesta


@router.post("/salir")
def salir(request: Request, sesion: SesionAutorizada) -> Response:
    respuesta = redirigir(request, "/web/entrar", "Cerró su sesión.", "info")
    cerrar_sesion(respuesta)
    return respuesta


@router.post("/sesion/renovar", status_code=204)
def renovar_sesion(sesion: SesionAutorizada) -> Response:
    """Lo llama app.js mientras el usuario escribe: la respuesta trae la cookie renovada."""
    return Response(status_code=204)


@router.get("/")
def inicio(request: Request, sesion: SesionAutorizada) -> Response:
    return pagina(request, "inicio.html")
