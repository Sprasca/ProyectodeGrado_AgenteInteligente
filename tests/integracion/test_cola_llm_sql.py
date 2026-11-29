"""Cola del LLM en PostgreSQL (RF03), sobre una base temporal sembrada (bd_sembrada): nunca toca la base de quien
ejecuta las pruebas. Embeddings y LLM falsos."""

import threading
import time
from decimal import Decimal

import pytest
from autenticacion_pruebas import CONTRASENA
from contrato_cola_llm import ContratoColaLLM, GroqFalso
from fabricas import factura
from sqlalchemy import func, select

import agente.application.clasificar_con_nlp as nlp
from agente.application.cola_llm import TrabajadorColaLLM, atender_item
from agente.config import get_settings
from agente.domain.cola_llm import PoliticaCola
from agente.domain.enums import EstadoTransaccion, Rol, TipoEvento
from agente.domain.puc import CatalogoPUC
from agente.infrastructure.db.cola_llm import ColaLLMSQL
from agente.infrastructure.db.models import ColaLLMModel, NotificacionModel
from agente.infrastructure.db.notificaciones import RepositorioNotificacionesSQL
from agente.infrastructure.db.transacciones import RepositorioSQL
from agente.infrastructure.db.usuarios import RepositorioUsuariosSQL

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


# --- Contrato y concurrencia ----------------------------------------------------------------------------------


@pytest.fixture
def catalogo(catalogo_bd):
    return catalogo_bd


@pytest.fixture
def transacciones(bd_sembrada, catalogo_bd):
    return RepositorioSQL(bd_sembrada, catalogo_bd)


@pytest.fixture
def cola(bd_sembrada):
    return ColaLLMSQL(bd_sembrada)


@pytest.fixture
def notificaciones(bd_sembrada):
    return RepositorioNotificacionesSQL(bd_sembrada)


@pytest.fixture
def usuarios(bd_sembrada):
    repo = RepositorioUsuariosSQL(bd_sembrada)
    return {
        "contador": repo.crear("contadora", "Contadora", CONTRASENA, Rol.CONTADOR).id,
        "auxiliar": repo.crear("auxiliar", "Auxiliar", CONTRASENA, Rol.AUXILIAR).id,
        "admin": repo.crear("admin", "Admin", CONTRASENA, Rol.ADMIN).id,
    }


class TestColaLLMSQL(ContratoColaLLM):
    def test_dos_trabajadores_nunca_procesan_la_misma_factura_y_respetan_el_orden(self, bd_sembrada):
        ids = [self.encolar() for _ in range(6)]
        procesadas, candado = [], threading.Lock()
        groq = GroqFalso(self.catalogo, "4145")

        def atender(item, ahora):
            with candado:
                procesadas.append(item.transaccion_id)
            time.sleep(0.05)  # Groq "tarda": el otro trabajador intenta tomar la cola mientras tanto
            return atender_item(item, ahora, PoliticaCola(), clasificar=groq, al_rechazar_clave=lambda: None)

        trabajadores = [
            TrabajadorColaLLM(ColaLLMSQL(bd_sembrada), PoliticaCola(), atender, reloj=lambda: self.ahora)
            for _ in range(2)
        ]

        def correr(trabajador):
            for _ in range(200):
                if not trabajador.cola.pendientes():
                    return
                if not trabajador.paso().atendida:
                    time.sleep(0.01)

        hilos = [threading.Thread(target=correr, args=(t,)) for t in trabajadores]
        for hilo in hilos:
            hilo.start()
        for hilo in hilos:
            hilo.join(timeout=60)
        assert procesadas == ids  # cada una una sola vez, en orden de llegada
        assert all(self.estado(i) is EstadoTransaccion.EN_ALERTA for i in ids)
        for i in ids:
            assert [e.tipo for e in self.repo.eventos(i)].count(TipoEvento.CLASIFICADA) == 1


@pytest.fixture
def fijar_llegada(bd_sembrada):
    def fijar(id_, instante):
        with bd_sembrada() as sesion, sesion.begin():
            fila = sesion.get(ColaLLMModel, id_)
            fila.encolada_en = fila.proximo_intento_en = instante

    return fijar
