"""Interfaz web: revisión del contador (RF05). Una alerta se resuelve en no más de tres pasos (manual, 2.3.7)."""

import re
from decimal import Decimal

import pytest
from autenticacion_pruebas import USUARIOS
from fabricas import resultado_alerta_con_asiento, resultado_alerta_sin_asiento, resultado_aprobado
from web_pruebas import htmx, sesion_web

from agente.domain.enums import EstadoTransaccion, Naturaleza, Rol, TipoEvento

C, A = Rol.CONTADOR, Rol.AUXILIAR
MOTIVO = "La cuenta correcta es la de bancos"


class Usuario:
    """Cuenta las peticiones que hace el usuario: un paso es abrir una pantalla o enviar una acción."""

    def __init__(self, cliente, cabeceras):
        self.cliente, self.cabeceras, self.pasos = cliente, cabeceras, 0

    def abrir(self, ruta):
        self.pasos += 1
        r = self.cliente.get(ruta)
        assert r.status_code == 200, r.text
        return r.text

    def enviar(self, ruta, datos=None):
        self.pasos += 1
        return self.cliente.post(ruta, data=datos or {}, headers=htmx(self.cabeceras))


def _enlace_de_revision(bandeja: str, numero: str) -> str:
    fila = next(f for f in bandeja.split("<tr>") if numero in f)
    return re.search(r'href="(/web/transacciones/[0-9a-f-]+)"', fila).group(1)


def test_aprobar_una_alerta_en_tres_pasos(entorno_web, catalogo):
    id_ = entorno_web.transacciones.guardar(resultado_alerta_con_asiento(catalogo, "FV-R1"))
    contador = Usuario(entorno_web.cliente, sesion_web(entorno_web.cliente, C))
    bandeja = contador.abrir("/web/alertas")  # 1. la bandeja de alertas
    revision = contador.abrir(_enlace_de_revision(bandeja, "FV-R1"))  # 2. la transacción
    assert entorno_web.transacciones.obtener(id_).motivos_alerta[0] in revision  # el motivo, sin explorar más
    r = contador.enviar(f"/web/transacciones/{id_}/aprobar")  # 3. aprobar
    assert r.headers["HX-Redirect"] == "/web/alertas"
    assert contador.pasos == 3
    assert entorno_web.transacciones.obtener(id_).estado is EstadoTransaccion.APROBADA_CONTADOR
    assert entorno_web.transacciones.eventos(id_)[-1].usuario_id == USUARIOS[C].id
    assert "La factura FV-R1 quedó aprobada." in entorno_web.cliente.get("/web/alertas").text


def test_corregir_sobre_el_asiento_propuesto_en_tres_pasos(entorno_web, catalogo):
    id_ = entorno_web.transacciones.guardar(resultado_alerta_con_asiento(catalogo, "FV-R2"))
    propuesta = entorno_web.transacciones.obtener(id_).partidas
    contador = Usuario(entorno_web.cliente, sesion_web(entorno_web.cliente, C))
    bandeja = contador.abrir("/web/alertas")
    revision = contador.abrir(_enlace_de_revision(bandeja, "FV-R2"))
    # El formulario ya trae el asiento propuesto, con los valores en pesos colombianos y el cuadre en pantalla.
    for p in propuesta:
        assert f'value="{p.cuenta}"' in revision
    assert 'value="119.000"' in revision and "data-cuadre" in revision and "data-cuadre-guardar" in revision
    assert "/web/estatico/pesos.js" in revision
    bancos = catalogo.resolver("bancos")
    datos = {
        "cuenta": [bancos, "4135", catalogo.cuenta_iva()],
        "naturaleza": ["DEBITO", "CREDITO", "CREDITO"],
        "valor": ["119.000", "100.000,00", "19000"],
        "descripcion": ["Cobro por banco", "Ingreso", "IVA"],
        "motivo": MOTIVO,
    }
    r = contador.enviar(f"/web/transacciones/{id_}/corregir", datos)
    assert r.headers["HX-Redirect"] == "/web/alertas" and contador.pasos == 3
    corregida = entorno_web.transacciones.obtener(id_)
    assert corregida.estado is EstadoTransaccion.CORREGIDA_CONTADOR
    assert [(p.cuenta, p.naturaleza, p.valor) for p in corregida.partidas] == [
        (bancos, Naturaleza.DEBITO, Decimal("119000")),
        ("4135", Naturaleza.CREDITO, Decimal("100000")),
        (catalogo.cuenta_iva(), Naturaleza.CREDITO, Decimal("19000")),
    ]
    evento = entorno_web.transacciones.eventos(id_)[-1]
    assert (evento.tipo, evento.motivo) == (TipoEvento.CORREGIDA, MOTIVO)


