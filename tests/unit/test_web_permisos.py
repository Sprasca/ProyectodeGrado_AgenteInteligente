"""Matriz de permisos de la interfaz web: rol × pantalla o acción (403 para el rol sin permiso).

ESPERADO se escribe a partir de la especificación (los mismos permisos de la API para cada rol), no se deriva de
agente.interfaces.web.permisos: si alguien cambia un permiso en el código sin cambiar esta tabla, la prueba falla.
Sin sesión, toda pantalla lleva al inicio de sesión (el equivalente del 401 de la API).
"""

import re

import pytest
from autenticacion_pruebas import ruta_concreta
from fastapi.routing import APIRoute
from web_pruebas import htmx, sesion_web

from agente.domain.enums import Rol
from agente.interfaces.web.app import web
from agente.interfaces.web.permisos import PERMISO_POR_PANTALLA, RUTAS_PUBLICAS

C, A, ADM = Rol.CONTADOR, Rol.AUXILIAR, Rol.ADMIN
TODOS = {C, A, ADM}

ESPERADO: dict[tuple[str, str], set[Rol]] = {
    # Sesión: cualquier usuario con sesión.
    ("GET", "/"): TODOS,
    ("POST", "/salir"): TODOS,
    ("POST", "/sesion/renovar"): TODOS,
    # Bandeja de notificaciones: los tres roles, cada uno con las suyas.
    ("GET", "/bandeja"): TODOS,
    ("GET", "/bandeja/no-leidas"): TODOS,
    ("POST", "/bandeja/leer-todas"): TODOS,
    ("POST", "/bandeja/{id_notificacion}/leer"): TODOS,
    ("POST", "/bandeja/{id_notificacion}/atender"): TODOS,
    # Jornada: la consultan y consolidan el contador y el auxiliar (el ADMIN no lee transacciones).
    ("GET", "/jornada"): {C, A},
    ("GET", "/jornada/estado"): {C, A},
    ("POST", "/jornada/consolidar"): {C, A},
    # Cargar facturas: solo el auxiliar.
    ("GET", "/cargar"): {A},
    ("POST", "/cargar"): {A},
    ("POST", "/cargar/carpeta"): {A},
    # Transacciones del día y su detalle: lectura del contador y del auxiliar.
    ("GET", "/transacciones"): {C, A},
    ("GET", "/transacciones/tabla"): {C, A},
    ("GET", "/transacciones/{id_transaccion}"): {C, A},
    ("GET", "/transacciones/{id_transaccion}/documento"): {C, A},
    # Revisión: solo el contador resuelve alertas (el auxiliar es de solo lectura, manual 2.3.1).
    ("GET", "/alertas"): {C},
    ("GET", "/alertas/tabla"): {C},
    ("GET", "/alertas/cantidad"): {C},
    ("POST", "/transacciones/{id_transaccion}/aprobar"): {C},
    ("POST", "/transacciones/{id_transaccion}/corregir"): {C},
    ("POST", "/transacciones/{id_transaccion}/rechazar"): {C},
    # Reportes: consulta y descarga del XML para los dos (el auxiliar lo carga en el ERP); solo el contador
    # exporta y anula.
    ("GET", "/reportes"): {C, A},
    ("GET", "/reportes/{id_reporte}"): {C, A},
    ("GET", "/reportes/{id_reporte}/xml"): {C, A},
    ("POST", "/reportes/{id_reporte}/exportar"): {C},
    ("POST", "/reportes/{id_reporte}/anular"): {C},
    # Auditoría (RF08): lectura del contador y del auxiliar.
    ("GET", "/auditoria"): {C, A},
    # Catálogo: lectura del contador y del auxiliar; solo el contador crea, edita, activa y desactiva.
    ("GET", "/reglas"): {C, A},
    ("GET", "/reglas/nueva"): {C},
    ("POST", "/reglas"): {C},
    ("GET", "/reglas/{codigo}"): {C, A},
    ("POST", "/reglas/{codigo}"): {C},
    ("POST", "/reglas/{codigo}/activar"): {C},
    ("POST", "/reglas/{codigo}/desactivar"): {C},
    ("GET", "/cuentas"): {C, A},
    ("POST", "/cuentas"): {C},
    # Horario: lo consultan el contador y el auxiliar; solo el contador lo cambia.
    ("GET", "/horario"): {C, A},
    ("POST", "/horario"): {C},
    # Usuarios: solo el ADMIN.
    ("GET", "/usuarios"): {ADM},
    ("POST", "/usuarios"): {ADM},
    ("GET", "/usuarios/{id_usuario}"): {ADM},
    ("POST", "/usuarios/{id_usuario}"): {ADM},
}

# Lo que ve cada rol en el menú, en orden (escrito a partir de la especificación, como ESPERADO).
MENU_ESPERADO: dict[Rol, list[str]] = {
    C: [
        "/alertas",
        "/jornada",
        "/transacciones",
        "/reportes",
        "/auditoria",
        "/reglas",
        "/horario",
        "/bandeja",
    ],
    A: ["/jornada", "/cargar", "/transacciones", "/reportes", "/auditoria", "/reglas", "/bandeja"],
    ADM: ["/usuarios", "/bandeja"],
}


def _peticion(cliente, metodo, ruta, rol=None):
    cabeceras = htmx(sesion_web(cliente, rol)) if rol else htmx()
    return cliente.request(metodo, "/web" + ruta_concreta(ruta), headers=cabeceras)


def test_la_matriz_cubre_exactamente_las_rutas_de_la_web():
    rutas = {(m, r.path) for r in web.routes if isinstance(r, APIRoute) for m in r.methods}
    assert rutas - RUTAS_PUBLICAS == set(ESPERADO)
    assert set(PERMISO_POR_PANTALLA) == set(ESPERADO)


@pytest.mark.parametrize("rol", list(Rol))
@pytest.mark.parametrize(("metodo", "ruta"), sorted(ESPERADO))
def test_matriz_de_permisos_web(entorno_web, rol, metodo, ruta):
    r = _peticion(entorno_web.cliente, metodo, ruta, rol)
    if rol in ESPERADO[(metodo, ruta)]:
        assert r.status_code not in (401, 403), f"{rol} debería poder {metodo} {ruta}: {r.status_code} {r.text}"
    else:
        assert r.status_code == 403, f"{rol} NO debería poder {metodo} {ruta}: {r.status_code}"
        assert "no tiene permiso" in r.text


@pytest.mark.parametrize("rol", list(Rol))
def test_el_menu_de_cada_rol(entorno_web, rol):
    sesion_web(entorno_web.cliente, rol)
    pagina = entorno_web.cliente.get("/web/").text
    menu = pagina[pagina.index('<nav aria-label="Menú principal">') : pagina.index("</nav>")]
    assert re.findall(r'href="/web(/[a-z]+)"', menu) == MENU_ESPERADO[rol]
    for ruta in MENU_ESPERADO[rol]:  # cada entrada del menú se puede abrir
        assert entorno_web.cliente.get(f"/web{ruta}").status_code == 200, ruta


@pytest.mark.parametrize(("metodo", "ruta"), sorted(ESPERADO))
def test_sin_sesion_toda_pantalla_lleva_al_inicio_de_sesion(entorno_web, metodo, ruta):
    r = _peticion(entorno_web.cliente, metodo, ruta)
    assert r.status_code == 401 and r.headers["HX-Redirect"].startswith("/web/entrar")
    if metodo == "GET":
        sin_htmx = entorno_web.cliente.get("/web" + ruta_concreta(ruta))
        assert sin_htmx.status_code == 303 and sin_htmx.headers["location"].startswith("/web/entrar")
