"""Evidencia de la clasificación inteligente (RF05 paso 4, RF08): en detalle_lineas, en el evento CLASIFICADA,
en GET /transacciones/{id} y, resumida, en la notificación de la transacción en alerta."""

from decimal import Decimal

import pytest
from autenticacion_pruebas import encabezados
from embeddings_falsos import EmbeddingsFalsos
from fabricas import factura
from repositorio_memoria import RepositorioMemoria
from repositorio_notificaciones_memoria import RepositorioNotificacionesMemoria

import agente.application.clasificar_con_nlp as modulo
from agente.domain.enums import EstadoTransaccion, Rol, TipoEvento, TipoNotificacion
from agente.domain.usuarios import Usuario
from agente.infrastructure.conocimiento.memoria import BaseConocimientoMemoria
from agente.infrastructure.llm.groq_cliente import RespuestaLLM, SugerenciaCuenta

CONTADOR = Usuario(1, "contadora", "Contadora", Rol.CONTADOR)
DESCRIPCION = "Servicio de grúa para vehículos varados"


def _resultado(catalogo, confianza=0.5):
    def llm(consultas):
        sugerencia = SugerenciaCuenta(cuenta="4145", confianza=confianza, justificacion="es un servicio de transporte")
        return RespuestaLLM("llm/falso", {c.id_linea: sugerencia for c in consultas})

    base = BaseConocimientoMemoria(catalogo, {}, EmbeddingsFalsos())
    contexto = modulo.ContextoNLP(EmbeddingsFalsos(), base, llm, k=len(catalogo.cuentas), similitud_minima=0.0)
    f = factura(descripciones=(DESCRIPCION,))
    return modulo.clasificar_hibrido(f, catalogo, Decimal("0.80"), contexto=contexto)


@pytest.fixture
def guardada(catalogo):
    notificaciones = RepositorioNotificacionesMemoria(lambda: [CONTADOR])
    transacciones = RepositorioMemoria(catalogo, notificaciones=notificaciones)
    resultado = _resultado(catalogo)
    assert resultado.estado is EstadoTransaccion.EN_ALERTA  # confianza 0,5 < 0,80
    return transacciones, notificaciones, transacciones.guardar(resultado)


def test_la_evidencia_queda_en_el_detalle_de_la_linea(guardada):
    transacciones, _, id_ = guardada
    (linea,) = transacciones.obtener(id_).detalle_lineas
    assert (linea["estado"], linea["cuenta_ingreso"], linea["confianza"]) == ("CLASIFICADA_LLM", "4145", "0.500")
    evidencia = linea["evidencia"]
    assert evidencia["llm"]["justificacion"] == "es un servicio de transporte"
    assert evidencia["modelo_llm"] == "llm/falso" and evidencia["fragmentos"]
    assert {"cuenta", "similitud", "texto"} <= set(evidencia["fragmentos"][0])


def test_la_evidencia_queda_en_el_evento_clasificada(guardada):
    transacciones, _, id_ = guardada
    clasificada = next(e for e in transacciones.eventos(id_) if e.tipo is TipoEvento.CLASIFICADA)
    (evidencia,) = clasificada.despues["evidencia"]
    assert evidencia["id_linea"] == "1" and evidencia["llm"]["cuenta"] == "4145"


def test_la_notificacion_de_alerta_resume_la_evidencia(guardada):
    _, notificaciones, id_ = guardada
    (notificacion,) = notificaciones.listar(CONTADOR.id)
    assert notificacion.tipo is TipoNotificacion.TRANSACCION_EN_ALERTA and notificacion.transaccion_id == id_
    (resumen,) = notificacion.datos["evidencia"]
    assert (resumen["id_linea"], resumen["cuenta_sugerida"], resumen["confianza"]) == ("1", "4145", "0.500")
    assert resumen["justificacion"] == "es un servicio de transporte" and resumen["cuentas_consultadas"]
    assert "Sugerencia del agente: línea 1 → 4145" in notificacion.mensaje


def test_una_linea_de_regla_no_lleva_evidencia_del_llm(catalogo):
    transacciones = RepositorioMemoria(catalogo)
    id_ = transacciones.guardar(modulo.clasificar_hibrido(factura(), catalogo, Decimal("0.80"), usar_nlp=False))
    (linea,) = transacciones.obtener(id_).detalle_lineas
    assert (linea["confianza"], linea["evidencia"]) == ("1", None)


def test_get_transaccion_muestra_la_evidencia(entorno_api, catalogo):
    id_ = entorno_api.transacciones.guardar(_resultado(catalogo))
    r = entorno_api.cliente.get(f"/transacciones/{id_}", headers=encabezados(Rol.CONTADOR))
    (linea,) = r.json()["detalle_lineas"]
    assert linea["evidencia"]["llm"]["cuenta"] == "4145" and linea["evidencia"]["fragmentos"]
