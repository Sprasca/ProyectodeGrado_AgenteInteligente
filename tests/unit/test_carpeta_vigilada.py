"""La carpeta que vigila la recepción automática: la elige el auxiliar (web y API) dentro de RAIZ_CARPETAS_VIGILADAS
y el vigilante pasa a ella en su próxima revisión, sin reiniciarse."""

import logging
import uuid

import pytest
from autenticacion_pruebas import USUARIOS, encabezados
from repositorio_carpeta_memoria import RepositorioCarpetaVigiladaMemoria
from web_pruebas import htmx, sesion_web

from agente.application import carpetas as casos
from agente.application.carpetas import LimitesCarpetas
from agente.application.recepcion import ConfiguracionRecepcion, ReceptorFacturas
from agente.config import get_settings
from agente.domain.enums import Rol, TipoNotificacion
from agente.domain.errors import CarpetaInvalidaError
from agente.domain.notificaciones import clave_directorio
from agente.interfaces.vigilante.vigilante import VigilanteEntrada

C, A, ADM = Rol.CONTADOR, Rol.AUXILIAR, Rol.ADMIN


@pytest.fixture
def raiz(tmp_path, monkeypatch):
    """
    raiz/ (RAIZ_CARPETAS_VIGILADAS) con entrada/ (DIRECTORIO_ENTRADA, y adentro recibidos/ y no_recibidos/),
    proveedor/, proveedor/2026/ y .oculta/. Afuera de la raíz, otra/.
    """
    raiz = tmp_path / "raiz"
    entrada = raiz / "entrada"
    for carpeta in (entrada / "recibidos", entrada / "no_recibidos", raiz / "proveedor" / "2026", raiz / ".oculta"):
        carpeta.mkdir(parents=True)
    (tmp_path / "otra").mkdir()
    (raiz / "un-archivo.xml").write_text("<x/>")
    monkeypatch.setenv("RAIZ_CARPETAS_VIGILADAS", str(raiz))
    monkeypatch.setenv("DIRECTORIO_ENTRADA", str(entrada))
    monkeypatch.setenv("DIRECTORIO_RECIBIDOS", str(entrada / "recibidos"))
    monkeypatch.setenv("DIRECTORIO_NO_RECIBIDOS", str(entrada / "no_recibidos"))
    get_settings.cache_clear()
    yield raiz.resolve()
    get_settings.cache_clear()


@pytest.fixture
def limites(raiz):
    return LimitesCarpetas.desde_settings(get_settings())


# --- qué carpetas se pueden vigilar ---------------------------------------------------------------------------


def test_la_raiz_por_defecto_es_directorio_entrada(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)  # sin el .env de quien corre las pruebas (puede fijar RAIZ_CARPETAS_VIGILADAS)
    monkeypatch.delenv("RAIZ_CARPETAS_VIGILADAS", raising=False)
    monkeypatch.setenv("DIRECTORIO_ENTRADA", str(tmp_path))
    get_settings.cache_clear()
    try:
        assert get_settings().raiz_carpetas_vigiladas == tmp_path
    finally:
        get_settings.cache_clear()


@pytest.mark.parametrize("ruta", ["proveedor", "proveedor/2026", "proveedor\\2026", "entrada", "."])
def test_carpetas_dentro_de_la_raiz(limites, raiz, ruta):
    assert casos.carpeta_vigilable(ruta, limites) == (raiz / ruta.replace("\\", "/")).resolve()


def test_tambien_absoluta_dentro_de_la_raiz(limites, raiz):
    assert casos.carpeta_vigilable(str(raiz / "proveedor"), limites) == raiz / "proveedor"


@pytest.mark.parametrize(
    ("ruta", "mensaje"),
    [
        ("", "Elija la carpeta"),
        ("   ", "Elija la carpeta"),
        ("../otra", "fuera de la raíz permitida"),
        ("proveedor/../../otra", "fuera de la raíz permitida"),
        ("entrada/recibidos", "deja los archivos procesados"),
        ("entrada/no_recibidos", "deja los archivos procesados"),
        ("no-existe", "no existe"),
        ("un-archivo.xml", "no es una carpeta"),
    ],
)
def test_carpetas_que_no_se_pueden_vigilar(limites, ruta, mensaje):
    with pytest.raises(CarpetaInvalidaError) as error:
        casos.carpeta_vigilable(ruta, limites)
    assert mensaje in error.value.errores[0]


def test_absoluta_fuera_de_la_raiz(limites, tmp_path):
    with pytest.raises(CarpetaInvalidaError, match="fuera de la raíz"):
        casos.carpeta_vigilable(str(tmp_path / "otra"), limites)


