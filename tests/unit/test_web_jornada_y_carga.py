"""Interfaz web: la jornada con la consolidación (RF06) y la carga manual de facturas (RF01)."""

from autenticacion_pruebas import USUARIOS
from fabricas import resultado_alerta_con_asiento, resultado_aprobado, xml_factura
from web_pruebas import htmx, sesion_web

from agente.domain.enums import CanalRecepcion, EstadoReporte, EstadoTransaccion, Rol, TipoEvento

C, A, ADM = Rol.CONTADOR, Rol.AUXILIAR, Rol.ADMIN


def _api(entorno_web, catalogo):
    entorno_web.catalogo = catalogo
    return entorno_web


# --- jornada -----------------------------------------------------------------------------------------------


def test_la_jornada_muestra_lo_que_lleva_y_se_actualiza_sola(entorno_web, catalogo):
    entorno_web.transacciones.guardar(resultado_aprobado(catalogo, "FV-1"))
    entorno_web.transacciones.guardar(resultado_alerta_con_asiento(catalogo, "FV-2"))
    sesion_web(entorno_web.cliente, A)
    pagina = entorno_web.cliente.get("/web/jornada").text
    assert "Jornada en curso" in pagina and "Última jornada terminada" in pagina
    assert 'hx-get="/web/jornada/estado"' in pagina and "every 15s" in pagina
    assert "transacción(es) en alerta" in pagina  # por qué no se puede consolidar
    estado = entorno_web.cliente.get("/web/jornada/estado", headers=htmx(**{"X-Sondeo": "1"}))
    assert estado.status_code == 200 and "Aprobadas sin reporte" in estado.text and "set-cookie" not in estado.headers


def test_el_auxiliar_consolida_un_parcial(entorno_web, catalogo):
    entorno_web.transacciones.guardar(resultado_aprobado(catalogo, "FV-1"))
    entorno_web.transacciones.guardar(resultado_aprobado(catalogo, "FV-2"))
    cabeceras = sesion_web(entorno_web.cliente, A)
    r = entorno_web.cliente.post("/web/jornada/consolidar", data={"tipo": "PARCIAL"}, headers=htmx(cabeceras))
    assert r.status_code == 200 and r.headers["HX-Redirect"] == "/web/jornada"
    (reporte,) = entorno_web.reportes.listar()
    assert (reporte.estado, reporte.numero_transacciones) == (EstadoReporte.CONSOLIDADO, 2)
    (evento,) = entorno_web.reportes.eventos(reporte.id)
    assert evento.usuario_id == USUARIOS[A].id
    pagina = entorno_web.cliente.get("/web/jornada").text
    assert "Se consolidó el reporte parcial n.º 1" in pagina and "2 transacciones por $ " in pagina


def test_con_alertas_no_consolida_y_lo_dice_en_espanol(entorno_web, catalogo):
    entorno_web.transacciones.guardar(resultado_aprobado(catalogo, "FV-1"))
    entorno_web.transacciones.guardar(resultado_alerta_con_asiento(catalogo, "FV-2"))
    cabeceras = sesion_web(entorno_web.cliente, A)
    r = entorno_web.cliente.post("/web/jornada/consolidar", data={"tipo": "PARCIAL"}, headers=htmx(cabeceras))
    assert r.status_code == 409 and r.headers["HX-Retarget"] == "#mensajes"
    assert "«En alerta»" in r.text and "EN_ALERTA" not in r.text
    assert entorno_web.reportes.listar() == []


def test_el_admin_no_ve_el_boton_ni_la_jornada(entorno_web):
    sesion_web(entorno_web.cliente, ADM)
    assert entorno_web.cliente.get("/web/jornada").status_code == 403
    assert 'href="/web/jornada"' not in entorno_web.cliente.get("/web/").text


# --- carga de facturas -------------------------------------------------------------------------------------


def _subir(cliente, cabeceras, *archivos):
    return cliente.post(
        "/web/cargar",
        files=[("archivos", (nombre, contenido, "application/octet-stream")) for nombre, contenido in archivos],
        headers=htmx(cabeceras),
    )


def test_el_auxiliar_carga_varias_facturas_y_cada_una_se_registra(entorno_web):
    cabeceras = sesion_web(entorno_web.cliente, A)
    r = _subir(entorno_web.cliente, cabeceras, ("a.xml", xml_factura("FV-W1")), ("b.xml", xml_factura("FV-W2")))
    assert r.status_code == 200 and "FV-W1" in r.text and "FV-W2" in r.text
    registradas = {t.numero_factura: t for t in entorno_web.transacciones.listar()}
    assert set(registradas) == {"FV-W1", "FV-W2"}
    (recibida, *_) = entorno_web.transacciones.eventos(registradas["FV-W1"].id)
    assert recibida.tipo is TipoEvento.RECIBIDA and recibida.usuario_id == USUARIOS[A].id
    assert recibida.despues["canal"] == CanalRecepcion.API.value
    assert entorno_web.transacciones.documento(registradas["FV-W1"].id).nombre_archivo == "a.xml"
    assert "Aprobada automáticamente" in r.text or "En " in r.text


def test_un_archivo_que_falla_no_detiene_a_los_demas(entorno_web):
    cabeceras = sesion_web(entorno_web.cliente, A)
    r = _subir(
        entorno_web.cliente,
        cabeceras,
        ("notas.txt", b"hola"),
        ("roto.xml", b"<no-es-una-factura/>"),
        ("buena.xml", xml_factura("FV-W3")),
        ("repetida.xml", xml_factura("FV-W3")),
    )
    assert r.status_code == 200
    assert "Solo se aceptan archivos .xml o .pdf." in r.text
    assert "No se pudo leer la factura" in r.text
    assert r.text.count("No se registró") == 3
    assert [t.numero_factura for t in entorno_web.transacciones.listar()] == ["FV-W3"]


def test_el_contador_no_carga_facturas(entorno_web):
    cabeceras = sesion_web(entorno_web.cliente, C)
    r = _subir(entorno_web.cliente, cabeceras, ("a.xml", xml_factura("FV-W9")))
    assert r.status_code == 403 and entorno_web.transacciones.listar() == []


def test_la_carga_exige_el_token_csrf(entorno_web):
    sesion_web(entorno_web.cliente, A)
    r = entorno_web.cliente.post("/web/cargar", files=[("archivos", ("a.xml", xml_factura("FV-W8"), "text/xml"))])
    assert r.status_code == 403 and entorno_web.transacciones.listar() == []


def test_el_formulario_de_carga(entorno_web):
    sesion_web(entorno_web.cliente, A)
    pagina = entorno_web.cliente.get("/web/cargar").text
    assert 'type="file" name="archivos"' in pagina and "multiple" in pagina
    assert EstadoTransaccion.EN_COLA_LLM.value not in pagina
