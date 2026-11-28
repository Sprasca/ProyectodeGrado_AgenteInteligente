"""Tiempo de la clasificación (menos de 3 s, p. 32 del manual): total, LLM y embeddings; WARNING si se pasa."""

import logging
import time
from decimal import Decimal

from autenticacion_pruebas import encabezados
from embeddings_falsos import EmbeddingsFalsos
from fabricas import factura, xml_factura
from repositorio_memoria import RepositorioMemoria

import agente.application.clasificar_con_nlp as modulo
import agente.application.registrar_documento as registrar
from agente.domain.enums import Rol, TipoDocumento, TipoEvento
from agente.infrastructure.conocimiento.memoria import BaseConocimientoMemoria
from agente.infrastructure.llm.groq_cliente import RespuestaLLM, SugerenciaCuenta


def _contexto_lento(catalogo, segundos=0.05):
    def llm(consultas):
        time.sleep(segundos)
        sugerencia = SugerenciaCuenta(cuenta="4145", confianza=0.9)
        return RespuestaLLM("llm/falso", {c.id_linea: sugerencia for c in consultas})

    base = BaseConocimientoMemoria(catalogo, {}, EmbeddingsFalsos())
    return modulo.ContextoNLP(EmbeddingsFalsos(), base, llm, k=len(catalogo.cuentas), similitud_minima=0.0)


def test_mide_el_total_el_llm_y_los_embeddings(catalogo):
    f = factura(descripciones=("Servicio de grúa para vehículos varados",))
    r = modulo.clasificar_hibrido(f, catalogo, Decimal("0.80"), contexto=_contexto_lento(catalogo))
    assert r.tiempos.llm_ms >= 40
    assert r.tiempos.embeddings_ms >= 0
    assert r.tiempos.total_ms >= r.tiempos.llm_ms + r.tiempos.embeddings_ms - 1


def test_sin_lineas_para_el_llm_solo_hay_tiempo_total(catalogo):
    r = modulo.clasificar_hibrido(factura(), catalogo, Decimal("0.80"))
    assert (r.tiempos.llm_ms, r.tiempos.embeddings_ms) == (0, 0) and r.tiempos.total_ms >= 0


def test_clasificar_documento_incluye_la_lectura_y_avisa_si_supera_el_limite(catalogo, monkeypatch, caplog):
    monkeypatch.setattr(registrar, "LIMITE_MS", -1)  # cualquier tiempo lo supera
    with caplog.at_level(logging.WARNING, logger="agente.clasificacion"):
        r = registrar.clasificar_documento(xml_factura("FV-TIEMPO"), TipoDocumento.XML, catalogo, usar_nlp=False)
    assert r.tiempos.total_ms >= 0
    assert "La clasificación de la factura FV-TIEMPO tardó" in caplog.text and "supera los -1 ms" in caplog.text


def test_dentro_del_limite_no_hay_aviso(catalogo, caplog):
    with caplog.at_level(logging.WARNING, logger="agente.clasificacion"):
        registrar.clasificar_documento(xml_factura("FV-RAPIDA"), TipoDocumento.XML, catalogo, usar_nlp=False)
    assert "tardó" not in caplog.text


def test_los_tiempos_se_guardan_con_la_transaccion_y_en_el_evento(catalogo):
    f = factura(descripciones=("Servicio de grúa para vehículos varados",))
    r = modulo.clasificar_hibrido(f, catalogo, Decimal("0.80"), contexto=_contexto_lento(catalogo))
    transacciones = RepositorioMemoria(catalogo)
    guardada = transacciones.obtener(transacciones.guardar(r))
    assert (guardada.duracion_clasificacion_ms, guardada.duracion_llm_ms, guardada.duracion_embeddings_ms) == (
        r.tiempos.total_ms,
        r.tiempos.llm_ms,
        r.tiempos.embeddings_ms,
    )
    clasificada = next(e for e in transacciones.eventos(guardada.id) if e.tipo is TipoEvento.CLASIFICADA)
    assert clasificada.despues["tiempos"]["llm_ms"] == r.tiempos.llm_ms


def test_get_transaccion_muestra_los_tiempos(entorno_api):
    r = entorno_api.cliente.post(
        "/facturas/clasificar",
        files={"archivo": ("f.xml", xml_factura("FV-TIEMPO-API"), "application/xml")},
        params={"usar_nlp": "false", "guardar": "true"},
        headers=encabezados(Rol.AUXILIAR),
    )
    assert r.status_code == 200, r.text
    id_ = r.json()["id"]
    transaccion = entorno_api.cliente.get(f"/transacciones/{id_}", headers=encabezados(Rol.CONTADOR)).json()
    assert transaccion["duracion_clasificacion_ms"] >= 0
    assert (transaccion["duracion_llm_ms"], transaccion["duracion_embeddings_ms"]) == (0, 0)
