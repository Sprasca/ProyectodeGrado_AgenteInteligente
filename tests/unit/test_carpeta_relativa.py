"""La carpeta vigilada se guarda relativa a RAIZ_CARPETAS_VIGILADAS: la misma base sirve en Docker y en desarrollo.

Dos "modos" con raíces distintas (una carpeta del equipo y la /facturas del contenedor) y la misma subcarpeta.
"""

import logging

import pytest
from autenticacion_pruebas import encabezados
from repositorio_carpeta_memoria import RepositorioCarpetaVigiladaMemoria

from agente.application import carpetas as casos
from agente.application.carpetas import LimitesCarpetas
from agente.config import get_settings
from agente.domain.enums import Rol
from agente.domain.errors import CarpetaInvalidaError


def _limites(raiz):
    """Una raíz con su entrada (y recibidos y no recibidos adentro) y la subcarpeta sede_norte/2026."""
    entrada = raiz / "entrada"
    for carpeta in (entrada / "recibidos", entrada / "no_recibidos", raiz / "sede_norte" / "2026"):
        carpeta.mkdir(parents=True, exist_ok=True)
    return LimitesCarpetas(raiz, entrada, (entrada / "recibidos", entrada / "no_recibidos"))


@pytest.fixture
def modos(tmp_path):
    """(desarrollo, docker): la carpeta de facturas vista desde Windows y desde el contenedor."""
    return _limites(tmp_path / "equipo" / "FacturasAgente"), _limites(tmp_path / "contenedor" / "facturas")


def test_la_carpeta_elegida_en_un_modo_es_la_misma_en_el_otro(modos):
    desarrollo, docker = modos
    repositorio = RepositorioCarpetaVigiladaMemoria()
    elegida = casos.cambiar_carpeta_vigilada(repositorio, "sede_norte/2026", desarrollo, usuario_id=2)
    assert repositorio.vigente().ruta == "sede_norte/2026"  # lo que se guarda: relativa a la raíz
    assert elegida.ruta == str((desarrollo.raiz / "sede_norte" / "2026").resolve())
    assert elegida.relativa == "sede_norte/2026"

    # El otro proceso (el vigilante del contenedor) la ubica con su propia raíz.
    assert casos.carpeta_a_vigilar(repositorio, docker) == (docker.raiz / "sede_norte" / "2026").resolve()
    en_docker = casos.carpeta_vigilada(repositorio, docker)
    assert en_docker.ruta == str((docker.raiz / "sede_norte" / "2026").resolve())
    assert (en_docker.relativa, en_docker.actualizado_por) == ("sede_norte/2026", 2)

    # Y al revés: elegida en Docker, la toma el modo de desarrollo.
    casos.cambiar_carpeta_vigilada(repositorio, "sede_norte", docker, usuario_id=3)
    assert casos.carpeta_a_vigilar(repositorio, desarrollo) == (desarrollo.raiz / "sede_norte").resolve()
    assert [c.relativa for c in casos.historial_carpetas(repositorio, desarrollo)] == ["sede_norte", "sede_norte/2026"]


def test_la_raiz_misma_se_guarda_vacia(modos):
    desarrollo, docker = modos
    repositorio = RepositorioCarpetaVigiladaMemoria()
    casos.cambiar_carpeta_vigilada(repositorio, ".", desarrollo, usuario_id=2)
    assert repositorio.vigente().ruta == ""
    assert casos.carpeta_a_vigilar(repositorio, docker) == docker.raiz.resolve()


def test_una_absoluta_guardada_antes_vale_si_queda_dentro_de_la_raiz(modos):
    desarrollo, _ = modos
    repositorio = RepositorioCarpetaVigiladaMemoria()
    repositorio.cambiar(str(desarrollo.raiz / "sede_norte"), usuario_id=2)  # como la guardaba la 0015
    assert casos.carpeta_a_vigilar(repositorio, desarrollo) == (desarrollo.raiz / "sede_norte").resolve()
    assert casos.carpeta_vigilada(repositorio, desarrollo).relativa == "sede_norte"


@pytest.mark.parametrize("guardada", ["C:/Users/contadora/FacturasAgente/sede_norte", "/facturas/sede_norte"])
def test_una_absoluta_de_otro_modo_se_ignora_con_un_aviso(modos, guardada, caplog):
    """
    Una de las dos es de otro sistema en cualquier equipo (C:/... en Linux, /facturas en Windows); la otra es
    absoluta pero queda fuera de la raíz. En los dos casos: ERROR y DIRECTORIO_ENTRADA, como antes.
    """
    desarrollo, _ = modos
    repositorio = RepositorioCarpetaVigiladaMemoria()
    repositorio.cambiar(guardada, usuario_id=2)
    with caplog.at_level(logging.ERROR, logger="agente.recepcion"):
        assert casos.carpeta_a_vigilar(repositorio, desarrollo) == desarrollo.predeterminada
    assert "no se puede usar" in caplog.text
    mostrada = casos.carpeta_vigilada(repositorio, desarrollo)  # la pantalla muestra lo que de verdad se vigila
    assert mostrada.ruta == str(desarrollo.predeterminada.resolve()) and mostrada.actualizado_por is None
    (en_historial,) = casos.historial_carpetas(repositorio, desarrollo)
    assert (en_historial.ruta, en_historial.relativa) == (guardada, None)


@pytest.mark.parametrize("guardada", ["C:\\Users\\contadora\\Facturas", "C:/Users/contadora/Facturas", "/facturas/x"])
def test_una_ruta_de_otro_sistema_no_se_pega_a_la_raiz(modos, guardada):
    """Antes, C:/... dentro de Linux se tomaba como relativa: /facturas/C:/... (que no existe nunca)."""
    desarrollo, _ = modos
    with pytest.raises(CarpetaInvalidaError):
        casos.ubicar(guardada, desarrollo)


@pytest.fixture
def raiz_api(tmp_path, monkeypatch):
    raiz = tmp_path / "facturas"
    _limites(raiz)
    monkeypatch.setenv("RAIZ_CARPETAS_VIGILADAS", str(raiz))
    monkeypatch.setenv("DIRECTORIO_ENTRADA", str(raiz / "entrada"))
    monkeypatch.setenv("DIRECTORIO_RECIBIDOS", str(raiz / "entrada" / "recibidos"))
    monkeypatch.setenv("DIRECTORIO_NO_RECIBIDOS", str(raiz / "entrada" / "no_recibidos"))
    get_settings.cache_clear()
    yield raiz.resolve()
    get_settings.cache_clear()


def test_api_guarda_relativa_y_responde_las_dos(entorno_api, raiz_api):
    cliente = entorno_api.cliente
    r = cliente.put("/recepcion/carpeta", json={"ruta": "sede_norte/2026"}, headers=encabezados(Rol.AUXILIAR))
    assert r.status_code == 200
    assert r.json()["ruta"] == str(raiz_api / "sede_norte" / "2026") and r.json()["relativa"] == "sede_norte/2026"
    assert entorno_api.carpetas.vigente().ruta == "sede_norte/2026"
    consulta = cliente.get("/recepcion/carpeta", headers=encabezados(Rol.CONTADOR)).json()
    assert consulta["relativa"] == "sede_norte/2026" and consulta["raiz"] == str(raiz_api)
    (historial,) = cliente.get("/recepcion/carpeta/historial", headers=encabezados(Rol.CONTADOR)).json()
    assert historial["relativa"] == "sede_norte/2026"
