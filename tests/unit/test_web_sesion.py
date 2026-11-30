"""Interfaz web: inicio y cierre de sesión, renovación, cierre por inactividad, CSRF y cabeceras de seguridad."""

from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import jwt
import pytest
from autenticacion_pruebas import CONTRASENA, USUARIOS, encabezados
from fastapi.testclient import TestClient
from web_pruebas import campo_csrf, csrf_de, htmx, sesion_web

from agente.api.main import app
from agente.config import get_settings
from agente.domain.enums import Rol
from agente.interfaces.api.autenticacion import crear_token
from agente.interfaces.web.sesion import COOKIE_SESION, crear_token_sesion, destino_seguro, leer_token_sesion

C, A, ADM = Rol.CONTADOR, Rol.AUXILIAR, Rol.ADMIN


def _cookie(respuesta, nombre: str) -> str:
    """El encabezado Set-Cookie de esa cookie ('' si no viene)."""
    return next((c for c in respuesta.headers.get_list("set-cookie") if c.startswith(f"{nombre}=")), "")


def _valor_cookie(respuesta, nombre: str) -> str:
    return _cookie(respuesta, nombre).split(";", 1)[0].split("=", 1)[1]


def _entrar(cliente, usuario="contadora", contrasena=CONTRASENA, siguiente=""):
    formulario = cliente.get("/web/entrar")
    assert formulario.status_code == 200
    datos = {"usuario": usuario, "contrasena": contrasena, "csrf": campo_csrf(formulario.text), "siguiente": siguiente}
    return cliente.post("/web/entrar", data=datos)


# --- inicio de sesión ---------------------------------------------------------------------------------------


def test_sin_sesion_lleva_al_inicio_de_sesion_y_vuelve_a_la_pantalla_pedida(entorno_web):
    r = entorno_web.cliente.get("/web/?pagina=2")
    assert r.status_code == 303
    destino = urlsplit(r.headers["location"])
    assert destino.path == "/web/entrar"
    assert parse_qs(destino.query)["siguiente"] == ["/web/?pagina=2"]


def test_entrar_con_usuario_y_contrasena_de_la_api(entorno_web):
    r = _entrar(entorno_web.cliente, siguiente="/web/?desde=entrar")
    assert r.status_code == 303 and r.headers["location"] == "/web/?desde=entrar"
    cookie = _cookie(r, COOKIE_SESION).lower()
    assert "httponly" in cookie and "samesite=lax" in cookie and "path=/web" in cookie
    assert f"max-age={get_settings().sesion_web_inactividad_min * 60}" in cookie
    pagina = entorno_web.cliente.get("/web/")
    assert pagina.status_code == 200 and "Contadora de Prueba" in pagina.text and "Contador" in pagina.text


def test_la_cookie_es_secure_por_defecto(entorno_web, monkeypatch):
    monkeypatch.setenv("SESION_WEB_COOKIE_SEGURA", "true")
    get_settings.cache_clear()
    try:
        # Una cookie Secure solo viaja por https.
        cliente = TestClient(app, base_url="https://testserver", follow_redirects=False)
        r = _entrar(cliente)
        assert r.status_code == 303
        assert "secure" in _cookie(r, COOKIE_SESION).lower()
        assert cliente.get("/web/").status_code == 200
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()


@pytest.mark.parametrize(("usuario", "contrasena"), [("contadora", "otra-clave-123"), ("nadie", CONTRASENA)])
def test_credenciales_incorrectas_no_dicen_cual_fallo(entorno_web, usuario, contrasena):
    r = _entrar(entorno_web.cliente, usuario, contrasena)
    assert r.status_code == 401 and "Usuario o contraseña incorrectos." in r.text
    assert _cookie(r, COOKIE_SESION) == ""


def test_usuario_inactivo_no_entra(entorno_web):
    entorno_web.usuarios.actualizar(USUARIOS[A].id, activo=False)
    r = _entrar(entorno_web.cliente, "auxiliar")
    assert r.status_code == 401 and _cookie(r, COOKIE_SESION) == ""


def test_entrar_sin_el_token_del_formulario_es_403(entorno_web):
    r = entorno_web.cliente.post("/web/entrar", data={"usuario": "contadora", "contrasena": CONTRASENA})
    assert r.status_code == 403 and _cookie(r, COOKIE_SESION) == ""