def test_explorar_la_raiz_sin_ocultas_ni_archivos(limites, raiz):
    exploracion = casos.explorar("", limites)
    assert exploracion.carpeta == raiz and exploracion.relativa == "" and exploracion.padre is None
    assert [(c.nombre, c.relativa) for c in exploracion.subcarpetas] == [
        ("entrada", "entrada"),
        ("proveedor", "proveedor"),
    ]


def test_explorar_una_subcarpeta_sin_recibidos(limites):
    entrada = casos.explorar("entrada", limites)
    assert entrada.padre == "" and entrada.subcarpetas == ()
    proveedor = casos.explorar("proveedor", limites)
    assert [c.relativa for c in proveedor.subcarpetas] == ["proveedor/2026"]
    assert casos.explorar("proveedor/2026", limites).padre == "proveedor"


def test_explorar_fuera_de_la_raiz(limites):
    with pytest.raises(CarpetaInvalidaError):
        casos.explorar("..", limites)


def test_explorar_recorta_las_carpetas_enormes(limites, raiz, monkeypatch):
    monkeypatch.setattr(casos, "MAXIMO_SUBCARPETAS", 1)
    exploracion = casos.explorar("", limites)
    assert len(exploracion.subcarpetas) == 1 and exploracion.recortada


def test_sin_ninguna_elegida_se_vigila_directorio_entrada(limites, raiz):
    repositorio = RepositorioCarpetaVigiladaMemoria()
    assert casos.carpeta_vigilada(repositorio, limites).ruta == str(raiz / "entrada")
    assert casos.carpeta_a_vigilar(repositorio, limites) == limites.predeterminada


def test_cambiar_la_carpeta_deja_quien_y_cuando(limites, raiz):
    repositorio = RepositorioCarpetaVigiladaMemoria()
    nueva = casos.cambiar_carpeta_vigilada(repositorio, "proveedor", limites, usuario_id=2)
    assert nueva.ruta == str(raiz / "proveedor") and nueva.actualizado_por == 2 and nueva.actualizado_en
    assert casos.carpeta_a_vigilar(repositorio, limites) == raiz / "proveedor"
    assert casos.historial_carpetas(repositorio, limites) == [nueva]
    assert repositorio.vigente().ruta == "proveedor"  # se guarda relativa a la raíz


def test_una_carpeta_invalida_no_se_guarda(limites):
    repositorio = RepositorioCarpetaVigiladaMemoria()
    with pytest.raises(CarpetaInvalidaError):
        casos.cambiar_carpeta_vigilada(repositorio, "../otra", limites, usuario_id=2)
    assert repositorio.historial() == []


def test_la_guardada_que_ya_no_esta_permitida_vuelve_a_directorio_entrada(limites, tmp_path, caplog):
    repositorio = RepositorioCarpetaVigiladaMemoria()
    repositorio.cambiar(str(tmp_path / "otra"), usuario_id=2)  # p. ej. cambió RAIZ_CARPETAS_VIGILADAS
    with caplog.at_level(logging.ERROR, logger="agente.recepcion"):
        assert casos.carpeta_a_vigilar(repositorio, limites) == limites.predeterminada
    assert "no se puede usar" in caplog.text


def test_la_guardada_que_desaparecio_se_sigue_vigilando(limites, raiz):
    # El vigilante avisa que el directorio no está disponible y lo retoma cuando vuelva (RF01 3.a).
    repositorio = RepositorioCarpetaVigiladaMemoria()
    repositorio.cambiar(str(raiz / "se-borro"), usuario_id=2)
    assert casos.carpeta_a_vigilar(repositorio, limites) == raiz / "se-borro"


# --- el vigilante pasa a la carpeta nueva sin reiniciarse ---------------------------------------------------------


class ObservadorFalso:
    creados: list["ObservadorFalso"] = []

    def __init__(self):
        self.programado = None
        self.activo = False
        ObservadorFalso.creados.append(self)

    def schedule(self, manejador, ruta, recursive):
        self.programado = (manejador, ruta, recursive)

    def start(self):
        self.activo = True

    def stop(self):
        self.activo = False

    def join(self, timeout=None):
        pass


class _Procesador:
    def __init__(self):
        self.nombres: list[str] = []

    def __call__(self, contenido, nombre, tipo):
        self.nombres.append(nombre)
        return uuid.uuid4()


