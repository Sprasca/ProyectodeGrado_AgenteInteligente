"""Clasificación híbrida (RF03): reglas primero; base de conocimiento del PUC (RAG) y LLM para lo que no reconocen."""

import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from decimal import Decimal
from functools import lru_cache
from pathlib import Path

from ..config import get_settings
from ..domain.clasificador import clasificar, emparejar_linea
from ..domain.conocimiento import (
    FragmentoRecuperado,
    TextoOficial,
    cuentas_de_ingreso,
    texto_oficial_que_corresponde,
    texto_para_llm,
)
from ..domain.enums import EstadoLinea, EstadoTransaccion
from ..domain.factura import Factura
from ..domain.puc import CatalogoPUC
from ..domain.resultado import DecisionLinea, ResultadoClasificacion, TiemposClasificacion
from ..infrastructure.conocimiento.embeddings import ErrorEmbeddings, GeneradorEmbeddings
from ..infrastructure.db.conocimiento import BaseConocimiento
from ..infrastructure.db.repositorio import cargar_catalogo_bd
from ..infrastructure.db.session import fabrica_compartida
from ..infrastructure.db.transacciones import RepositorioNoDisponibleError
from ..infrastructure.dian.lector_carpeta import leer_carpeta
from ..infrastructure.llm.groq_cliente import (
    Candidata,
    ConsultaLinea,
    ErrorGroq,
    RespuestaLLM,
    sugerir_cuentas,
)


@lru_cache
def catalogo_por_defecto() -> CatalogoPUC:
    """
    Catálogo con el que se clasifica, según FUENTE_CATALOGO:

    - "bd" (por defecto): cuentas y reglas ACTIVAS desde PostgreSQL, que administra el
      contador. Sin conexión lanza RepositorioNoDisponibleError (la API responde 503).
    - "csv": data/puc/*.csv (pruebas unitarias y uso sin base de datos).

    Queda en caché; invalidar_catalogo() la limpia cada vez que cambia una cuenta o regla.
    Un error no se guarda en caché: la siguiente llamada vuelve a intentar.
    """
    settings = get_settings()
    if settings.fuente_catalogo == "csv":
        return CatalogoPUC.desde_csv(settings.directorio_puc)
    return cargar_catalogo_bd(fabrica_compartida())


def invalidar_catalogo() -> None:
    """La siguiente clasificación vuelve a cargar el catálogo desde su fuente."""
    catalogo_por_defecto.cache_clear()


def recargar_catalogo() -> CatalogoPUC:
    """Invalida la caché y vuelve a cargar el catálogo (tras una actualización del contador)."""
    invalidar_catalogo()
    return catalogo_por_defecto()


@dataclass(frozen=True)
class ContextoNLP:
    """
    Lo que usa la clasificación inteligente (RF03) para las líneas SIN_REGLA; se inyecta en las pruebas.

    - generador y base: la base de conocimiento del PUC (embeddings y búsqueda por similitud);
    - sugeridor: el LLM (una llamada por factura con todas sus líneas SIN_REGLA);
    - oficiales: el texto oficial de cada cuenta (data/puc/descripciones_puc.csv); al LLM se le envía solo el
      código, el nombre oficial y la descripción (texto_para_llm);
    - k: cuentas recuperadas por línea; tope: máximo de la confianza de una línea decidida por el LLM;
    - aprobacion_automatica (LLM_APROBACION_AUTOMATICA): False (por defecto), toda sugerencia del LLM queda
      pendiente de validación del contador; True, puede aprobarse sola si la cuenta elegida tiene al menos
      similitud_minima (compuerta).
    """

    generador: GeneradorEmbeddings
    base: BaseConocimiento
    sugeridor: Callable[[Sequence[ConsultaLinea]], RespuestaLLM]
    k: int = 10
    similitud_minima: float = 0.45
    tope: Decimal = Decimal("0.90")
    aprobacion_automatica: bool = False
    oficiales: Mapping[str, TextoOficial] = field(default_factory=dict)


