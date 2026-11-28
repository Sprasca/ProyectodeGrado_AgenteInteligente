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
    # 1 si la decidió una regla única, 0 si quedó sin clasificar; si la decidió el LLM, min(Groq, tope).
    confianza: Decimal = Decimal("0")
    # RF05 paso 4: fragmentos del PUC consultados, su similitud, la cuenta elegida y la justificación del LLM.
    evidencia: dict[str, Any] | None = None


@dataclass(frozen=True)
class DecisionLinea:
    """
    Lo que se decidió fuera de las reglas para una línea SIN_REGLA (RAG + LLM). cuenta None: no se clasificó,
    y motivo dice por qué (falla del LLM o de los embeddings, cuenta fuera de las recuperadas, similitud baja).
    """

    cuenta: str | None
    confianza: Decimal
    evidencia: dict[str, Any]
    motivo: str | None = None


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
