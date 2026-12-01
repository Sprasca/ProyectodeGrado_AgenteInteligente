"""VIGILANTE_SONDEO: el observador por sondeo de watchdog, para Docker Desktop en Windows."""

import threading
import time
import uuid

import pytest
from fabricas import xml_factura
from watchdog.observers import Observer
from watchdog.observers.polling import PollingObserver

from agente.application.recepcion import ConfiguracionRecepcion, ReceptorFacturas
from agente.config import get_settings
from agente.interfaces.vigilante import proceso
from agente.interfaces.vigilante.vigilante import VigilanteEntrada, observador_segun


@pytest.fixture
def configurar(monkeypatch):
    def configurar(**variables):
        for nombre, valor in variables.items():
            monkeypatch.setenv(nombre, valor)
        get_settings.cache_clear()
        return get_settings()

    yield configurar
    get_settings.cache_clear()


def test_por_defecto_usa_los_eventos_del_sistema_de_archivos(configurar, monkeypatch):
    monkeypatch.delenv("VIGILANTE_SONDEO", raising=False)
    monkeypatch.delenv("VIGILANTE_SONDEO_SEGUNDOS", raising=False)
    settings = configurar()
    assert (settings.vigilante_sondeo, settings.vigilante_sondeo_segundos) == (False, 2)
    assert observador_segun(settings) is Observer


def test_con_sondeo_usa_el_observador_por_sondeo_con_su_intervalo(configurar):
    observador = observador_segun(configurar(VIGILANTE_SONDEO="true", VIGILANTE_SONDEO_SEGUNDOS="0.5"))()
    assert isinstance(observador, PollingObserver)
    assert observador.timeout == 0.5


@pytest.mark.parametrize(
    ("variable", "valor"),
    [("VIGILANTE_SONDEO", "quizas"), ("VIGILANTE_SONDEO_SEGUNDOS", "0"), ("VIGILANTE_SONDEO_SEGUNDOS", "x")],
)
def test_valores_invalidos(configurar, variable, valor):
    with pytest.raises(ValueError, match=variable):
        configurar(**{variable: valor})


class Procesador:
    def __init__(self) -> None:
        self.nombres: list[str] = []

    def __call__(self, contenido, nombre, tipo):
        self.nombres.append(nombre)
        return uuid.uuid4()


def test_el_sondeo_real_detecta_un_archivo_nuevo_sin_la_revision_periodica(tmp_path, configurar):
    entrada = tmp_path / "entrada"
    entrada.mkdir()
    configuracion = ConfiguracionRecepcion(
        entrada, entrada / "recibidos", entrada / "no_recibidos", 1024 * 1024, espera_estabilidad=0.2
    )
    procesador = Procesador()
    settings = configurar(VIGILANTE_SONDEO="true", VIGILANTE_SONDEO_SEGUNDOS="0.3")
    vigilante = VigilanteEntrada(
        ReceptorFacturas(configuracion, procesador), intervalo=60, crear_observador=observador_segun(settings)
    )
    detener = threading.Event()
    hilo = threading.Thread(target=vigilante.ejecutar, args=(detener,), daemon=True)
    hilo.start()
    try:
        time.sleep(0.6)  # que el observador tome la primera foto de la carpeta
        (entrada / "nueva.xml").write_bytes(xml_factura("FV-SONDEO"))
        limite = time.monotonic() + 15
        while not (configuracion.recibidos / "nueva.xml").exists() and time.monotonic() < limite:
            time.sleep(0.1)
    finally:
        detener.set()
        hilo.join(timeout=20)
    assert procesador.nombres == ["nueva.xml"]


def test_el_proceso_del_vigilante_usa_el_observador_de_la_configuracion(configurar, monkeypatch):
    configurar(VIGILANTE_SONDEO="true", VIGILANTE_SONDEO_SEGUNDOS="4")
    creados = []

    class VigilanteFalso:
        def __init__(self, receptor, **opciones):
            creados.append(opciones["crear_observador"])

        def revisar(self):
            pass

        def atender_cola(self):
            return 0

    monkeypatch.setattr(proceso, "VigilanteEntrada", VigilanteFalso)
    monkeypatch.setattr(proceso, "construir_receptor", lambda usar_nlp: object())
    monkeypatch.setattr(proceso, "carpeta_a_vigilar_por_defecto", lambda: None)
    assert proceso.main(["--una-vez", "--sin-nlp"]) == 0
    (crear,) = creados
    observador = crear()
    assert isinstance(observador, PollingObserver) and observador.timeout == 4