MOTIVO_VALIDACION = "sugerencia del agente pendiente de validación del contador"


@lru_cache
def contexto_por_defecto() -> ContextoNLP:
    """Groq real, el modelo de EMBEDDINGS_MODELO y la base de conocimiento según FUENTE_CATALOGO."""
    from ..infrastructure.conocimiento.embeddings import generador_por_defecto
    from ..infrastructure.conocimiento.memoria import BaseConocimientoMemoria
    from ..infrastructure.conocimiento.textos_oficiales import cargar_textos_oficiales
    from ..infrastructure.db.conocimiento import RepositorioConocimientoSQL

    settings = get_settings()
    generador = generador_por_defecto()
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


def _fragmentos(recuperados: Sequence[FragmentoRecuperado]) -> list[dict]:
    return [{"cuenta": f.codigo, "similitud": f.similitud, "texto": f.texto} for f in recuperados]


@dataclass
class Cronometro:
    """Milisegundos acumulados del LLM y de los embeddings (vectorizar y buscar)."""

    llm_ms: int = 0
    embeddings_ms: int = 0


def _ms(desde: float) -> int:
    return round((time.perf_counter() - desde) * 1000)


def necesita_llm(factura: Factura, catalogo: CatalogoPUC) -> bool:
    """Alguna línea que ninguna regla reconoce (las AMBIGUA no van al LLM: las resuelve el contador)."""
    return any(emparejar_linea(linea, catalogo.reglas).estado is EstadoLinea.SIN_REGLA for linea in factura.lineas)