def _vigilante(raiz, carpeta):
    from fabricas import xml_factura

    entrada = raiz / "entrada"
    configuracion = ConfiguracionRecepcion(
        entrada=entrada,
        recibidos=entrada / "recibidos",
        no_recibidos=entrada / "no_recibidos",
        tamano_maximo=1024 * 1024,
        espera_estabilidad=0,
        reintentos=0,
        espera_inicial=0,
    )
    procesador = _Procesador()
    ObservadorFalso.creados = []
    vigilante = VigilanteEntrada(
        ReceptorFacturas(configuracion, procesador), crear_observador=ObservadorFalso, carpeta=carpeta
    )
    return vigilante, procesador, xml_factura


def test_el_vigilante_cambia_de_carpeta_en_la_siguiente_revision(raiz, caplog):
    actual = {"carpeta": raiz / "entrada"}
    vigilante, procesador, xml_factura = _vigilante(raiz, lambda: actual["carpeta"])
    (raiz / "proveedor" / "nueva.xml").write_bytes(xml_factura("nueva.xml"))
    vigilante.revisar()
    vigilante.atender_cola()
    assert procesador.nombres == [] and ObservadorFalso.creados[0].programado[1] == str(raiz / "entrada")

    actual["carpeta"] = raiz / "proveedor"
    with caplog.at_level(logging.INFO, logger="agente.recepcion"):
        vigilante.revisar()
    vigilante.atender_cola()
    viejo, nuevo = ObservadorFalso.creados
    assert not viejo.activo and nuevo.activo and nuevo.programado[1] == str(raiz / "proveedor")
    assert procesador.nombres == ["nueva.xml"]  # lo que ya estaba en la carpeta nueva se recibe
    assert (raiz / "entrada" / "recibidos" / "nueva.xml").exists()  # recibidos no cambia
    assert "La carpeta vigilada cambió" in caplog.text


def test_si_no_se_puede_consultar_la_carpeta_sigue_con_la_que_tenia(raiz, caplog):
    def falla():
        raise ConnectionError("la base no responde")

    vigilante, _, _ = _vigilante(raiz, falla)
    with caplog.at_level(logging.ERROR, logger="agente.recepcion"):
        vigilante.revisar()
    assert vigilante.entrada == raiz / "entrada" and ObservadorFalso.creados[0].activo
    assert "No se pudo consultar la carpeta vigilada" in caplog.text


def test_dejar_una_carpeta_no_disponible_atiende_su_notificacion(raiz):
    from repositorio_notificaciones_memoria import RepositorioNotificacionesMemoria

    perdida = raiz / "no-existe"
    actual = {"carpeta": perdida}
    vigilante, _, _ = _vigilante(raiz, lambda: actual["carpeta"])
    notificaciones = RepositorioNotificacionesMemoria()
    vigilante._notificaciones = notificaciones
    vigilante.revisar()
    (registro,) = notificaciones.de_la_causa(TipoNotificacion.DIRECTORIO_NO_DISPONIBLE, clave_directorio(perdida))
    assert registro.atendida_en is None
    actual["carpeta"] = raiz / "proveedor"
    vigilante.revisar()
    assert registro.atendida_en is not None and "otra carpeta" in registro.resolucion
    assert ObservadorFalso.creados[-1].programado[1] == str(raiz / "proveedor")


# --- API --------------------------------------------------------------------------------------------------------


def test_api_consultar_cambiar_y_el_historial(entorno_api, raiz):
    cliente = entorno_api.cliente
    inicial = cliente.get("/recepcion/carpeta", headers=encabezados(C)).json()
    assert inicial["ruta"] == str(raiz / "entrada") and inicial["raiz"] == str(raiz)
    assert inicial["actualizado_por"] is None
    r = cliente.put("/recepcion/carpeta", json={"ruta": "proveedor/2026"}, headers=encabezados(A))
    assert r.status_code == 200 and r.json()["ruta"] == str(raiz / "proveedor" / "2026")
    assert r.json()["actualizado_por"] == USUARIOS[A].id
    historial = cliente.get("/recepcion/carpeta/historial", headers=encabezados(C)).json()
    assert [h["ruta"] for h in historial] == [str(raiz / "proveedor" / "2026")]


@pytest.mark.parametrize("ruta", ["../otra", "entrada/recibidos", "no-existe", ""])
def test_api_carpeta_invalida_422(entorno_api, raiz, ruta):
    r = entorno_api.cliente.put("/recepcion/carpeta", json={"ruta": ruta}, headers=encabezados(A))
    assert r.status_code == 422 and entorno_api.carpetas.historial() == []


def test_api_sin_token_401(entorno_api):
    assert entorno_api.cliente.get("/recepcion/carpeta").status_code == 401
    assert entorno_api.cliente.put("/recepcion/carpeta", json={"ruta": "x"}).status_code == 401