def _corregir(entorno_web, cabeceras, id_, valores, catalogo, motivo=MOTIVO, cuentas=None):
    cuentas = cuentas or [catalogo.resolver("caja"), "4135", catalogo.cuenta_iva()]
    datos = {
        "cuenta": cuentas,
        "naturaleza": ["DEBITO", "CREDITO", "CREDITO"],
        "valor": valores,
        "descripcion": ["", "", ""],
        "motivo": motivo,
    }
    return entorno_web.cliente.post(f"/web/transacciones/{id_}/corregir", data=datos, headers=htmx(cabeceras))


def test_el_servidor_sigue_validando_el_cuadre(entorno_web, catalogo):
    id_ = entorno_web.transacciones.guardar(resultado_alerta_con_asiento(catalogo, "FV-R3"))
    cabeceras = sesion_web(entorno_web.cliente, C)
    r = _corregir(entorno_web, cabeceras, id_, ["119.000", "100.000", "18.000"], catalogo)
    assert r.status_code == 422 and r.headers["HX-Retarget"] == "#mensajes" and "descuadrado" in r.text
    assert entorno_web.transacciones.obtener(id_).estado is EstadoTransaccion.EN_ALERTA


@pytest.mark.parametrize(
    ("valores", "mensaje"),
    [(["119.000", "abc", "19.000"], "Partida 2"), (["119.000", "100.000", "19.000,555"], "más de dos decimales")],
)
def test_valores_que_no_se_entienden(entorno_web, catalogo, valores, mensaje):
    id_ = entorno_web.transacciones.guardar(resultado_alerta_con_asiento(catalogo, "FV-R4"))
    cabeceras = sesion_web(entorno_web.cliente, C)
    r = _corregir(entorno_web, cabeceras, id_, valores, catalogo)
    assert r.status_code == 422 and mensaje in r.text and "Revise las partidas del asiento" in r.text
    assert entorno_web.transacciones.obtener(id_).estado is EstadoTransaccion.EN_ALERTA


def test_cuenta_fuera_del_catalogo_y_motivo_corto(entorno_web, catalogo):
    id_ = entorno_web.transacciones.guardar(resultado_alerta_con_asiento(catalogo, "FV-R5"))
    cabeceras = sesion_web(entorno_web.cliente, C)
    cuentas = [catalogo.resolver("caja"), "999999", catalogo.cuenta_iva()]
    r = _corregir(entorno_web, cabeceras, id_, ["119.000", "100.000", "19.000"], catalogo, cuentas=cuentas)
    assert r.status_code == 422 and "999999" in r.text
    r = _corregir(entorno_web, cabeceras, id_, ["119.000", "100.000", "19.000"], catalogo, motivo="corto")
    assert r.status_code == 422 and "al menos 10 caracteres" in r.text
    assert entorno_web.transacciones.obtener(id_).estado is EstadoTransaccion.EN_ALERTA


def test_sin_asiento_propuesto_trae_filas_vacias_y_no_ofrece_aprobar(entorno_web, catalogo):
    id_ = entorno_web.transacciones.guardar(resultado_alerta_sin_asiento(catalogo, "FV-R6"))
    sesion_web(entorno_web.cliente, C)
    pagina = entorno_web.cliente.get(f"/web/transacciones/{id_}").text
    assert "Aprobar el asiento propuesto" not in pagina and "Guardar la corrección" in pagina
    assert pagina.count("<tr data-partida>") == 3  # dos filas y la plantilla para agregar más


def test_rechazar_con_motivo(entorno_web, catalogo):
    id_ = entorno_web.transacciones.guardar(resultado_alerta_con_asiento(catalogo, "FV-R7"))
    cabeceras = sesion_web(entorno_web.cliente, C)
    url = f"/web/transacciones/{id_}/rechazar"
    corto = entorno_web.cliente.post(url, data={"motivo": "no"}, headers=htmx(cabeceras))
    assert corto.status_code == 422 and "al menos 10 caracteres" in corto.text
    r = entorno_web.cliente.post(url, data={"motivo": "Factura anulada por el cliente"}, headers=htmx(cabeceras))
    assert r.headers["HX-Redirect"] == "/web/alertas"
    assert entorno_web.transacciones.obtener(id_).estado is EstadoTransaccion.RECHAZADA


def test_una_ya_resuelta_no_ofrece_aprobar_y_el_servidor_lo_impide(entorno_web, catalogo):
    id_ = entorno_web.transacciones.guardar(resultado_aprobado(catalogo, "FV-R8"))
    cabeceras = sesion_web(entorno_web.cliente, C)
    assert "Aprobar el asiento propuesto" not in entorno_web.cliente.get(f"/web/transacciones/{id_}").text
    r = entorno_web.cliente.post(f"/web/transacciones/{id_}/aprobar", headers=htmx(cabeceras))
    assert r.status_code == 409 and "«En alerta»" in r.text


