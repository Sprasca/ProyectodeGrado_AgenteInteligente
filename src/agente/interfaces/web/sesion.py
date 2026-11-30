"""La sesión de la interfaz web: el JWT de la API en una cookie, con renovación y cierre por inactividad.

- La cookie "sesion" guarda un JWT firmado con JWT_SECRETO (el de la API), con audiencia "web": un token de la API
  no sirve como sesión web ni el de la sesión web como token Bearer de la API. Es HttpOnly (JavaScript no la lee),
  SameSite=Lax, Secure (salvo SESION_WEB_COOKIE_SEGURA=false) y solo viaja a /web.
- Vence a los SESION_WEB_INACTIVIDAD_MIN minutos. Cada petición del usuario la renueva por otros tantos, si el
  usuario sigue activo en la base (se consulta en cada petición: desactivarlo corta su sesión). Las peticiones de
  la actualización automática (cabecera X-Sondeo) no la renuevan: una pantalla abierta sin uso se cierra igual.
  Mientras el usuario escribe en un formulario, estatico/app.js la renueva (POST /web/sesion/renovar), para que
  no pierda lo que está escribiendo.
- CSRF: el token de la sesión lleva un valor aleatorio ("csrf") que toda petición POST debe devolver en la cabecera
  X-CSRF-Token (htmx la envía siempre) o en el campo csrf del formulario. Antes de iniciar sesión, el formulario de
  entrada usa su propia cookie (doble envío).
"""

from __future__ import annotations

import hmac
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Annotated
from urllib.parse import quote, unquote

import jwt
from fastapi import Depends, Request
from starlette.responses import Response

from ...application.usuarios import usuario_activo
from ...config import Settings, get_settings
from ...domain.usuarios import Usuario
from ..api.autenticacion import ALGORITMO, RepoUsuarios

COOKIE_SESION = "sesion"
COOKIE_CSRF_ENTRADA = "csrf_entrada"
COOKIE_AVISO = "aviso"
AUDIENCIA = "web"
RUTA_COOKIES = "/web"
CABECERA_CSRF = "X-CSRF-Token"
CABECERA_SONDEO = "X-Sondeo"
METODOS_SEGUROS = frozenset({"GET", "HEAD", "OPTIONS"})


class SesionRequerida(Exception):  # noqa: N818  (no es un error del programa: se responde con el inicio de sesión)
    """No hay sesión válida: se redirige al inicio de sesión. motivo: 'inactividad', 'inactivo' o ''."""

    def __init__(self, motivo: str = "") -> None:
        super().__init__(motivo)
        self.motivo = motivo


class CSRFInvalido(Exception):  # noqa: N818
    """Una petición POST sin el token CSRF de la sesión (o con otro): 403."""


@dataclass(frozen=True)
class Sesion:
    usuario: Usuario
    csrf: str


def crear_token_sesion(
    usuario: Usuario, csrf: str | None = None, settings: Settings | None = None, ahora: datetime | None = None
) -> str:
    settings = settings or get_settings()
    emitido = ahora or datetime.now(UTC)
    datos = {
        "sub": str(usuario.id),
        "aud": AUDIENCIA,
        "csrf": csrf or secrets.token_urlsafe(32),
        "iat": emitido,
        "exp": emitido + timedelta(minutes=settings.sesion_web_inactividad_min),
    }
    return jwt.encode(datos, settings.jwt_secreto, algorithm=ALGORITMO)


