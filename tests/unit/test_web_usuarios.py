"""Interfaz web: usuarios (solo el ADMIN) y sus notificaciones técnicas."""

from autenticacion_pruebas import USUARIOS
from web_pruebas import htmx, sesion_web

from agente.domain.enums import Rol, TipoNotificacion
from agente.domain.notificaciones import Causa

C, A, ADM = Rol.CONTADOR, Rol.AUXILIAR, Rol.ADMIN


def test_el_menu_del_admin(entorno_web):
    sesion_web(entorno_web.cliente, ADM)
    inicio = entorno_web.cliente.get("/web/").text
    assert 'href="/web/usuarios"' in inicio and 'href="/web/bandeja"' in inicio
    assert 'href="/web/transacciones"' not in inicio and 'href="/web/alertas"' not in inicio


def test_listar_y_crear_un_usuario(entorno_web):
    cabeceras = sesion_web(entorno_web.cliente, ADM)
    lista = entorno_web.cliente.get("/web/usuarios").text
    assert "contadora" in lista and "Auxiliar contable" in lista
    datos = {
        "nombre_usuario": "revisora",
        "nombre_completo": "Revisora Nueva",
        "contrasena": "clave-segura-1",
        "rol": "CONTADOR",
        "email": "revisora@ejemplo.test",
    }
    r = entorno_web.cliente.post("/web/usuarios", data=datos, headers=htmx(cabeceras))
    assert r.headers["HX-Redirect"] == "/web/usuarios"
    creado = next(u for u in entorno_web.usuarios.listar() if u.nombre_usuario == "revisora")
    assert creado.rol is Rol.CONTADOR and creado.email == "revisora@ejemplo.test"
    assert entorno_web.usuarios.autenticar("revisora", "clave-segura-1") is not None
    assert "Se creó el usuario revisora." in entorno_web.cliente.get("/web/usuarios").text


def test_datos_invalidos_o_repetidos(entorno_web):
    cabeceras = sesion_web(entorno_web.cliente, ADM)
    base = {"nombre_usuario": "nuevo", "nombre_completo": "Nuevo", "contrasena": "corta", "rol": "AUXILIAR"}
    r = entorno_web.cliente.post("/web/usuarios", data=base, headers=htmx(cabeceras))
    assert r.status_code == 422 and "8 caracteres" in r.text
    repetido = {**base, "nombre_usuario": "contadora", "contrasena": "clave-segura-1"}
    r = entorno_web.cliente.post("/web/usuarios", data=repetido, headers=htmx(cabeceras))
    assert r.status_code == 409 and "contadora" in r.text
    sin_rol = {**base, "contrasena": "clave-segura-1", "rol": ""}
    r = entorno_web.cliente.post("/web/usuarios", data=sin_rol, headers=htmx(cabeceras))
    assert r.status_code == 422 and "Elija el rol" in r.text


def test_desactivar_corta_la_sesion_del_usuario(entorno_web):
    id_auxiliar = USUARIOS[A].id
    cabeceras = sesion_web(entorno_web.cliente, ADM)
    datos = {"rol": "AUXILIAR", "activo": "false", "nombre_completo": "Auxiliar de Prueba", "email": ""}
    r = entorno_web.cliente.post(f"/web/usuarios/{id_auxiliar}", data=datos, headers=htmx(cabeceras))
    assert r.headers["HX-Redirect"] == f"/web/usuarios/{id_auxiliar}"
    assert entorno_web.usuarios.obtener(id_auxiliar).activo is False
    sesion_web(entorno_web.cliente, A)
    assert entorno_web.cliente.get("/web/jornada").status_code == 303  # al inicio de sesión


def test_no_deja_el_sistema_sin_admin(entorno_web):
    id_admin = USUARIOS[ADM].id
    cabeceras = sesion_web(entorno_web.cliente, ADM)
    datos = {"rol": "CONTADOR", "activo": "true", "nombre_completo": "Administrador de Prueba", "email": ""}
    r = entorno_web.cliente.post(f"/web/usuarios/{id_admin}", data=datos, headers=htmx(cabeceras))
    assert r.status_code == 409 and r.headers["HX-Retarget"] == "#mensajes"
    assert entorno_web.usuarios.obtener(id_admin).rol is Rol.ADMIN


def test_usuario_inexistente(entorno_web):
    sesion_web(entorno_web.cliente, ADM)
    assert entorno_web.cliente.get("/web/usuarios/999").status_code == 404


def test_el_contador_no_administra_usuarios(entorno_web):
    cabeceras = sesion_web(entorno_web.cliente, C)
    datos = {"nombre_usuario": "x-nuevo", "nombre_completo": "X", "contrasena": "clave-segura-1", "rol": "ADMIN"}
    r = entorno_web.cliente.post("/web/usuarios", data=datos, headers=htmx(cabeceras))
    assert r.status_code == 403
    assert all(u.nombre_usuario != "x-nuevo" for u in entorno_web.usuarios.listar())


def test_las_notificaciones_tecnicas_del_admin(entorno_web):
    entorno_web.notificaciones.registrar(
        Causa(TipoNotificacion.LLM_NO_DISPONIBLE, "llm:clave", "La clave del LLM no es válida.", {})
    )
    sesion_web(entorno_web.cliente, ADM)
    pagina = entorno_web.cliente.get("/web/bandeja").text
    assert "Notificaciones técnicas" in pagina and "La clave del LLM no es válida." in pagina
    assert "Técnica" in pagina
