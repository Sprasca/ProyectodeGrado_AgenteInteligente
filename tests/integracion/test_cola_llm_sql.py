"""Cola del LLM en PostgreSQL (RF03), sobre una base temporal sembrada (bd_sembrada): nunca toca la base de quien
ejecuta las pruebas. Embeddings y LLM falsos."""

from decimal import Decimal

import pytest
from fabricas import factura
from sqlalchemy import func, select

import agente.application.clasificar_con_nlp as nlp
from agente.config import get_settings
from agente.domain.enums import EstadoTransaccion, TipoEvento
from agente.domain.puc import CatalogoPUC
from agente.infrastructure.db.models import ColaLLMModel, NotificacionModel
from agente.infrastructure.db.transacciones import RepositorioSQL

pytestmark = pytest.mark.integracion

SIN_REGLA = "Servicio de grúa para vehículos varados"


@pytest.fixture
def catalogo_bd():
    return CatalogoPUC.desde_csv(get_settings().directorio_puc)


def _en_cola(catalogo, numero):
    f = factura(numero, (SIN_REGLA,))
    resultado = nlp.clasificar_hibrido(f, catalogo, Decimal("0.80"), diferir_llm=True)
    assert resultado.estado is EstadoTransaccion.EN_COLA_LLM
    return resultado


def test_guardar_en_cola_crea_la_fila_sin_clasificada_ni_notificacion(bd_sembrada, catalogo_bd):
    repo = RepositorioSQL(bd_sembrada, catalogo_bd)
    id_ = repo.guardar(_en_cola(catalogo_bd, "FV-COLA-SQL-1"))
    assert repo.obtener(id_).estado is EstadoTransaccion.EN_COLA_LLM
    assert [e.tipo for e in repo.eventos(id_)] == [TipoEvento.RECIBIDA]
    with bd_sembrada() as sesion:
        fila = sesion.get(ColaLLMModel, id_)
        assert fila is not None and fila.intentos == 0 and fila.proximo_intento_en == fila.encolada_en
        assert sesion.scalar(select(func.count()).select_from(NotificacionModel)) == 0
