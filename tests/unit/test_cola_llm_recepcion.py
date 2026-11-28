"""Recepción con la cola del LLM (RF03): las reglas se aplican de inmediato; si alguna línea necesita al LLM, la
factura queda EN_COLA_LLM sin consultar a Groq, sin notificación y sin evento CLASIFICADA."""

from decimal import Decimal

import pytest
from autenticacion_pruebas import USUARIOS, encabezados
from fabricas import factura, xml_factura

import agente.application.clasificar_con_nlp as modulo
from agente.domain.enums import EstadoLinea, EstadoTransaccion, Rol, TipoEvento
from agente.domain.errors import TransicionInvalidaError
from agente.domain.transacciones import validar_aprobacion, validar_correccion, validar_rechazo

SIN_REGLA = "Servicio de grúa para vehículos varados"
AMBIGUA = "Alquiler de transporte"


@pytest.fixture
def llamadas_al_llm(monkeypatch):
    """Cuenta las veces que se consulta el contexto del LLM (no debe consultarse al encolar)."""
    llamadas = []
    original = modulo.contexto_por_defecto

    def espia():
        llamadas.append(1)
        return original()

    monkeypatch.setattr(modulo, "contexto_por_defecto", espia)
    return llamadas


def _diferido(catalogo, descripciones, usar_nlp=True):
    f = factura(descripciones=descripciones)
    return modulo.clasificar_hibrido(f, catalogo, Decimal("0.80"), usar_nlp=usar_nlp, diferir_llm=True)


def test_una_linea_sin_regla_deja_la_factura_en_cola_sin_consultar_al_llm(catalogo, llamadas_al_llm):
    r = _diferido(catalogo, (SIN_REGLA, "Venta de mercancía"))
    assert r.estado is EstadoTransaccion.EN_COLA_LLM and r.asiento is None and r.motivos_alerta == ()
    assert [linea.estado for linea in r.lineas] == [EstadoLinea.SIN_REGLA, EstadoLinea.CLASIFICADA]  # reglas ya
    assert llamadas_al_llm == []
    assert r.tiempos is not None and r.tiempos.llm_ms == 0


@pytest.mark.parametrize(
    ("descripciones", "usar_nlp"),
    [(("Venta de mercancía",), True), ((AMBIGUA,), True), ((SIN_REGLA,), False)],
    ids=["todas-con-regla", "solo-ambigua", "sin-nlp"],
)
def test_sin_lineas_para_el_llm_no_hay_cola(catalogo, descripciones, usar_nlp):
    assert _diferido(catalogo, descripciones, usar_nlp).estado is not EstadoTransaccion.EN_COLA_LLM


def test_en_cola_no_se_aprueba_corrige_ni_rechaza(catalogo):
    with pytest.raises(TransicionInvalidaError):
        validar_aprobacion(EstadoTransaccion.EN_COLA_LLM, False)
    with pytest.raises(TransicionInvalidaError):
        validar_rechazo(EstadoTransaccion.EN_COLA_LLM)
    with pytest.raises(TransicionInvalidaError):
        validar_correccion(EstadoTransaccion.EN_COLA_LLM, [], catalogo)


def _subir(cliente, contenido, **params):
    return cliente.post(
        "/facturas/clasificar",
        files={"archivo": ("factura.xml", contenido, "application/octet-stream")},
        params=params,
        headers=encabezados(Rol.AUXILIAR),
    )


def test_la_api_responde_en_cola_con_el_id_sin_notificar(entorno_api, llamadas_al_llm):
    r = _subir(entorno_api.cliente, xml_factura("FV-COLA-1", descripcion=SIN_REGLA))
    assert r.status_code == 200, r.text
    cuerpo = r.json()
    assert cuerpo["estado"] == "EN_COLA_LLM" and cuerpo["id"]
    assert llamadas_al_llm == []  # no esperó a Groq
    transacciones = entorno_api.transacciones
    (id_,) = transacciones.cola
    assert str(id_) == cuerpo["id"] and transacciones.obtener(id_).estado is EstadoTransaccion.EN_COLA_LLM
    assert [e.tipo for e in transacciones.eventos(id_)] == [TipoEvento.RECIBIDA]  # CLASIFICADA, al salir
    for rol in (Rol.CONTADOR, Rol.AUXILIAR, Rol.ADMIN):
        assert entorno_api.notificaciones.listar(USUARIOS[rol].id) == []


def test_sin_guardar_la_consulta_al_llm_es_sincrona(entorno_api, llamadas_al_llm):
    r = _subir(entorno_api.cliente, xml_factura("FV-COLA-2", descripcion=SIN_REGLA), guardar=False)
    assert r.status_code == 200 and r.json()["estado"] == "EN_ALERTA"  # el LLM falso de las pruebas falla
    assert llamadas_al_llm == [1] and entorno_api.transacciones.cola == {}


def test_una_factura_en_cola_responde_409_al_aprobarla(entorno_api):
    id_ = _subir(entorno_api.cliente, xml_factura("FV-COLA-3", descripcion=SIN_REGLA)).json()["id"]
    r = entorno_api.cliente.post(f"/transacciones/{id_}/aprobar", headers=encabezados(Rol.CONTADOR))
    assert r.status_code == 409
