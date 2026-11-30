"""Interfaz web: transacciones del día, cola del LLM y detalle con la factura legible (RF05, RF08)."""

from pathlib import Path

from autenticacion_pruebas import USUARIOS
from fabricas import resultado_alerta_con_asiento, resultado_aprobado, resultado_en_cola
from web_pruebas import htmx, sesion_web

from agente.application.registrar_documento import clasificar_documento, guardar_documento
from agente.domain.documento import DocumentoOriginal
from agente.domain.enums import CanalRecepcion, Rol, TipoDocumento

C, A, ADM = Rol.CONTADOR, Rol.AUXILIAR, Rol.ADMIN
FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def registrar_xml(web, catalogo, archivo: str):
    """Registra una factura de tests/fixtures como la carga manual (con su documento original)."""
    contenido = (FIXTURES / archivo).read_bytes()
    resultado = clasificar_documento(contenido, TipoDocumento.XML, catalogo, usar_nlp=False)
    documento = DocumentoOriginal.recibido(Path(archivo).name, TipoDocumento.XML, contenido)
    return guardar_documento(
        resultado, documento, web.transacciones, canal=CanalRecepcion.API, usuario_id=USUARIOS[A].id
    )


# --- del día ----------------------------------------------------------------------------------------------


def test_las_del_dia_con_la_cola_del_llm_y_actualizacion_automatica(entorno_web, catalogo):
    entorno_web.transacciones.guardar(resultado_aprobado(catalogo, "FV-D1"))
    entorno_web.transacciones.guardar(resultado_alerta_con_asiento(catalogo, "FV-D2"))
    entorno_web.transacciones.guardar(resultado_en_cola(catalogo, "FV-D3"))
    sesion_web(entorno_web.cliente, A)
    pagina = entorno_web.cliente.get("/web/transacciones").text
    assert "(en curso)" in pagina and all(n in pagina for n in ("FV-D1", "FV-D2", "FV-D3"))
    assert "Cola del modelo de lenguaje" in pagina and "En clasificación" in pagina
    assert 'hx-get="/web/transacciones/tabla?fecha_jornada=' in pagina and "every 15s" in pagina
    assert "$ 119.000" in pagina and "EN_ALERTA" not in pagina.replace('class="etiqueta EN_ALERTA"', "")
    tabla = entorno_web.cliente.get("/web/transacciones/tabla", headers=htmx(**{"X-Sondeo": "1"}))
    assert tabla.status_code == 200 and "FV-D3" in tabla.text and "set-cookie" not in tabla.headers


def test_otra_jornada(entorno_web, catalogo):
    entorno_web.transacciones.guardar(resultado_aprobado(catalogo, "FV-D1"))
    sesion_web(entorno_web.cliente, C)
    pagina = entorno_web.cliente.get("/web/transacciones?fecha_jornada=2000-01-01").text
    assert "01/01/2000" in pagina and "FV-D1" not in pagina and "No se han recibido facturas" in pagina


# --- detalle: factura legible -------------------------------------------------------------------------------


def test_el_detalle_muestra_la_factura_legible_y_no_el_xml(entorno_web, catalogo):
    id_ = registrar_xml(entorno_web, catalogo, "fase6b/a_descuento_linea.xml")
    sesion_web(entorno_web.cliente, A)
    pagina = entorno_web.cliente.get(f"/web/transacciones/{id_}").text
    factura = entorno_web.transacciones.documento(id_)
    assert "FV-6B-A" in pagina
    assert "Comercializadora Demo SAS · NIT 900123456" in pagina and "Cliente Ejemplo · NIT 800987654" in pagina
    assert "IVA 19 %" in pagina and "Descuento" in pagina and "Total a pagar" in pagina
    assert f'href="/web/transacciones/{id_}/documento"' in pagina and "Descargar el archivo original" in pagina
    assert "<cbc:" not in pagina and "&lt;cbc:" not in pagina  # nunca el XML crudo
    assert factura is not None


def test_retenciones_y_total_en_pesos(entorno_web, catalogo):
    id_ = registrar_xml(entorno_web, catalogo, "fase6b/f_retenciones_contado.xml")
    sesion_web(entorno_web.cliente, C)
    pagina = entorno_web.cliente.get(f"/web/transacciones/{id_}").text
    assert "Retención" in pagina and "27/11/2026" in pagina and "$ 1.190.000" in pagina


def test_el_detalle_muestra_la_clasificacion_el_asiento_y_la_trazabilidad(entorno_web, catalogo):
    id_ = registrar_xml(entorno_web, catalogo, "factura_comercio_contado.xml")
    sesion_web(entorno_web.cliente, C)
    pagina = entorno_web.cliente.get(f"/web/transacciones/{id_}").text
    assert "Clasificación propuesta" in pagina and "Clasificada por una regla" in pagina
    assert "Asiento contable" in pagina and "Totales" in pagina
    assert "Trazabilidad" in pagina and "Recibida" in pagina and "Auxiliar de Prueba" in pagina
    assert "Carga manual" in pagina and "El sistema" in pagina  # la clasificación es automática


def test_el_motivo_de_la_alerta_va_primero(entorno_web, catalogo):
    id_ = entorno_web.transacciones.guardar(resultado_alerta_con_asiento(catalogo, "FV-M1"))
    sesion_web(entorno_web.cliente, C)
    pagina = entorno_web.cliente.get(f"/web/transacciones/{id_}").text
    motivo = entorno_web.transacciones.obtener(id_).motivos_alerta[0]
    assert "Por qué quedó en alerta" in pagina and motivo in pagina
    assert pagina.index("Por qué quedó en alerta") < pagina.index("Clasificación propuesta")
    assert "no tiene el documento original guardado" in pagina


def test_descargar_el_archivo_original(entorno_web, catalogo):
    id_ = registrar_xml(entorno_web, catalogo, "fase6b/a_descuento_linea.xml")
    sesion_web(entorno_web.cliente, A)
    r = entorno_web.cliente.get(f"/web/transacciones/{id_}/documento")
    assert r.status_code == 200 and r.content == (FIXTURES / "fase6b/a_descuento_linea.xml").read_bytes()
    assert r.headers["content-disposition"].startswith('attachment; filename="a_descuento_linea.xml"')


def test_transaccion_inexistente_404_en_espanol(entorno_web):
    sesion_web(entorno_web.cliente, C)
    r = entorno_web.cliente.get("/web/transacciones/6f1c0b6e-2f2a-4a6e-9d7c-1a2b3c4d5e6f")
    assert r.status_code == 404 and "no existe" in r.text


def test_el_auxiliar_no_ve_acciones_de_resolucion(entorno_web, catalogo):
    id_ = entorno_web.transacciones.guardar(resultado_alerta_con_asiento(catalogo, "FV-M2"))
    sesion_web(entorno_web.cliente, A)
    pagina = entorno_web.cliente.get(f"/web/transacciones/{id_}").text
    assert "Aprobar" not in pagina and "Rechazar" not in pagina
