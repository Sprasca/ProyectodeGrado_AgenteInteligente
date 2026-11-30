"""Interfaz web: reglas y cuentas (RF09), con la advertencia de conflicto antes de guardar."""

from web_pruebas import csrf_de, htmx, sesion_web

from agente.domain.enums import AccionHistorial, Rol

C, A = Rol.CONTADOR, Rol.AUXILIAR


def _regla(codigo="R-WEB", cuenta="4135", palabras="cemento, ladrillo", descripcion="Materiales", **extra):
    return {"codigo": codigo, "cuenta_ingreso": cuenta, "palabras_clave": palabras, "descripcion": descripcion, **extra}


def test_listar_y_ver_las_reglas(entorno_web):
    sesion_web(entorno_web.cliente, A)
    lista = entorno_web.cliente.get("/web/reglas").text
    assert "R-4135-COMERCIO" in lista and "mercancia" in lista and "Nueva regla" not in lista
    detalle = entorno_web.cliente.get("/web/reglas/R-4135-COMERCIO").text
    assert "Historial" in detalle and "Guardar" not in detalle and "disabled" in detalle  # el auxiliar solo lee


def test_crear_una_regla(entorno_web):
    cabeceras = sesion_web(entorno_web.cliente, C)
    assert "Nueva regla" in entorno_web.cliente.get("/web/reglas").text
    r = entorno_web.cliente.post("/web/reglas", data=_regla(), headers=htmx(cabeceras))
    assert r.headers["HX-Redirect"] == "/web/reglas/R-WEB"
    regla = entorno_web.reglas.obtener_regla("R-WEB")
    assert regla.cuenta_ingreso == "4135" and set(regla.palabras_clave) == {"cemento", "ladrillo"}
    (cambio,) = entorno_web.reglas.historial("R-WEB")
    assert (cambio.accion, cambio.usuario) == (AccionHistorial.CREAR, "contadora")
    assert "Se guardó la regla R-WEB." in entorno_web.cliente.get("/web/reglas/R-WEB").text


def test_el_conflicto_se_advierte_antes_de_guardar_y_se_puede_confirmar(entorno_web):
    cabeceras = sesion_web(entorno_web.cliente, C)
    datos = _regla(palabras="flete, cemento")  # «flete» es de R-4145-TRANSPORTE (otra cuenta)
    r = entorno_web.cliente.post("/web/reglas", data=datos, headers=htmx(cabeceras))
    assert r.status_code == 409
    assert "todavía no se guardó" in r.text and "flete" in r.text and "R-4145-TRANSPORTE" in r.text
    assert "Guardar de todos modos" in r.text and 'value="R-WEB"' in r.text  # conserva lo escrito
    assert entorno_web.reglas.obtener_regla("R-WEB") is None
    r = entorno_web.cliente.post("/web/reglas", data={**datos, "confirmar": "true"}, headers=htmx(cabeceras))
    assert r.headers["HX-Redirect"] == "/web/reglas/R-WEB"
    assert "flete" in entorno_web.reglas.obtener_regla("R-WEB").palabras_clave


def test_errores_de_la_regla_junto_al_formulario(entorno_web):
    cabeceras = sesion_web(entorno_web.cliente, C)
    r = entorno_web.cliente.post("/web/reglas", data=_regla(cuenta="1105", palabras=""), headers=htmx(cabeceras))
    assert r.status_code == 422 and "La regla no se guardó" in r.text
    assert entorno_web.reglas.obtener_regla("R-WEB") is None


def test_editar_con_conflicto_y_luego_confirmar(entorno_web):
    cabeceras = sesion_web(entorno_web.cliente, C)
    datos = {"cuenta_ingreso": "4135", "palabras_clave": "mercancia, flete", "descripcion": "Comercio"}
    r = entorno_web.cliente.post("/web/reglas/R-4135-COMERCIO", data=datos, headers=htmx(cabeceras))
    assert r.status_code == 409 and "flete" not in entorno_web.reglas.obtener_regla("R-4135-COMERCIO").palabras_clave
    r = entorno_web.cliente.post(
        "/web/reglas/R-4135-COMERCIO", data={**datos, "confirmar": "true"}, headers=htmx(cabeceras)
    )
    assert r.status_code == 200
    assert "flete" in entorno_web.reglas.obtener_regla("R-4135-COMERCIO").palabras_clave


def test_desactivar_y_activar(entorno_web):
    cabeceras = sesion_web(entorno_web.cliente, C)
    r = entorno_web.cliente.post("/web/reglas/R-4135-COMERCIO/desactivar", headers=htmx(cabeceras))
    assert r.headers["HX-Redirect"] == "/web/reglas/R-4135-COMERCIO"
    assert entorno_web.reglas.obtener_regla("R-4135-COMERCIO").activa is False
    pagina = entorno_web.cliente.get("/web/reglas/R-4135-COMERCIO").text
    assert "Inactiva" in pagina and "Activar" in pagina and "Desactivada" in pagina
    entorno_web.cliente.post("/web/reglas/R-4135-COMERCIO/activar", headers=htmx(cabeceras))
    assert entorno_web.reglas.obtener_regla("R-4135-COMERCIO").activa is True


def test_regla_inexistente_404(entorno_web):
    sesion_web(entorno_web.cliente, C)
    r = entorno_web.cliente.get("/web/reglas/R-NO-EXISTE")
    assert r.status_code == 404 and "No existe la regla R-NO-EXISTE." in r.text


def test_crear_una_cuenta(entorno_web):
    sesion_web(entorno_web.cliente, C)
    # Sin htmx: el formulario envía el token en el campo csrf y la respuesta es una redirección.
    datos = {"codigo": "4199", "nombre": "Otros ingresos de prueba", "naturaleza": "CREDITO", "csrf": csrf_de(C)}
    r = entorno_web.cliente.post("/web/cuentas", data=datos)
    assert r.status_code == 303 and r.headers["location"] == "/web/cuentas"
    pagina = entorno_web.cliente.get("/web/cuentas").text
    assert "Se creó la cuenta 4199 Otros ingresos de prueba." in pagina and "Crédito" in pagina


def test_cuenta_repetida_o_invalida(entorno_web):
    cabeceras = sesion_web(entorno_web.cliente, C)
    repetida = {"codigo": "4135", "nombre": "Otra", "naturaleza": "CREDITO"}
    r = entorno_web.cliente.post("/web/cuentas", data=repetida, headers=htmx(cabeceras))
    assert r.status_code == 409 and "4135" in r.text
    sin_naturaleza = {"codigo": "4198", "nombre": "Otra", "naturaleza": ""}
    r = entorno_web.cliente.post("/web/cuentas", data=sin_naturaleza, headers=htmx(cabeceras))
    assert r.status_code == 422 and "débito o crédito" in r.text


def test_el_auxiliar_no_cambia_el_catalogo(entorno_web):
    cabeceras = sesion_web(entorno_web.cliente, A)
    r = entorno_web.cliente.post("/web/reglas/R-4135-COMERCIO/desactivar", headers=htmx(cabeceras))
    assert r.status_code == 403 and entorno_web.reglas.obtener_regla("R-4135-COMERCIO").activa is True
    assert "Nueva cuenta" not in entorno_web.cliente.get("/web/cuentas").text