def decidir_lineas_sin_regla(
    factura: Factura,
    catalogo: CatalogoPUC,
    contexto: ContextoNLP,
    cronometro: Cronometro | None = None,
    relanzar_llm: bool = False,
) -> dict[str, DecisionLinea]:
    """
    RAG + LLM para las líneas que ninguna regla reconoce (las AMBIGUA quedan para el contador):
    1. vectoriza sus descripciones (un lote) y recupera las k cuentas de ingreso más parecidas (pgvector);
    2. una sola llamada al LLM, que elige entre las recuperadas de cada línea;
    3. una cuenta fuera de las recuperadas se descarta; la similitud de la elegida queda en la evidencia;
    4. la confianza de la línea es min(confianza del LLM, tope);
    5. sin aprobación automática (por defecto), la sugerencia queda pendiente de validación del contador (la
       factura va EN_ALERTA); con ella, una similitud menor que similitud_minima descarta la cuenta.
    Si fallan los embeddings o el LLM, la línea no se clasifica y el motivo lo dice. Nunca lanza, salvo
    relanzar_llm=True: entonces un ErrorGroq se propaga (la cola del LLM decide si espera y reintenta).
    """
    sin_regla = [
        linea for linea in factura.lineas if emparejar_linea(linea, catalogo.reglas).estado is EstadoLinea.SIN_REGLA
    ]
    if not sin_regla:
        return {}
    comun = {
        "modelo_embeddings": contexto.generador.modelo,
        "k": contexto.k,
        "tope_confianza": str(contexto.tope),
        "aprobacion_automatica": contexto.aprobacion_automatica,
    }
    if contexto.aprobacion_automatica:
        comun["similitud_minima"] = contexto.similitud_minima

    def sin_cuenta(motivo: str, evidencia: dict) -> DecisionLinea:
        return DecisionLinea(None, Decimal("0"), evidencia | {"resultado": "no clasificada", "motivo": motivo}, motivo)

    cronometro = cronometro if cronometro is not None else Cronometro()
    inicio = time.perf_counter()
    try:
        vectores = contexto.generador.vectores([linea.descripcion for linea in sin_regla])
        candidatas = cuentas_de_ingreso(catalogo)
        recuperados = {
            linea.id: contexto.base.buscar(vector, contexto.k, candidatas)
            for linea, vector in zip(sin_regla, vectores, strict=True)
        }
    except (ErrorEmbeddings, RepositorioNoDisponibleError) as exc:
        cronometro.embeddings_ms += _ms(inicio)
        motivo = f"No se pudo consultar la base de conocimiento del PUC: {exc}"
        return {linea.id: sin_cuenta(motivo, comun) for linea in sin_regla}

    cronometro.embeddings_ms += _ms(inicio)
    evidencias = {
        linea.id: comun | {"fragmentos": _fragmentos(recuperados[linea.id])} for linea in sin_regla
    }
    decisiones: dict[str, DecisionLinea] = {}
    consultas = []

    def _oficial(codigo: str) -> TextoOficial | None:
        return texto_oficial_que_corresponde(codigo, catalogo, contexto.oficiales)

    for linea in sin_regla:
        if not recuperados[linea.id]:
            motivo = "La base de conocimiento del PUC no tiene cuentas de ingreso indexadas (scripts/indexar_puc.py)."
            decisiones[linea.id] = sin_cuenta(motivo, evidencias[linea.id])
            continue
        candidatas = tuple(
            Candidata(f.codigo, texto_para_llm(f.codigo, catalogo, _oficial(f.codigo)), f.similitud)
            for f in recuperados[linea.id]
        )
        consultas.append(ConsultaLinea(linea.id, linea.descripcion, candidatas))
    if not consultas:
        return decisiones
    inicio = time.perf_counter()
    try:
        respuesta = contexto.sugeridor(consultas)
    except ErrorGroq as exc:
        cronometro.llm_ms += _ms(inicio)
        if relanzar_llm:
            raise
        for consulta in consultas:
            motivo = f"No se pudo consultar el LLM: {exc}"
            decisiones[consulta.id_linea] = sin_cuenta(motivo, evidencias[consulta.id_linea])
        return decisiones
    cronometro.llm_ms += _ms(inicio)

    for consulta in consultas:
        evidencia = evidencias[consulta.id_linea] | {"modelo_llm": respuesta.modelo}
        if respuesta.tokens_prompt is not None:
            evidencia["tokens_prompt"] = respuesta.tokens_prompt  # de la llamada (todas las líneas de la factura)
        sugerencia = respuesta.sugerencias.get(consulta.id_linea)
        if sugerencia is None or not sugerencia.cuenta:
            decisiones[consulta.id_linea] = sin_cuenta("El LLM no propuso una cuenta.", evidencia)
            continue
        evidencia["llm"] = sugerencia.model_dump()
        similitudes = {c.codigo: c.similitud for c in consulta.candidatas}
        if sugerencia.cuenta not in similitudes:
            motivo = f"El LLM propuso la cuenta {sugerencia.cuenta}, que no está entre las recuperadas; se descarta."
            decisiones[consulta.id_linea] = sin_cuenta(motivo, evidencia)
            continue
        similitud = similitudes[sugerencia.cuenta]
        evidencia["similitud_cuenta_elegida"] = similitud
        confianza = min(Decimal(str(sugerencia.confianza)), contexto.tope).quantize(Decimal("0.001"))
        if not contexto.aprobacion_automatica:
            evidencia |= {"resultado": "sugerida", "confianza_linea": str(confianza), "motivo": MOTIVO_VALIDACION}
            decisiones[consulta.id_linea] = DecisionLinea(sugerencia.cuenta, confianza, evidencia, MOTIVO_VALIDACION)
            continue
        if similitud < contexto.similitud_minima:
            motivo = (
                f"El LLM propuso la cuenta {sugerencia.cuenta} con similitud {similitud:.4f}, por debajo de "
                f"SIMILITUD_MINIMA {contexto.similitud_minima}."
            )
            decisiones[consulta.id_linea] = sin_cuenta(motivo, evidencia)
            continue
        evidencia |= {"resultado": "clasificada", "confianza_linea": str(confianza)}
        decisiones[consulta.id_linea] = DecisionLinea(sugerencia.cuenta, confianza, evidencia)
    return decisiones