def test_la_bandeja_de_alertas_muestra_fecha_valor_adquirente_y_motivo(entorno_web, catalogo):
    id_ = entorno_web.transacciones.guardar(resultado_alerta_con_asiento(catalogo, "FV-R9"))
    entorno_web.transacciones.guardar(resultado_aprobado(catalogo, "FV-OK"))
    t = entorno_web.transacciones.obtener(id_)
    sesion_web(entorno_web.cliente, C)
    pagina = entorno_web.cliente.get("/web/alertas").text
    assert "FV-R9" in pagina and "FV-OK" not in pagina
    assert "15/03/2025" in pagina and "$ 119.000" in pagina and t.nit_adquirente in pagina
    assert t.motivos_alerta[0] in pagina and "every 15s" in pagina


def test_el_auxiliar_no_resuelve(entorno_web, catalogo):
    id_ = entorno_web.transacciones.guardar(resultado_alerta_con_asiento(catalogo, "FV-R10"))
    cabeceras = sesion_web(entorno_web.cliente, A)
    r = entorno_web.cliente.post(f"/web/transacciones/{id_}/aprobar", headers=htmx(cabeceras))
    assert r.status_code == 403
    assert entorno_web.transacciones.obtener(id_).estado is EstadoTransaccion.EN_ALERTA


# --- contador de alertas de la barra lateral -------------------------------------------------------------------


def _cantidad(cliente) -> str:
    r = cliente.get("/web/alertas/cantidad", headers=htmx(**{"X-Sondeo": "1"}))
    assert r.status_code == 200 and "set-cookie" not in r.headers  # el sondeo no renueva la sesión
    return re.search(r">(\d+)</span>", r.text).group(1)


def test_contar_alertas_solo_cuenta_las_en_alerta(entorno_web, catalogo):
    from agente.application.transacciones import contar_alertas

    assert contar_alertas(entorno_web.transacciones) == 0
    entorno_web.transacciones.guardar(resultado_alerta_con_asiento(catalogo, "FV-CA1"))
    entorno_web.transacciones.guardar(resultado_alerta_sin_asiento(catalogo, "FV-CA2"))
    entorno_web.transacciones.guardar(resultado_aprobado(catalogo, "FV-CA3"))
    assert contar_alertas(entorno_web.transacciones) == 2


def test_el_contador_ve_cuantas_alertas_hay_y_se_actualiza_solo(entorno_web, catalogo):
    id_ = entorno_web.transacciones.guardar(resultado_alerta_con_asiento(catalogo, "FV-CA4"))
    entorno_web.transacciones.guardar(resultado_alerta_con_asiento(catalogo, "FV-CA5"))
    entorno_web.transacciones.guardar(resultado_aprobado(catalogo, "FV-CA6"))
    cabeceras = sesion_web(entorno_web.cliente, C)
    pagina = entorno_web.cliente.get("/web/").text
    menu = pagina[pagina.index('<nav aria-label="Menú principal">') : pagina.index("</nav>")]
    assert 'id="contador-alertas"' in menu and 'hx-get="/web/alertas/cantidad"' in menu and "every 15s" in menu
    assert _cantidad(entorno_web.cliente) == "2"
    r = entorno_web.cliente.post(f"/web/transacciones/{id_}/aprobar", headers=htmx(cabeceras))
    entorno_web.cliente.get(r.headers["HX-Redirect"])  # htmx va a la bandeja de alertas (y muestra el aviso)
    assert _cantidad(entorno_web.cliente) == "1"


def test_sin_alertas_el_contador_queda_en_cero(entorno_web):
    sesion_web(entorno_web.cliente, C)
    r = entorno_web.cliente.get("/web/alertas/cantidad", headers=htmx(**{"X-Sondeo": "1"}))
    assert 'class="contador cero"' in r.text and _cantidad(entorno_web.cliente) == "0"


@pytest.mark.parametrize("rol", [A, Rol.ADMIN])
def test_el_auxiliar_y_el_admin_no_ven_el_contador_de_alertas(entorno_web, catalogo, rol):
    entorno_web.transacciones.guardar(resultado_alerta_con_asiento(catalogo, "FV-CA7"))
    sesion_web(entorno_web.cliente, rol)
    pagina = entorno_web.cliente.get("/web/").text
    assert "contador-alertas" not in pagina and "/web/alertas/cantidad" not in pagina
    r = entorno_web.cliente.get("/web/alertas/cantidad", headers=htmx(**{"X-Sondeo": "1"}))
    assert r.status_code == 403


def test_el_contador_de_alertas_sin_sesion_pide_entrar(entorno_web):
    r = entorno_web.cliente.get("/web/alertas/cantidad", headers=htmx(**{"X-Sondeo": "1"}))
    assert r.status_code == 401 and r.headers["HX-Redirect"].startswith("/web/entrar")