def leer_token_sesion(token: str, settings: Settings | None = None) -> dict:
    """Los datos del token. SesionRequerida si venció ('inactividad') o no es válido."""
    settings = settings or get_settings()
    try:
        return jwt.decode(
            token,
            settings.jwt_secreto,
            algorithms=[ALGORITMO],
            audience=AUDIENCIA,
            options={"require": ["exp", "iat", "sub", "aud", "csrf"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise SesionRequerida("inactividad") from exc
    except jwt.InvalidTokenError as exc:
        raise SesionRequerida() from exc


def es_htmx(request: Request) -> bool:
    return request.headers.get("HX-Request") == "true"


def es_sondeo(request: Request) -> bool:
    """Una petición de la actualización automática: no cuenta como uso (no renueva la sesión)."""
    return request.headers.get(CABECERA_SONDEO) == "1"


def poner_cookie(response: Response, nombre: str, valor: str, *, max_age: int | None, samesite: str = "lax") -> None:
    response.set_cookie(
        nombre,
        valor,
        max_age=max_age,
        path=RUTA_COOKIES,
        httponly=True,
        secure=get_settings().sesion_web_cookie_segura,
        samesite=samesite,
    )


def iniciar_sesion(response: Response, usuario: Usuario) -> None:
    minutos = get_settings().sesion_web_inactividad_min
    poner_cookie(response, COOKIE_SESION, crear_token_sesion(usuario), max_age=minutos * 60)


def cerrar_sesion(response: Response) -> None:
    response.delete_cookie(COOKIE_SESION, path=RUTA_COOKIES)


def poner_aviso(response: Response, texto: str, clase: str = "exito") -> None:
    """Un mensaje para la siguiente pantalla (después de una redirección)."""
    poner_cookie(response, COOKIE_AVISO, quote(f"{clase}|{texto}"), max_age=60, samesite="strict")


def leer_aviso(request: Request) -> tuple[str, str] | None:
    """(clase, texto) del aviso pendiente, o None. Lo borra la respuesta (ver app.py)."""
    crudo = request.cookies.get(COOKIE_AVISO)
    if not crudo:
        return None
    clase, _, texto = unquote(crudo).partition("|")
    request.state.borrar_aviso = True
    return (clase if clase in ("exito", "error", "info") else "info", texto)


def _csrf_enviado(request: Request, formulario) -> str:
    return request.headers.get(CABECERA_CSRF) or (formulario.get("csrf") if formulario is not None else "") or ""


def iguales(a: str, b: str) -> bool:
    return bool(a) and bool(b) and hmac.compare_digest(a.encode(), b.encode())


async def sesion_actual(request: Request, usuarios: RepoUsuarios) -> Sesion:
    """
    La sesión del usuario: SesionRequerida si no hay o venció, o si el usuario no existe o está inactivo.
    En un POST exige el token CSRF (CSRFInvalido). Deja la sesión en request.state para renovarla en la respuesta.
    """
    token = request.cookies.get(COOKIE_SESION)
    if not token:
        raise SesionRequerida()
    datos = leer_token_sesion(token)
    try:
        id_usuario = int(datos["sub"])
    except ValueError as exc:
        raise SesionRequerida() from exc
    usuario = usuario_activo(usuarios, id_usuario)
    if usuario is None:
        raise SesionRequerida("inactivo")
    sesion = Sesion(usuario, datos["csrf"])
    if request.method not in METODOS_SEGUROS:
        tipo = request.headers.get("content-type", "")
        formulario = await request.form() if "form" in tipo else None
        if not iguales(_csrf_enviado(request, formulario), sesion.csrf):
            raise CSRFInvalido()
    request.state.sesion = sesion
    if not es_sondeo(request):
        request.state.renovar_sesion = sesion
    return sesion


SesionActual = Annotated[Sesion, Depends(sesion_actual)]


def renovar(request: Request, response: Response) -> None:
    """Lo llama el middleware de app.py: una petición del usuario extiende la sesión (mismo token CSRF)."""
    sesion: Sesion | None = getattr(request.state, "renovar_sesion", None)
    if sesion is None:
        return
    minutos = get_settings().sesion_web_inactividad_min
    token = crear_token_sesion(sesion.usuario, sesion.csrf)
    poner_cookie(response, COOKIE_SESION, token, max_age=minutos * 60)


def destino_seguro(siguiente: str | None, predeterminado: str = "/web/") -> str:
    """Solo rutas de la misma web (evita redirigir a otro sitio con ?siguiente=//otro.sitio)."""
    if siguiente and siguiente.startswith("/web/") and not siguiente.startswith("//") and "\\" not in siguiente:
        return siguiente
    return predeterminado
