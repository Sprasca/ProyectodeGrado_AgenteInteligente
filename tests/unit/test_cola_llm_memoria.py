"""Contrato de la cola del LLM sobre la implementación en memoria, y lo que no depende de la base."""

from datetime import UTC, datetime

import pytest
from cola_llm_memoria import ColaLLMMemoria
from contrato_cola_llm import ContratoColaLLM, GroqFalso
from repositorio_memoria import RepositorioMemoria
from repositorio_notificaciones_memoria import RepositorioNotificacionesMemoria

from agente.application import cola_llm
from agente.config import get_settings
from agente.domain.cola_llm import ItemCola, PoliticaCola, Reintentar, espera_creciente
from agente.domain.enums import Rol, TipoDocumento
from agente.domain.usuarios import Usuario
from agente.infrastructure.llm.groq_cliente import ClaveGroqInvalida

USUARIOS = [
    Usuario(1, "contadora", "Contadora", Rol.CONTADOR),
    Usuario(2, "auxiliar", "Auxiliar", Rol.AUXILIAR),
    Usuario(3, "admin", "Admin", Rol.ADMIN),
]


@pytest.fixture
def notificaciones():
    return RepositorioNotificacionesMemoria(lambda: USUARIOS)


@pytest.fixture
def usuarios():
    return {"contador": 1, "auxiliar": 2, "admin": 3}


@pytest.fixture
def transacciones(catalogo, notificaciones):
    return RepositorioMemoria(catalogo, notificaciones=notificaciones)


@pytest.fixture
def cola(transacciones):
    return ColaLLMMemoria(transacciones)


class TestColaLLMMemoria(ContratoColaLLM):
    def test_si_otro_trabajador_tiene_el_candado_esta_vuelta_no_hace_nada(self):
        self.encolar()
        self.cola.ocupada = True
        groq = GroqFalso(self.catalogo, "4145")
        paso = self.trabajador(groq).paso()
        assert not paso.atendida and groq.llamadas == 0 and self.cola.pendientes() == 1


def test_espera_creciente():
    assert [espera_creciente(i) for i in range(1, 9)] == [2, 4, 8, 16, 32, 60, 60, 60]


def test_con_401_se_vuelve_a_leer_la_configuracion(monkeypatch):
    leidas = []
    item = ItemCola(None, "FV-1", datetime.now(UTC), 0, datetime.now(UTC), None, b"", TipoDocumento.XML)

    def rechaza(_item):
        raise ClaveGroqInvalida("401")

    desenlace = cola_llm.atender_item(
        item, datetime.now(UTC), PoliticaCola(), clasificar=rechaza, al_rechazar_clave=lambda: leidas.append(1)
    )
    assert isinstance(desenlace, Reintentar) and not desenlace.cuenta_como_intento and leidas == [1]
    assert cola_llm.atender_item.__defaults__[-1] == get_settings.cache_clear  # por defecto, relee el .env


def test_sin_trabajador_configurado_no_se_inicia(monkeypatch):
    monkeypatch.setattr(get_settings(), "cola_llm_trabajador", False)
    assert cola_llm.iniciar_trabajador(get_settings()) is None


@pytest.fixture
def fijar_llegada(transacciones):
    def fijar(id_, instante):
        fila = transacciones.cola[id_]
        fila.encolada_en = fila.proximo_intento_en = instante

    return fijar
