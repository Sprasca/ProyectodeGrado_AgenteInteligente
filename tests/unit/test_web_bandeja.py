"""Interfaz web: bandeja de notificaciones (RF04) y contador de no leídas del encabezado."""

from autenticacion_pruebas import USUARIOS
from web_pruebas import htmx, sesion_web

from agente.domain.enums import Rol, TipoNotificacion
from agente.domain.notificaciones import Causa

C, A, ADM = Rol.CONTADOR, Rol.AUXILIAR, Rol.ADMIN
T = TipoNotificacion


def _registrar(web, tipo=T.ARCHIVO_NO_RECIBIDO, clave="archivo:a.xml", mensaje="No se recibió a.xml"):
    return web.notificaciones.registrar(Causa(tipo, clave, mensaje, {"archivo": "a.xml"}))


def test_cada_rol_ve_solo_las_suyas_y_el_admin_las_tecnicas(entorno_web):
    _registrar(entorno_web)
    _registrar(entorno_web, T.TRANSACCION_EN_ALERTA, "transaccion:1", "La factura FV-1 quedó en alerta")
    sesion_web(entorno_web.cliente, ADM)
    admin = entorno_web.cliente.get("/web/bandeja").text
    assert "Notificaciones técnicas" in admin and "No se recibió a.xml" in admin and "FV-1" not in admin
    assert "Alerta técnica: archivo no recibido" in admin  # el título del dominio, no el código
    sesion_web(entorno_web.cliente, C)
    contador = entorno_web.cliente.get("/web/bandeja").text
    assert "FV-1 quedó en alerta" in contador and "a.xml" not in contador
    sesion_web(entorno_web.cliente, A)
    auxiliar = entorno_web.cliente.get("/web/bandeja").text
    assert "FV-1 quedó en alerta" in auxiliar and "Informativa" in auxiliar


def test_contador_de_no_leidas_se_actualiza_solo_sin_renovar_la_sesion(entorno_web):
    _registrar(entorno_web, clave="archivo:1.xml")
    _registrar(entorno_web, clave="archivo:2.xml")
    sesion_web(entorno_web.cliente, ADM)
    pagina = entorno_web.cliente.get("/web/bandeja").text
    assert 'hx-get="/web/bandeja/no-leidas"' in pagina and "every 15s" in pagina and "X-Sondeo" in pagina
    r = entorno_web.cliente.get("/web/bandeja/no-leidas", headers=htmx(**{"X-Sondeo": "1"}))
    assert r.status_code == 200 and "2 sin leer" in r.text
    assert "set-cookie" not in r.headers


def test_el_intervalo_de_actualizacion_es_configurable(entorno_web, monkeypatch):
    from agente.config import get_settings

    monkeypatch.setenv("WEB_ACTUALIZACION_SEGUNDOS", "40")
    get_settings.cache_clear()
    try:
        sesion_web(entorno_web.cliente, C)
        assert "every 40s" in entorno_web.cliente.get("/web/bandeja").text
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()


def test_leer_una_y_todas(entorno_web):
    uno = _registrar(entorno_web, clave="archivo:1.xml")
    _registrar(entorno_web, clave="archivo:2.xml")
    cabeceras = sesion_web(entorno_web.cliente, ADM)
    r = entorno_web.cliente.post(f"/web/bandeja/{uno}/leer", headers=htmx(cabeceras))
    assert r.status_code == 200 and f'id="notificacion-{uno}"' in r.text and "Sin leer" not in r.text
    assert r.headers["HX-Trigger"] == "notificaciones-cambiaron"
    assert entorno_web.notificaciones.contar_no_leidas(3) == 1
    r = entorno_web.cliente.post("/web/bandeja/leer-todas", headers=htmx(cabeceras))
    assert r.headers["HX-Redirect"] == "/web/bandeja"
    assert entorno_web.notificaciones.contar_no_leidas(3) == 0
    assert "Se marcaron 1 como leídas." in entorno_web.cliente.get("/web/bandeja").text


def test_atender_a_mano(entorno_web):
    tecnica = _registrar(entorno_web)
    cabeceras = sesion_web(entorno_web.cliente, ADM)
    assert "Marcar atendida" in entorno_web.cliente.get("/web/bandeja").text
    r = entorno_web.cliente.post(f"/web/bandeja/{tecnica}/atender", headers=htmx(cabeceras))
    assert r.status_code == 200 and "Atendida el" in r.text


