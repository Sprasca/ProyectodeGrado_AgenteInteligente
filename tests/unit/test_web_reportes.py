"""Interfaz web: reportes diarios (RF06, RF07): consultar, autorizar y exportar, anular y descargar el XML."""

import hashlib

from autenticacion_pruebas import USUARIOS
from fabricas import resultado_aprobado
from web_pruebas import htmx, sesion_web

from agente.domain.enums import EstadoReporte, Rol, TipoNotificacion

C, A, ADM = Rol.CONTADOR, Rol.AUXILIAR, Rol.ADMIN


def _consolidado(entorno_web, catalogo):
    for numero in ("FV-P1", "FV-P2"):
        entorno_web.transacciones.guardar(resultado_aprobado(catalogo, numero))
    cabeceras = sesion_web(entorno_web.cliente, A)
    r = entorno_web.cliente.post("/web/jornada/consolidar", data={"tipo": "PARCIAL"}, headers=htmx(cabeceras))
    assert r.status_code == 200, r.text
    (reporte,) = entorno_web.reportes.listar()
    return reporte


def test_listar_y_ver_los_totales_por_cuenta(entorno_web, catalogo):
    reporte = _consolidado(entorno_web, catalogo)
    sesion_web(entorno_web.cliente, A)
    lista = entorno_web.cliente.get("/web/reportes").text
    assert "Parcial n.º 1" in lista and "Consolidado" in lista and f"/web/reportes/{reporte.id}" in lista
    assert "No hay reportes con ese filtro" in entorno_web.cliente.get("/web/reportes?estado=EXPORTADO").text
    detalle = entorno_web.cliente.get(f"/web/reportes/{reporte.id}").text
    assert "Totales por cuenta" in detalle and "4135" in detalle and "$ 238.000" in detalle
    assert "Auxiliar de Prueba" in detalle  # quién consolidó
    assert "Autorizar y exportar" not in detalle  # el auxiliar no exporta


def test_el_contador_autoriza_y_exporta_y_el_auxiliar_descarga_el_xml(entorno_web, catalogo):
    reporte = _consolidado(entorno_web, catalogo)
    cabeceras = sesion_web(entorno_web.cliente, C)
    assert "Autorizar y exportar" in entorno_web.cliente.get(f"/web/reportes/{reporte.id}").text
    r = entorno_web.cliente.post(f"/web/reportes/{reporte.id}/exportar", headers=htmx(cabeceras))
    assert r.headers["HX-Redirect"] == f"/web/reportes/{reporte.id}"
    exportado = entorno_web.reportes.obtener(reporte.id)
    assert exportado.estado is EstadoReporte.EXPORTADO and exportado.exportado_por == USUARIOS[C].id
    detalle = entorno_web.cliente.get(f"/web/reportes/{reporte.id}").text
    assert "Se exportó el reporte parcial n.º 1" in detalle and "Contadora de Prueba" in detalle
    sesion_web(entorno_web.cliente, A)
    xml = entorno_web.cliente.get(f"/web/reportes/{reporte.id}/xml")
    assert xml.status_code == 200 and xml.headers["content-type"].startswith("application/xml")
    assert xml.headers["x-contenido-sha256"] == hashlib.sha256(xml.content).hexdigest()
    assert "attachment" in xml.headers["content-disposition"]


def test_no_se_exporta_dos_veces(entorno_web, catalogo):
    reporte = _consolidado(entorno_web, catalogo)
    cabeceras = sesion_web(entorno_web.cliente, C)
    entorno_web.cliente.post(f"/web/reportes/{reporte.id}/exportar", headers=htmx(cabeceras))
    r = entorno_web.cliente.post(f"/web/reportes/{reporte.id}/exportar", headers=htmx(cabeceras))
    assert r.status_code == 409 and r.headers["HX-Retarget"] == "#mensajes"


def test_sin_exportar_no_hay_xml(entorno_web, catalogo):
    reporte = _consolidado(entorno_web, catalogo)
    sesion_web(entorno_web.cliente, A)
    r = entorno_web.cliente.get(f"/web/reportes/{reporte.id}/xml")
    assert r.status_code == 404 and "todavía no tiene XML" in r.text


def test_anular_con_motivo(entorno_web, catalogo):
    reporte = _consolidado(entorno_web, catalogo)
    cabeceras = sesion_web(entorno_web.cliente, C)
    url = f"/web/reportes/{reporte.id}/anular"
    corto = entorno_web.cliente.post(url, data={"motivo": "no"}, headers=htmx(cabeceras))
    assert corto.status_code == 422 and "10 caracteres" in corto.text
    r = entorno_web.cliente.post(url, data={"motivo": "Se consolidó antes de tiempo"}, headers=htmx(cabeceras))
    assert r.status_code == 200
    assert entorno_web.reportes.obtener(reporte.id).estado is EstadoReporte.ANULADO
    assert "Se consolidó antes de tiempo" in entorno_web.cliente.get(f"/web/reportes/{reporte.id}").text


def test_el_auxiliar_no_exporta_ni_anula(entorno_web, catalogo):
    reporte = _consolidado(entorno_web, catalogo)
    cabeceras = sesion_web(entorno_web.cliente, A)
    for accion, datos in (("exportar", {}), ("anular", {"motivo": "Motivo suficientemente largo"})):
        r = entorno_web.cliente.post(f"/web/reportes/{reporte.id}/{accion}", data=datos, headers=htmx(cabeceras))
        assert r.status_code == 403
    assert entorno_web.reportes.obtener(reporte.id).estado is EstadoReporte.CONSOLIDADO


def test_la_notificacion_del_reporte_enlaza_al_reporte(entorno_web, catalogo):
    reporte = _consolidado(entorno_web, catalogo)
    sesion_web(entorno_web.cliente, C)
    bandeja = entorno_web.cliente.get("/web/bandeja").text
    vistas = entorno_web.notificaciones.listar(USUARIOS[C].id)
    assert any(n.tipo is TipoNotificacion.REPORTE_DISPONIBLE for n in vistas)
    assert f'href="/web/reportes/{reporte.id}"' in bandeja