@pytest.mark.parametrize("rol", [C, ADM])
def test_api_solo_el_auxiliar_la_cambia_403(entorno_api, raiz, rol):
    r = entorno_api.cliente.put("/recepcion/carpeta", json={"ruta": "proveedor"}, headers=encabezados(rol))
    assert r.status_code == 403 and entorno_api.carpetas.historial() == []


# --- interfaz web -------------------------------------------------------------------------------------------------


def test_web_la_pantalla_de_carga_muestra_la_carpeta_y_el_explorador(entorno_web, raiz):
    sesion_web(entorno_web.cliente, A)
    pagina = entorno_web.cliente.get("/web/cargar").text
    assert f'toma las facturas que lleguen a <strong class="ruta">{raiz / "entrada"}</strong>' in pagina
    assert "Es la de la configuración del servidor" in pagina
    assert "Es la vigilada" in pagina and "disabled" in pagina  # abre donde está la vigilada
    assert 'href="/web/cargar?explorar="' in pagina  # subir a la raíz
    assert "recibidos/" not in pagina.split('id="explorador"')[1].split("</ul>")[0]


def test_web_navegar_por_las_carpetas(entorno_web, raiz):
    cabeceras = sesion_web(entorno_web.cliente, A)
    pagina = entorno_web.cliente.get("/web/cargar?explorar=", headers=htmx(cabeceras)).text
    assert 'explorar=proveedor"' in pagina and "entrada/" in pagina and ".oculta" not in pagina
    pagina = entorno_web.cliente.get("/web/cargar?explorar=proveedor").text
    assert f'<strong class="ruta">{raiz / "proveedor"}</strong>' in pagina
    assert 'explorar=proveedor/2026"' in pagina and 'name="ruta" value="proveedor"' in pagina


@pytest.mark.parametrize("explorar", ["..", "no-existe"])
def test_web_explorar_una_carpeta_invalida_vuelve_a_la_raiz(entorno_web, raiz, explorar):
    sesion_web(entorno_web.cliente, A)
    r = entorno_web.cliente.get(f"/web/cargar?explorar={explorar}")
    assert r.status_code == 200 and 'class="aviso error"' in r.text
    assert f'<strong class="ruta">{raiz}</strong>' in r.text


def test_web_el_auxiliar_elige_la_carpeta(entorno_web, raiz):
    cabeceras = sesion_web(entorno_web.cliente, A)
    r = entorno_web.cliente.post("/web/cargar/carpeta", data={"ruta": "proveedor/2026"}, headers=htmx(cabeceras))
    assert r.status_code == 200 and r.headers["HX-Redirect"] == "/web/cargar"
    vigente = entorno_web.carpetas.vigente()
    assert vigente.ruta == "proveedor/2026" and vigente.actualizado_por == USUARIOS[A].id  # relativa a la raíz
    pagina = entorno_web.cliente.get("/web/cargar").text
    assert f"La recepción automática ahora vigila {raiz / 'proveedor' / '2026'}" in pagina
    assert "La eligió Auxiliar de Prueba" in pagina and "Historial de la carpeta vigilada" in pagina


@pytest.mark.parametrize(
    ("ruta", "mensaje"), [("../otra", "fuera de la raíz"), ("entrada/recibidos", "procesados"), ("", "Elija")]
)
def test_web_carpeta_invalida(entorno_web, raiz, ruta, mensaje):
    cabeceras = sesion_web(entorno_web.cliente, A)
    r = entorno_web.cliente.post("/web/cargar/carpeta", data={"ruta": ruta}, headers=htmx(cabeceras))
    assert r.status_code == 422 and mensaje in r.text and r.headers["HX-Retarget"] == "#mensajes"
    assert entorno_web.carpetas.historial() == []


def test_web_sin_csrf_no_cambia_nada(entorno_web, raiz):
    sesion_web(entorno_web.cliente, A)
    r = entorno_web.cliente.post("/web/cargar/carpeta", data={"ruta": "proveedor"}, headers=htmx())
    assert r.status_code == 403 and entorno_web.carpetas.historial() == []


def test_web_sin_raiz_la_pantalla_igual_abre(entorno_web, tmp_path, monkeypatch):
    monkeypatch.setenv("RAIZ_CARPETAS_VIGILADAS", str(tmp_path / "no-existe"))
    get_settings.cache_clear()
    try:
        sesion_web(entorno_web.cliente, A)
        r = entorno_web.cliente.get("/web/cargar")
        assert r.status_code == 200 and "no existe" in r.text and "Vigilar esta carpeta" not in r.text
    finally:
        get_settings.cache_clear()
