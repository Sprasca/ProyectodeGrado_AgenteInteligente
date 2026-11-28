"""Cola del LLM y la jornada (RF06): una factura EN_COLA_LLM bloquea la consolidación como una alerta, la
jornada dice cuántas hay en clasificación y el cierre programado espera a que la cola de la jornada se vacíe."""

from datetime import timedelta

import pytest
from autenticacion_pruebas import USUARIOS, encabezados
from fabricas import resultado_alerta_con_asiento, resultado_aprobado, resultado_en_cola
from test_cierre_programado import A_LAS_10, CORTE_24, HOY, Entorno

from agente.domain.enums import Rol, TipoNotificacion, TipoReporte
from agente.domain.errors import ConsolidacionBloqueadaError
from agente.domain.reportes import ResumenJornada, validar_nuevo_reporte


def _resumen(alertas=0, en_cola=0):
    return ResumenJornada(HOY, frozenset(), None, 0, alertas, 1, 1, en_cola)


def test_en_clasificacion_bloquea_con_el_mensaje():
    with pytest.raises(ConsolidacionBloqueadaError) as exc:
        validar_nuevo_reporte(_resumen(en_cola=3), TipoReporte.PARCIAL)
    assert "3 facturas en clasificación" in str(exc.value)
    assert (exc.value.pendientes, exc.value.en_clasificacion) == (0, 3)


def test_alertas_y_cola_a_la_vez():
    with pytest.raises(ConsolidacionBloqueadaError) as exc:
        validar_nuevo_reporte(_resumen(alertas=2, en_cola=1), TipoReporte.CIERRE)
    assert "hay 2 transacción(es) EN_ALERTA" in str(exc.value) and "1 facturas en clasificación" in str(exc.value)


def test_la_api_muestra_las_facturas_en_clasificacion_y_no_avisa_al_contador(entorno_api, catalogo):
    entorno_api.transacciones.guardar(resultado_aprobado(catalogo, "FV-J-1"))
    entorno_api.transacciones.guardar(resultado_en_cola(catalogo, "FV-J-2"))
    estado = entorno_api.cliente.get("/reportes/jornada", headers=encabezados(Rol.AUXILIAR)).json()
    assert (estado["en_clasificacion"], estado["alertas_pendientes"], estado["puede_consolidar"]) == (1, 0, False)
    assert "1 facturas en clasificación (en la cola del LLM)." in estado["motivos"]

    r = entorno_api.cliente.post("/reportes/consolidar", json={"tipo": "PARCIAL"}, headers=encabezados(Rol.AUXILIAR))
    assert r.status_code == 409
    assert (r.json()["pendientes"], r.json()["en_clasificacion"]) == (0, 1)
    assert "1 facturas en clasificación" in r.json()["detail"]
    # Nada que resolver para el contador: las facturas salen solas de la cola.
    assert entorno_api.notificaciones.listar(USUARIOS[Rol.CONTADOR].id) == []


@pytest.fixture
def entorno(catalogo):
    return Entorno(catalogo, A_LAS_10)


def test_el_cierre_programado_espera_a_que_la_cola_de_la_jornada_se_vacie(entorno, caplog):
    entorno.recibir("FV-1")
    en_cola = entorno.transacciones.guardar(resultado_en_cola(entorno.catalogo, "FV-2"))
    entorno.reloj.instante = CORTE_24
    caplog.set_level("INFO", logger="agente.reportes")

    assert entorno.cierre.revisar() is False  # espera: no es el intento
    entorno.reloj.instante = CORTE_24 + timedelta(minutes=5)
    assert entorno.cierre.revisar() is False
    assert entorno.cierres() == [] and entorno.alertas.listar() == []
    assert sum("esperando 1 factura(s) en clasificación" in r.message for r in caplog.records) == 1

    # La cola la termina (aprobada), y entonces se hace el único intento.
    entorno.transacciones.terminar_en_cola(en_cola, resultado_aprobado(entorno.catalogo, "FV-2"), {})
    entorno.reloj.instante = CORTE_24 + timedelta(minutes=6)
    assert entorno.cierre.revisar() is True
    (cierre,) = entorno.cierres()
    assert cierre.fecha_jornada == HOY
    assert entorno.cierre.revisar() is False  # un solo intento


def test_si_la_factura_sale_en_alerta_el_unico_intento_registra_la_jornada_sin_cierre(entorno):
    entorno.recibir("FV-1")
    en_cola = entorno.transacciones.guardar(resultado_en_cola(entorno.catalogo, "FV-2"))
    entorno.reloj.instante = CORTE_24
    assert entorno.cierre.revisar() is False
    entorno.transacciones.terminar_en_cola(en_cola, resultado_alerta_con_asiento(entorno.catalogo, "FV-2"), {})
    assert entorno.cierre.revisar() is True
    (alerta,) = entorno.alertas.listar()
    assert alerta.tipo is TipoNotificacion.JORNADA_SIN_CIERRE and alerta.datos["alertas_pendientes"] == 1
    assert entorno.cierres() == []