def test_la_que_se_atiende_sola_no_ofrece_atender_y_responde_409_en_espanol(entorno_web):
    alerta = _registrar(entorno_web, T.TRANSACCION_EN_ALERTA, "transaccion:1", "FV-1 en alerta")
    cabeceras = sesion_web(entorno_web.cliente, C)
    assert "Marcar atendida" not in entorno_web.cliente.get("/web/bandeja").text
    r = entorno_web.cliente.post(f"/web/bandeja/{alerta}/atender", headers=htmx(cabeceras))
    assert r.status_code == 409 and r.headers["HX-Retarget"] == "#mensajes" and 'class="aviso error"' in r.text


def test_la_notificacion_de_otro_usuario_no_existe_para_el(entorno_web):
    tecnica = _registrar(entorno_web)
    cabeceras = sesion_web(entorno_web.cliente, C)
    r = entorno_web.cliente.post(f"/web/bandeja/{tecnica}/leer", headers=htmx(cabeceras))
    assert r.status_code == 404
    assert entorno_web.notificaciones.contar_no_leidas(3) == 1


def test_sin_htmx_las_acciones_redirigen_a_la_bandeja(entorno_web):
    uno = _registrar(entorno_web)
    cabeceras = sesion_web(entorno_web.cliente, ADM)
    r = entorno_web.cliente.post(f"/web/bandeja/{uno}/leer", headers=cabeceras)
    assert r.status_code == 303 and r.headers["location"] == "/web/bandeja"


def test_filtros(entorno_web):
    uno = _registrar(entorno_web, clave="archivo:1.xml", mensaje="Primera")
    _registrar(entorno_web, clave="archivo:2.xml", mensaje="Segunda")
    entorno_web.notificaciones.leer(3, uno)
    sesion_web(entorno_web.cliente, ADM)
    pagina = entorno_web.cliente.get("/web/bandeja?no_leidas=true").text
    assert "Segunda" in pagina and "Primera" not in pagina


def test_menu_por_rol(entorno_web):
    for rol in (C, A, ADM):
        sesion_web(entorno_web.cliente, rol)
        assert 'href="/web/bandeja"' in entorno_web.cliente.get("/web/").text


# --- la notificación de alerta, por partes ------------------------------------------------------------------


def _datos_de_alerta(**evidencia):
    return {
        "numero_factura": "FV-PP1",
        "descripcion_venta": ["Servicio de grúa"],
        "motivos": ["Línea 1: falta validar la sugerencia."],
        "valor_total": "416500",
        "nit_adquirente": "900123456",
        "evidencia": [{"id_linea": "1", "cuenta_sugerida": "421505", **evidencia}],
    }


def test_la_alerta_se_muestra_por_partes_con_la_cuenta_y_cifras_con_coma(entorno_web):
    datos = _datos_de_alerta(nombre_cuenta_sugerida="Servicio de transporte", similitud=0.5853, confianza="0.850")
    entorno_web.notificaciones.registrar(Causa(T.TRANSACCION_EN_ALERTA, "transaccion:pp1", "mensaje guardado", datos))
    sesion_web(entorno_web.cliente, C)
    pagina = entorno_web.cliente.get("/web/bandeja").text
    assert "La factura FV-PP1 quedó en alerta." in pagina and "Servicio de grúa" in pagina
    assert "Línea 1: falta validar la sugerencia." in pagina
    assert "421505</span> · Servicio de transporte" in pagina and "(similitud 0,59, confianza 0,85)" in pagina
    assert "0.5853" not in pagina and "mensaje guardado" not in pagina


def test_una_alerta_anterior_sin_nombre_muestra_el_codigo_y_conserva_su_mensaje(entorno_web):
    datos = _datos_de_alerta(similitud="0.5853", confianza=None)
    entorno_web.notificaciones.registrar(Causa(T.TRANSACCION_EN_ALERTA, "transaccion:pp2", "texto original", datos))
    sesion_web(entorno_web.cliente, C)
    pagina = entorno_web.cliente.get("/web/bandeja").text
    assert "421505</span> <span" in pagina and "(similitud 0,59, confianza descartada)" in pagina
    (guardada,) = [n for n in entorno_web.notificaciones.listar(USUARIOS[C].id) if n.datos.get("numero_factura")]
    assert guardada.mensaje == "texto original"  # la base no se reescribe
