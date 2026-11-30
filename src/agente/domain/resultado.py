from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from .asiento import AsientoContable
from .enums import EstadoLinea, EstadoTransaccion
from .factura import Factura


@dataclass(frozen=True)
class ClasificacionLinea:
    """Cómo se emparejó una línea de la factura con las reglas y con qué evidencia."""

    id_linea: str
    descripcion: str
    estado: EstadoLinea
    cuenta_ingreso: str | None
    regla: str | None
    palabras_encontradas: tuple[str, ...]
    cuentas_candidatas: tuple[str, ...]
    # 1 si la decidió una regla única, 0 si quedó sin clasificar; si la decidió el LLM, min(la del LLM, tope).
    confianza: Decimal = Decimal("0")
    # RF05 paso 4: fragmentos del PUC consultados, su similitud, la cuenta elegida y la justificación del LLM.
    evidencia: dict[str, Any] | None = None


@dataclass(frozen=True)
class DecisionLinea:
    """
    Lo que se decidió fuera de las reglas para una línea SIN_REGLA (RAG + LLM). cuenta None: no se clasificó,
    y motivo dice por qué (falla del LLM o de los embeddings, cuenta fuera de las recuperadas, similitud baja).
    Con cuenta y motivo: la línea lleva la cuenta sugerida, pero el motivo deja la factura EN_ALERTA (la
    sugerencia espera la validación del contador).
    """

    cuenta: str | None
    confianza: Decimal
    evidencia: dict[str, Any]
    motivo: str | None = None


@dataclass(frozen=True)
class TiemposClasificacion:
    """
    Milisegundos de la clasificación (requisito: menos de 3 s, p. 32 del manual). total: desde que el documento
    está leído (antes de interpretarlo) hasta la clasificación propuesta. Fuera quedan la espera de copia de la
    carpeta de entrada, la subida HTTP y el guardado en la base.
    """

    total_ms: int
    llm_ms: int = 0
    embeddings_ms: int = 0  # vectorizar las líneas y buscar en la base de conocimiento
    cola_ms: int | None = None  # espera en la cola del LLM antes del intento que clasificó (None: no hizo cola)


@dataclass(frozen=True)
class ResultadoClasificacion:
    """Resultado del motor de reglas sobre una factura."""

    factura: Factura
    asiento: AsientoContable | None
    estado: EstadoTransaccion
    confianza: Decimal
    reglas_aplicadas: tuple[str, ...]
    motivos_alerta: tuple[str, ...]
    lineas: tuple[ClasificacionLinea, ...] = ()
    tiempos: TiemposClasificacion | None = None