def clasificar_sin_sugerencia(
    factura: Factura, catalogo: CatalogoPUC, motivo: str, umbral: Decimal | None = None
) -> ResultadoClasificacion:
    """Las reglas, y las líneas que necesitaban al LLM quedan SIN_REGLA con el motivo (la factura, EN_ALERTA)."""
    settings = get_settings()
    umbral = umbral if umbral is not None else settings.umbral_confianza
    inicio = time.perf_counter()
    evidencia = {"resultado": "no clasificada", "motivo": motivo}
    decisiones = {
        linea.id: DecisionLinea(None, Decimal("0"), evidencia, motivo)
        for linea in factura.lineas
        if emparejar_linea(linea, catalogo.reglas).estado is EstadoLinea.SIN_REGLA
    }
    resultado = clasificar(
        factura, catalogo, umbral, decisiones, settings.metodo_confianza, _retenciones_a_credito(settings)
    )
    return replace(resultado, tiempos=TiemposClasificacion(_ms(inicio)))


def _retenciones_a_credito(settings) -> bool:
    """RETENCIONES_EN_CREDITO=registrar: las retenciones de una venta a crédito se registran al facturar."""
    return settings.retenciones_en_credito == "registrar"


def clasificar_hibrido(
    factura: Factura,
    catalogo: CatalogoPUC | None = None,
    umbral: Decimal | None = None,
    usar_nlp: bool = True,
    contexto: ContextoNLP | None = None,
    relanzar_llm: bool = False,
    diferir_llm: bool = False,
) -> ResultadoClasificacion:
    """
    Reglas primero; para las líneas SIN_REGLA, la base de conocimiento del PUC y el LLM (RF03). El resultado
    lleva los tiempos (total, LLM y embeddings); clasificar_documento suma al total la lectura del documento.

    diferir_llm=True (factura que se va a guardar): si alguna línea necesita al LLM, no se consulta ahora; el
    resultado queda EN_COLA_LLM, con las reglas ya aplicadas, y la cola del LLM lo termina (cola_llm.py).
    """
    inicio = time.perf_counter()
    catalogo = catalogo or catalogo_por_defecto()
    settings = get_settings()
    umbral = umbral if umbral is not None else settings.umbral_confianza
    if usar_nlp and diferir_llm and factura.es_venta and necesita_llm(factura, catalogo):
        reglas = clasificar(
            factura,
            catalogo,
            umbral,
            metodo_confianza=settings.metodo_confianza,
            retenciones_a_credito=_retenciones_a_credito(settings),
        )
        return replace(
            reglas,
            asiento=None,
            estado=EstadoTransaccion.EN_COLA_LLM,
            confianza=Decimal("0"),
            motivos_alerta=(),
            tiempos=TiemposClasificacion(_ms(inicio)),
        )
    decisiones: dict[str, DecisionLinea] = {}
    cronometro = Cronometro()
    if usar_nlp and factura.es_venta:
        decisiones = decidir_lineas_sin_regla(
            factura, catalogo, contexto or contexto_por_defecto(), cronometro, relanzar_llm
        )
    resultado = clasificar(
        factura, catalogo, umbral, decisiones, settings.metodo_confianza, _retenciones_a_credito(settings)
    )
    tiempos = TiemposClasificacion(_ms(inicio), cronometro.llm_ms, cronometro.embeddings_ms)
    return replace(resultado, tiempos=tiempos)


def procesar_carpeta(
    carpeta: str | None = None,
    recursivo: bool = False,
    usar_nlp: bool = True,
    catalogo: CatalogoPUC | None = None,
    raiz: Path | None = None,
    excluir: Iterable[Path] = (),
) -> list[dict]:
    salida: list[dict] = []
    for item in leer_carpeta(carpeta, recursivo, raiz, excluir):
        if item.factura is None:
            salida.append({"archivo": item.ruta.name, "error": item.error})
        else:
            resultado = clasificar_hibrido(item.factura, catalogo, usar_nlp=usar_nlp)
            salida.append({"archivo": item.ruta.name, "resultado": resultado})
    return salida