@pytest.mark.parametrize("siguiente", ["//otro.sitio/robar", "https://otro.sitio/", "/docs", "/web\\..\\x"])
def test_despues_de_entrar_nunca_redirige_fuera_de_la_web(entorno_web, siguiente):
    r = _entrar(entorno_web.cliente, siguiente=siguiente)
    assert r.headers["location"] == "/web/"
    assert destino_seguro(siguiente) == "/web/"


def test_con_sesion_el_formulario_de_entrada_lleva_al_inicio(entorno_web):
    sesion_web(entorno_web.cliente, C)
    r = entorno_web.cliente.get("/web/entrar")
    assert r.status_code == 303 and r.headers["location"] == "/web/"


# --- salir --------------------------------------------------------------------------------------------------


def test_salir_borra_la_cookie(entorno_web):
    encabezados_csrf = sesion_web(entorno_web.cliente, C)
    r = entorno_web.cliente.post("/web/salir", headers=encabezados_csrf)
    assert r.status_code == 303 and r.headers["location"] == "/web/entrar"
    assert "max-age=0" in _cookie(r, COOKIE_SESION).lower()
    assert "Cerró su sesión" in entorno_web.cliente.get("/web/entrar").text


def test_salir_con_el_campo_csrf_del_formulario(entorno_web):
    sesion_web(entorno_web.cliente, A)
    r = entorno_web.cliente.post("/web/salir", data={"csrf": csrf_de(A)})
    assert r.status_code == 303


# --- CSRF ---------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("enviado", [None, "otro-token-cualquiera-0123456789"])
def test_post_sin_el_token_csrf_de_la_sesion_es_403_y_no_hace_nada(entorno_web, enviado):
    sesion_web(entorno_web.cliente, C)
    cabeceras = {"X-CSRF-Token": enviado} if enviado else {}
    r = entorno_web.cliente.post("/web/salir", headers=cabeceras)
    assert r.status_code == 403 and "no se pudo verificar" in r.text
    assert _cookie(r, COOKIE_SESION) == ""  # ni cerró la sesión ni la renovó


def test_el_token_csrf_de_otro_usuario_no_sirve(entorno_web):
    sesion_web(entorno_web.cliente, C)
    r = entorno_web.cliente.post("/web/salir", headers={"X-CSRF-Token": csrf_de(A)})
    assert r.status_code == 403


# --- renovación e inactividad -------------------------------------------------------------------------------


def test_cada_peticion_del_usuario_renueva_la_sesion_con_el_mismo_csrf(entorno_web):
    hace_rato = datetime.now(UTC) - timedelta(minutes=20)
    sesion_web(entorno_web.cliente, C, ahora=hace_rato)
    r = entorno_web.cliente.get("/web/")
    assert r.status_code == 200
    datos = leer_token_sesion(_valor_cookie(r, COOKIE_SESION))
    assert datos["iat"] > hace_rato.timestamp() + 60
    assert datos["csrf"] == csrf_de(C)


def test_la_actualizacion_automatica_no_renueva_la_sesion(entorno_web):
    sesion_web(entorno_web.cliente, C)
    r = entorno_web.cliente.get("/web/", headers=htmx(**{"X-Sondeo": "1"}))
    assert r.status_code == 200 and _cookie(r, COOKIE_SESION) == ""


def test_renovar_mientras_se_escribe(entorno_web):
    cabeceras = sesion_web(entorno_web.cliente, C)
    r = entorno_web.cliente.post("/web/sesion/renovar", headers=htmx(cabeceras))
    assert r.status_code == 204 and _cookie(r, COOKIE_SESION)


def test_sesion_vencida_por_inactividad(entorno_web):
    minutos = get_settings().sesion_web_inactividad_min
    sesion_web(entorno_web.cliente, C, ahora=datetime.now(UTC) - timedelta(minutes=minutos + 1))
    r = entorno_web.cliente.get("/web/")
    assert r.status_code == 303
    assert parse_qs(urlsplit(r.headers["location"]).query)["motivo"] == ["inactividad"]
    pagina = entorno_web.cliente.get(r.headers["location"])
    assert "Su sesión se cerró por inactividad" in pagina.text and "se recupera" in pagina.text


