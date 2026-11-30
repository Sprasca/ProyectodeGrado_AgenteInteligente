"""Reglas de revisión del contador sobre una transacción ya registrada.

Las comparten todas las implementaciones del repositorio para que se comporten igual.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date

from .asiento import AsientoContable, Partida
from .enums import EstadoTransaccion
from .errors import DatosInvalidosError, MotivoInvalidoError, TransicionInvalidaError
from .puc import CatalogoPUC

ESTADOS_CORREGIBLES = frozenset({EstadoTransaccion.EN_ALERTA, EstadoTransaccion.APROBADA_AUTOMATICA})
# RECHAZADA es final: ninguna acción sale de ella (aprobar, corregir y rechazar la rechazan).
ESTADOS_RECHAZABLES = frozenset({EstadoTransaccion.EN_ALERTA, EstadoTransaccion.APROBADA_AUTOMATICA})
LONGITUD_MINIMA_MOTIVO = 10


def exigir_motivo(motivo: str | None, accion: str) -> str:
    """Corregir y rechazar exigen un motivo de al menos 10 caracteres (sin contar espacios al inicio y final)."""
    texto = (motivo or "").strip()
    if len(texto) < LONGITUD_MINIMA_MOTIVO:
        raise MotivoInvalidoError(
            [f"Para {accion} se exige un motivo de al menos {LONGITUD_MINIMA_MOTIVO} caracteres."]
        )
    return texto


def motivo_opcional(motivo: str | None) -> str | None:
    """Aprobar acepta un motivo opcional; uno vacío o solo de espacios no se guarda."""
    texto = (motivo or "").strip()
    return texto or None


def validar_rechazo(estado: EstadoTransaccion) -> None:
    if estado not in ESTADOS_RECHAZABLES:
        raise TransicionInvalidaError(
            f"Solo se puede rechazar una transacción EN_ALERTA o APROBADA_AUTOMATICA; estado actual: {estado}."
        )


def validar_aprobacion(estado: EstadoTransaccion, tiene_partidas: bool) -> None:
    """Solo se aprueba una transacción EN_ALERTA que ya tenga un asiento propuesto."""
    if estado != EstadoTransaccion.EN_ALERTA:
        raise TransicionInvalidaError(f"Solo se puede aprobar una transacción EN_ALERTA; estado actual: {estado}.")
    if not tiene_partidas:
        raise TransicionInvalidaError(
            "La transacción no tiene asiento propuesto; use corregir para registrar las partidas."
        )


def validar_correccion(
    estado: EstadoTransaccion, partidas: Sequence[Partida], catalogo: CatalogoPUC
) -> AsientoContable:
    """
    Verifica la transición y devuelve el asiento corregido.

    Lanza TransicionInvalidaError, AsientoInvalidoError (partida doble) o
    CuentaNoExisteError (cuenta fuera del catálogo).
    """
    if estado not in ESTADOS_CORREGIBLES:
        raise TransicionInvalidaError(
            f"Solo se puede corregir una transacción EN_ALERTA o APROBADA_AUTOMATICA; estado actual: {estado}."
        )
    asiento = AsientoContable(tuple(partidas))
    for p in asiento.partidas:
        catalogo.obtener(p.cuenta)
    return asiento


# --- búsqueda (RF08: trazabilidad por fechas, estado, cuenta PUC y adquirente) ---------------------------------


@dataclass(frozen=True)
class CriteriosBusqueda:
    """
    Filtros de la consulta de transacciones (RF08). Todos opcionales y acumulativos:
    - desde / hasta: la fecha de la factura, inclusive.
    - fecha_jornada: la jornada contable a la que pertenece.
    - estado.
    - cuenta: código PUC o su comienzo ("4135" incluye "413505"): alguna partida del asiento usa esa cuenta.
    - adquirente: el NIT del adquirente o una parte de él.
    DatosInvalidosError si el rango de fechas está al revés o la cuenta no es un código PUC.
    """

    desde: date | None = None
    hasta: date | None = None
    fecha_jornada: date | None = None
    estado: EstadoTransaccion | None = None
    cuenta: str | None = None
    adquirente: str | None = None

    def __post_init__(self) -> None:
        cuenta = (self.cuenta or "").strip() or None
        adquirente = (self.adquirente or "").strip() or None
        object.__setattr__(self, "cuenta", cuenta)
        object.__setattr__(self, "adquirente", adquirente)
        errores = []
        if self.desde and self.hasta and self.desde > self.hasta:
            errores.append("La fecha inicial del rango es posterior a la final.")
        if cuenta is not None and not cuenta.isdigit():
            errores.append(f"La cuenta debe ser un código PUC (solo dígitos), no «{cuenta}».")
        if errores:
            raise DatosInvalidosError(errores)

    def cumple(
        self,
        *,
        fecha: date,
        fecha_jornada: date | None,
        estado: EstadoTransaccion,
        nit_adquirente: str,
        cuentas: Iterable[str],
    ) -> bool:
        """La misma regla que aplica la consulta SQL (infrastructure/db/transacciones.py)."""
        return (
            (self.desde is None or fecha >= self.desde)
            and (self.hasta is None or fecha <= self.hasta)
            and (self.fecha_jornada is None or fecha_jornada == self.fecha_jornada)
            and (self.estado is None or estado == self.estado)
            and (self.adquirente is None or self.adquirente.lower() in nit_adquirente.lower())
            and (self.cuenta is None or any(c.startswith(self.cuenta) for c in cuentas))
        )
