"""Raíz de composición: el ÚNICO módulo que crea los adaptadores concretos y los conecta con los casos de uso.

La usan la API (agente.interfaces.api), el vigilante (agente.interfaces.vigilante) y los scripts. Al importarse
registra en agente.application.dependencias lo que los casos de uso usan por defecto (catálogo, lector de
documentos, contexto del LLM, generador del XML...), de modo que la aplicación nunca importa la infraestructura.

Las importaciones de los adaptadores pesados (embeddings, Groq, SMTP) se hacen dentro de cada función: cargarlos
cuesta, y no todos los procesos los usan. Las pruebas reemplazan algunas funciones de este módulo o de los
adaptadores (monkeypatch); por eso se buscan por su módulo en el momento de usarlas.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path

from .application import dependencias
from .application.carpetas import LimitesCarpetas, carpeta_a_vigilar
from .application.cierre import CierreProgramado
from .application.clasificar_con_nlp import ContextoNLP
from .application.cola_llm import TrabajadorColaLLM, politica_desde
from .application.conocimiento import indexar
from .application.notificaciones import DespachadorCorreos
from .application.puertos.conocimiento import BaseConocimiento, ResumenIndexacion
from .application.puertos.usuarios import RepositorioUsuarios
from .application.recepcion import ConfiguracionRecepcion, ConsultaRegistro, Procesador, ReceptorFacturas
from .application.registrar_documento import clasificar_documento, guardar_documento
from .config import Settings, get_settings
from .domain.documento import DocumentoOriginal, DocumentoRegistrado
from .domain.enums import CanalRecepcion, TipoDocumento
from .domain.errors import CatalogoInvalidoError
from .domain.puc import CatalogoPUC
from .infrastructure.db.catalogo import RepositorioCatalogoSQL
from .infrastructure.db.jornada import RepositorioHorarioSQL
from .infrastructure.db.notificaciones import RepositorioNotificacionesSQL
from .infrastructure.db.recepcion import RepositorioCarpetaVigiladaSQL
from .infrastructure.db.reportes import RepositorioReportesSQL
from .infrastructure.db.repositorio import cargar_catalogo_bd
from .infrastructure.db.session import fabrica_compartida
from .infrastructure.db.transacciones import RepositorioNoDisponibleError, RepositorioSQL
from .infrastructure.db.usuarios import RepositorioUsuariosSQL
from .infrastructure.roles_cuentas import catalogo_desde_csv, roles_de

# --- catálogo y contexto de la clasificación -------------------------------------------------------------------


@lru_cache
def catalogo_por_defecto() -> CatalogoPUC:
    """
    Catálogo con el que se clasifica, según FUENTE_CATALOGO:

    - "bd" (por defecto): cuentas y reglas ACTIVAS desde PostgreSQL, que administra el
      contador. Sin conexión lanza RepositorioNoDisponibleError (la API responde 503).
    - "csv": data/puc/*.csv (pruebas unitarias y uso sin base de datos).

    En los dos casos, con las cuentas por rol de data/puc/roles_cuentas.csv. Queda en caché;
    invalidar_catalogo() la limpia cada vez que cambia una cuenta o regla.
    Un error no se guarda en caché: la siguiente llamada vuelve a intentar.
    """
    settings = get_settings()
    if settings.fuente_catalogo == "csv":
        return catalogo_desde_csv(settings.directorio_puc)
    return cargar_catalogo_bd(fabrica_compartida(), roles_de(settings.directorio_puc))


class CatalogoNoArrancaError(RuntimeError):
    """El catálogo es inválido (por ejemplo, roles_cuentas.csv apunta a una cuenta que no existe): no se arranca."""


def verificar_catalogo_al_arrancar() -> None:
    """
    Al arrancar la API o el vigilante: si el catálogo es inválido (roles_cuentas.csv apunta a una cuenta que no
    existe o está inactiva, un rol desconocido...), CatalogoNoArrancaError con el mensaje. Si la base no responde,
    no impide el arranque: la API responde 503 hasta que vuelva, como siempre.
    """
    try:
        catalogo_por_defecto()
    except CatalogoInvalidoError as exc:
        raise CatalogoNoArrancaError(f"El agente no arranca: {exc}") from exc
    except RepositorioNoDisponibleError:
        return


def invalidar_catalogo() -> None:
    """La siguiente clasificación vuelve a cargar el catálogo desde su fuente."""
    catalogo_por_defecto.cache_clear()


def recargar_catalogo() -> CatalogoPUC:
    """Invalida la caché y vuelve a cargar el catálogo (tras una actualización del contador)."""
    invalidar_catalogo()
    return catalogo_por_defecto()


@lru_cache
def contexto_por_defecto() -> ContextoNLP:
    """Groq real, el modelo de EMBEDDINGS_MODELO y la base de conocimiento según FUENTE_CATALOGO."""
    from .infrastructure.conocimiento import embeddings
    from .infrastructure.conocimiento.memoria import BaseConocimientoMemoria
    from .infrastructure.conocimiento.textos_oficiales import cargar_textos_oficiales
    from .infrastructure.db.conocimiento import RepositorioConocimientoSQL
    from .infrastructure.llm.groq_cliente import sugerir_cuentas

    settings = get_settings()
    generador = embeddings.generador_por_defecto()
    oficiales = cargar_textos_oficiales(settings.descripciones_puc)
    if settings.fuente_catalogo == "csv":
        base: BaseConocimiento = BaseConocimientoMemoria(catalogo_por_defecto(), oficiales, generador)
    else:
        base = RepositorioConocimientoSQL(fabrica_compartida(), generador.modelo)
    return ContextoNLP(
        generador=generador,
        base=base,
        sugeridor=sugerir_cuentas,
        k=settings.rag_k,
        similitud_minima=settings.similitud_minima,
        tope=settings.tope_confianza_llm,
        aprobacion_automatica=settings.llm_aprobacion_automatica,
        oficiales=oficiales,
    )


# --- repositorios (PostgreSQL, DATABASE_URL) --------------------------------------------------------------------


def repositorio_transacciones(catalogo: CatalogoPUC | None = None) -> RepositorioSQL:
    return RepositorioSQL(fabrica_compartida(), catalogo or catalogo_por_defecto())


def repositorio_catalogo() -> RepositorioCatalogoSQL:
    """Cuentas y reglas. Cada cambio invalida la caché del catálogo de clasificación."""
    return RepositorioCatalogoSQL(fabrica_compartida(), al_cambiar=invalidar_catalogo)


def repositorio_reportes() -> RepositorioReportesSQL:
    return RepositorioReportesSQL(fabrica_compartida())


def repositorio_horario() -> RepositorioHorarioSQL:
    return RepositorioHorarioSQL(fabrica_compartida())


def repositorio_carpeta_vigilada() -> RepositorioCarpetaVigiladaSQL:
    return RepositorioCarpetaVigiladaSQL(fabrica_compartida())


def repositorio_notificaciones() -> RepositorioNotificacionesSQL:
    return RepositorioNotificacionesSQL(fabrica_compartida())


def repositorio_usuarios() -> RepositorioUsuarios:
    return RepositorioUsuariosSQL(fabrica_compartida())


def base_responde() -> bool:
    """¿PostgreSQL (DATABASE_URL) responde a SELECT 1? Lo usa GET /salud (healthcheck del contenedor de la API)."""
    from sqlalchemy import text
    from sqlalchemy.exc import SQLAlchemyError

    try:
        with fabrica_compartida()() as sesion:
            sesion.execute(text("SELECT 1"))
    except SQLAlchemyError:
        return False
    return True


# --- procesos: cola del LLM, recepción, cierre, correo e indexación -------------------------------------------


def trabajador_por_defecto(settings: Settings | None = None) -> TrabajadorColaLLM:
    from .infrastructure.db.cola_llm import ColaLLMSQL
    from .infrastructure.llm.groq_cliente import PROVEEDOR

    settings = settings or get_settings()
    return TrabajadorColaLLM(ColaLLMSQL(fabrica_compartida()), politica_desde(settings, PROVEEDOR))


def consulta_por_defecto() -> ConsultaRegistro:
    """Busca el SHA-256 en la base de datos (DATABASE_URL)."""

    def consultar(sha256: str) -> DocumentoRegistrado | None:
        return repositorio_transacciones().documento_registrado(sha256)

    return consultar


def procesador_por_defecto(usar_nlp: bool = True) -> Procesador:
    """El mismo flujo de la carga por la API: catálogo según FUENTE_CATALOGO, clasificación y persistencia."""

    def procesar(contenido: bytes, nombre: str, tipo: TipoDocumento) -> uuid.UUID:
        catalogo = catalogo_por_defecto()
        resultado = clasificar_documento(contenido, tipo, catalogo, usar_nlp=usar_nlp, diferir_llm=True)
        documento = DocumentoOriginal.recibido(nombre, tipo, contenido)
        # Sin usuario: la recepción automática no la hace nadie (igual que la clasificación automática).
        return guardar_documento(
            resultado, documento, repositorio_transacciones(catalogo), canal=CanalRecepcion.CARPETA, usuario_id=None
        )

    return procesar


def receptor_por_defecto(configuracion: ConfiguracionRecepcion, usar_nlp: bool = True) -> ReceptorFacturas:
    """El receptor que usa el vigilante: flujo de la API y consulta de lo ya registrado."""
    return ReceptorFacturas(
        configuracion,
        procesador_por_defecto(usar_nlp),
        consultar_registro=consulta_por_defecto(),
        notificar=repositorio_notificaciones().registrar,
    )


def carpeta_a_vigilar_por_defecto() -> Callable[[], Path]:
    """Para el vigilante: la carpeta elegida en la interfaz web (guardada en la base) o DIRECTORIO_ENTRADA."""
    repositorio = repositorio_carpeta_vigilada()
    limites = LimitesCarpetas.desde_settings(get_settings())
    return lambda: carpeta_a_vigilar(repositorio, limites)


def cierre_por_defecto() -> CierreProgramado:
    """Cierre programado sobre PostgreSQL (DATABASE_URL), con el horario guardado en la base."""
    fabrica = fabrica_compartida()
    return CierreProgramado(
        RepositorioReportesSQL(fabrica), RepositorioHorarioSQL(fabrica), RepositorioNotificacionesSQL(fabrica)
    )


def despachador_por_defecto(settings: Settings) -> DespachadorCorreos:
    """Sobre PostgreSQL (DATABASE_URL) y el SMTP de .env. Solo tiene sentido con settings.correo_activo."""
    from .infrastructure.notificaciones.correo import EnviadorSMTP

    return DespachadorCorreos(
        repositorio_notificaciones(),
        EnviadorSMTP(settings),
        intentos_maximos=settings.correo_intentos,
        espera_inicial=settings.correo_espera_inicial,
    )


def indexacion_por_defecto(settings: Settings):
    """indexar(forzar=False) sobre PostgreSQL (DATABASE_URL) con el modelo de EMBEDDINGS_MODELO."""
    from .infrastructure.conocimiento import embeddings
    from .infrastructure.db.conocimiento import RepositorioConocimientoSQL

    def indexar_ahora(forzar: bool = False) -> ResumenIndexacion:
        generador = embeddings.generador_por_defecto()
        repositorio = RepositorioConocimientoSQL(fabrica_compartida(), generador.modelo)
        return indexar(repositorio, generador, settings, forzar=forzar)

    return indexar_ahora


# --- lo que la aplicación usa por defecto ------------------------------------------------------------------------


def _leer_documento(contenido: bytes, tipo: TipoDocumento):
    from .infrastructure.dian.documentos import leer_documento

    return leer_documento(contenido, tipo)


def _validar_documento(contenido: bytes, tipo: TipoDocumento, tamano_maximo: int) -> None:
    from .infrastructure.dian.validacion import validar_documento

    validar_documento(contenido, tipo, tamano_maximo)


def _leer_carpeta(carpeta, recursivo, raiz, excluir):
    from .infrastructure.dian.lector_carpeta import leer_carpeta

    return leer_carpeta(carpeta, recursivo, raiz, excluir)


def _generar_xml_reporte(*args):
    from .infrastructure.erp import xml_reporte

    return xml_reporte.generar_xml_reporte(*args)


def _textos_oficiales(ruta):
    from .infrastructure.conocimiento.textos_oficiales import cargar_textos_oficiales

    return cargar_textos_oficiales(ruta)


def _generador_embeddings():
    from .infrastructure.conocimiento import embeddings

    return embeddings.generador_por_defecto()


# Se buscan en este módulo al llamarlas (lambda): así un monkeypatch de catalogo_por_defecto, contexto_por_defecto o
# trabajador_por_defecto también lo ve la aplicación.
dependencias.registrar(
    catalogo=lambda: catalogo_por_defecto(),
    invalidar_catalogo=lambda: invalidar_catalogo(),
    contexto_nlp=lambda: contexto_por_defecto(),
    leer_documento=_leer_documento,
    validar_documento=_validar_documento,
    leer_carpeta=_leer_carpeta,
    generar_xml_reporte=_generar_xml_reporte,
    textos_oficiales=_textos_oficiales,
    generador_embeddings=_generador_embeddings,
    trabajador_cola_llm=lambda settings: trabajador_por_defecto(settings),
)