def test_en_htmx_la_sesion_vencida_responde_401_y_redirige_a_la_pantalla_actual(entorno_web):
    minutos = get_settings().sesion_web_inactividad_min
    cabeceras = sesion_web(entorno_web.cliente, C, ahora=datetime.now(UTC) - timedelta(minutes=minutos + 1))
    r = entorno_web.cliente.post(
        "/web/sesion/renovar", headers=htmx(cabeceras, **{"HX-Current-URL": "http://testserver/web/?filtro=1"})
    )
    assert r.status_code == 401
    destino = urlsplit(r.headers["HX-Redirect"])
    assert destino.path == "/web/entrar"
    assert parse_qs(destino.query) == {"siguiente": ["/web/?filtro=1"], "motivo": ["inactividad"]}


def test_desactivar_al_usuario_corta_su_sesion(entorno_web):
    sesion_web(entorno_web.cliente, A)
    entorno_web.usuarios.actualizar(USUARIOS[A].id, activo=False)
    r = entorno_web.cliente.get("/web/")
    assert r.status_code == 303 and "motivo=inactivo" in r.headers["location"]


# --- la sesión web y el token de la API no se mezclan ----------------------------------------------------------


def test_un_token_de_la_api_no_sirve_como_sesion_web(entorno_web):
    entorno_web.cliente.cookies.set(COOKIE_SESION, crear_token(USUARIOS[C]), domain="testserver.local", path="/web")
    assert entorno_web.cliente.get("/web/").status_code == 303


def test_la_sesion_web_no_sirve_como_token_de_la_api(entorno_web):
    token = crear_token_sesion(USUARIOS[C])
    r = entorno_web.cliente.get("/transacciones", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 401
    assert entorno_web.cliente.get("/transacciones", headers=encabezados(C)).status_code == 200


def test_un_token_firmado_con_otra_clave_no_sirve(entorno_web):
    ahora = datetime.now(UTC)
    falso = jwt.encode(
        {"sub": "1", "aud": "web", "csrf": "x", "iat": ahora, "exp": ahora + timedelta(hours=1)},
        "otra-clave-cualquiera-0123456789-abcdefghijklmnop",
        algorithm="HS256",
    )
    entorno_web.cliente.cookies.set(COOKIE_SESION, falso, domain="testserver.local", path="/web")
    assert entorno_web.cliente.get("/web/").status_code == 303


# --- páginas y cabeceras ------------------------------------------------------------------------------------


def test_cabeceras_de_seguridad_y_sin_cache(entorno_web):
    sesion_web(entorno_web.cliente, C)
    r = entorno_web.cliente.get("/web/")
    politica = r.headers["content-security-policy"]
    assert "script-src 'self'" in politica and "frame-ancestors 'none'" in politica and "unsafe" not in politica
    assert r.headers["x-frame-options"] == "DENY" and r.headers["cache-control"] == "no-store"


def test_htmx_y_los_recursos_se_sirven_desde_la_aplicacion(entorno_web):
    sesion_web(entorno_web.cliente, C)
    pagina = entorno_web.cliente.get("/web/").text
    assert "/web/estatico/htmx-2.0.4.min.js" in pagina and "https://" not in pagina
    htmx_js = entorno_web.cliente.get("/web/estatico/htmx-2.0.4.min.js")
    assert htmx_js.status_code == 200 and 'version:"2.0.4"' in htmx_js.text


def test_la_raiz_lleva_a_la_web(entorno_web):
    r = entorno_web.cliente.get("/")
    assert r.status_code == 307 and r.headers["location"] == "/web/"


def test_pagina_inexistente_en_espanol(entorno_web):
    sesion_web(entorno_web.cliente, C)
    r = entorno_web.cliente.get("/web/no-existe")
    assert r.status_code == 404 and "no existe" in r.text and 'lang="es"' in r.text


def test_la_web_no_aparece_en_la_documentacion_de_la_api(entorno_web):
    rutas = entorno_web.cliente.get("/openapi.json").json()["paths"]
    assert not any(ruta.startswith("/web") for ruta in rutas)
