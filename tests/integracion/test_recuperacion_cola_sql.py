"""Capacidad de recuperación (sección 2.3.2): la cola del LLM vive en la base, así que un trabajador nuevo (el
vigilante reiniciado) retoma las facturas pendientes donde quedaron, sin repetir las ya atendidas."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from contrato_cola_llm import GroqFalso
from fabricas import xml_factura

import agente.application.clasificar_con_nlp as nlp
from agente.application.cola_llm import TrabajadorColaLLM, atender_item
from agente.domain.cola_llm import PoliticaCola
from agente.domain.documento import DocumentoOriginal
from agente.domain.enums import EstadoTransaccion, TipoDocumento, TipoEvento
from agente.infrastructure.db.cola_llm import ColaLLMSQL
from agente.infrastructure.db.transacciones import RepositorioSQL
from agente.infrastructure.dian.documentos import leer_documento

pytestmark = pytest.mark.integracion

SIN_REGLA = "Servicio de grúa para vehículos varados"


def _trabajador(fabrica, groq, reloj):
    politica = PoliticaCola()

    def atender(item, ahora):
        return atender_item(item, ahora, politica, clasificar=groq, al_rechazar_clave=lambda: None)

    return TrabajadorColaLLM(ColaLLMSQL(fabrica), politica, atender, reloj=reloj)


def test_un_trabajador_nuevo_retoma_la_cola_donde_quedo(bd_sembrada, catalogo):
    repo = RepositorioSQL(bd_sembrada, catalogo)
    ids = []
    for i in range(3):
        contenido = xml_factura(f"FV-RECUPERA-{i}", descripcion=SIN_REGLA)
        f = leer_documento(contenido, TipoDocumento.XML)
        resultado = nlp.clasificar_hibrido(f, catalogo, Decimal("0.80"), diferir_llm=True)
        assert resultado.estado is EstadoTransaccion.EN_COLA_LLM
        documento = DocumentoOriginal.recibido(f"FV-RECUPERA-{i}.xml", TipoDocumento.XML, contenido)
        ids.append(repo.guardar(resultado, documento=documento))
    ahora = datetime.now(UTC) + timedelta(seconds=1)
    groq = GroqFalso(catalogo, "4145")

    antes_del_fallo = _trabajador(bd_sembrada, groq, lambda: ahora)
    assert antes_del_fallo.paso().atendida  # atiende la primera y el proceso "se cae"
    del antes_del_fallo

    reiniciado = _trabajador(bd_sembrada, groq, lambda: ahora)
    assert reiniciado.cola.pendientes() == 2
    while reiniciado.paso().atendida:
        pass
    assert reiniciado.cola.pendientes() == 0
    for id_ in ids:
        assert repo.obtener(id_).estado is EstadoTransaccion.EN_ALERTA
        assert [e.tipo for e in repo.eventos(id_)].count(TipoEvento.CLASIFICADA) == 1  # ninguna desde cero
