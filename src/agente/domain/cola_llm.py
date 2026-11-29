"""Cola del LLM (RF03): lo que se decide de una factura EN_COLA_LLM en cada intento.

Un trabajador atiende la cola en orden de llegada. En cada intento la factura:
- se termina (Terminar): la clasificación con la sugerencia del LLM, o sin ella si se le acabó el límite o
  acumuló COLA_LLM_MAX_INTENTOS fallos (429 y fallas transitorias);
- o espera (Reintentar): lo que indique el proveedor del LLM en el 429, una espera creciente si no lo indica, o
  la pausa de la cola completa si la clave es inválida (401, que no cuenta como intento).
Mientras la cabeza espera, toda la cola espera: el límite del proveedor del LLM es de la cuenta, no de la factura.

Límite de COLA_LLM_MAX_MINUTOS, según la clase de espera:
- esperar el turno (la cola avanza, o el LLM pide esperar con un 429) no lo gasta: corre desde el primer intento;
- una pausa por configuración (clave inválida o modelo inexistente) sí lo gasta, para toda la cola a la vez:
  corre desde el inicio de la pausa o desde la llegada de la factura, lo que sea más reciente (pausa_desde), y se
  revisa para todas en cada vuelta. Las que estaban en cola al empezar la pausa salen juntas. Si la pausa se
  resuelve antes, la cola sigue normal y la pausa no les gastó nada de su límite desde el primer intento.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from .enums import TipoDocumento
from .notificaciones import (
    CLAVES_LLM_CONFIGURACION,
    Causa,
    causa_llm_configuracion,
    causa_llm_sin_sugerencia,
    sin_sugerencia_de_la_pausa,
)
from .resultado import ResultadoClasificacion

ESPERA_BASE_S = 2.0  # espera creciente sin indicación del LLM: 2, 4, 8... segundos
ESPERA_MAXIMA_S = 60.0
ESPERA_SIN_TRABAJO_S = 2.0  # cola vacía o atendida por otro proceso: volver a mirar en 2 s


@dataclass(frozen=True)
class Paso:
    """Lo que pasó en una vuelta del trabajador. espera: segundos hasta la siguiente vuelta."""

    atendida: bool
    espera: float


@dataclass(frozen=True)
class PoliticaCola:
    max_minutos: float = 30
    max_intentos: int = 10
    pausa_clave_invalida_s: float = 60  # con 401, la cola completa se pausa y se vuelve a probar cada 60 s
    # Nombre del proveedor del LLM para los mensajes (lo fija la composición desde su adaptador; "": genérico).
    proveedor_llm: str = ""


@dataclass(frozen=True)
class ItemCola:
    """La cabeza de la cola: la transacción, su documento original y su historia en la cola."""

    transaccion_id: uuid.UUID
    numero_factura: str
    encolada_en: datetime
    intentos: int
    proximo_intento_en: datetime
    ultimo_error: str | None
    contenido: bytes
    tipo: TipoDocumento
    primer_intento_en: datetime | None = None  # None: todavía espera su turno
    pausa_desde: datetime | None = None  # None: la cola no está en pausa por configuración


@dataclass(frozen=True)
class Terminar:
    """Sale de la cola con este resultado (evento CLASIFICADA y, si queda EN_ALERTA, su notificación)."""

    resultado: ResultadoClasificacion
    avisos: tuple[Causa, ...] = ()  # notificaciones técnicas para el ADMIN
    llm_respondio: bool = False  # el LLM respondió: termina la pausa y su alerta queda atendida
    proveedor_llm: str = ""  # nombre del proveedor, para los mensajes (lo informa el adaptador)
    por_pausa: bool = False  # salió sin sugerencia por la pausa: suma en la notificación de la pausa


@dataclass(frozen=True)
class Reintentar:
    """Sigue en la cola: no se intenta antes de proximo_intento_en."""

    proximo_intento_en: datetime
    error: str
    cuenta_como_intento: bool  # 429 y fallas transitorias sí; la configuración inválida (401, 404) no
    avisos: tuple[Causa, ...] = ()
    pausa_cola: bool = False  # configuración inválida: la cola completa entra en pausa (gasta el límite de todas)
    llm_respondio: bool = False  # un 429 también prueba que la clave y el modelo sirven: termina la pausa
    proveedor_llm: str = ""  # nombre del proveedor, para los mensajes (lo informa el adaptador)


Desenlace = Terminar | Reintentar


def espera_creciente(intentos: int) -> float:
    """Segundos de espera después del intento número `intentos` (desde 1), sin indicación del LLM."""
    return min(ESPERA_MAXIMA_S, ESPERA_BASE_S * 2 ** max(0, intentos - 1))


def limite_en_cola(item: ItemCola, politica: PoliticaCola) -> datetime | None:
    """
    En pausa: COLA_LLM_MAX_MINUTOS desde pausa_desde (y el límite desde el primer intento no corre). Si no:
    desde el primer intento; None si aún no le ha tocado (esperar el turno no cuenta).
    """
    desde = item.pausa_desde or item.primer_intento_en
    return None if desde is None else desde + timedelta(minutes=politica.max_minutos)


def vencida(item: ItemCola, ahora: datetime, politica: PoliticaCola) -> bool:
    limite = limite_en_cola(item, politica)
    return limite is not None and ahora >= limite


def hasta_cuando_espera(item: ItemCola, politica: PoliticaCola) -> datetime:
    """La cabeza espera hasta su próximo intento, o hasta su límite si llega antes."""
    limite = limite_en_cola(item, politica)
    return item.proximo_intento_en if limite is None else min(item.proximo_intento_en, limite)


def ms_en_cola(item: ItemCola, ahora: datetime) -> int:
    return max(0, round((ahora - item.encolada_en).total_seconds() * 1000))


def motivo_por_tiempo(item: ItemCola, politica: PoliticaCola) -> str:
    error = f" Último error: {item.ultimo_error}" if item.ultimo_error else ""
    return (
        f"No se obtuvo la sugerencia del LLM en {politica.max_minutos:g} minutos desde su primer intento en la cola."
        f"{error}"
    )


def _del_proveedor(proveedor: str) -> str:
    return f"de {proveedor}" if proveedor else "del LLM"


def motivo_por_pausa(item: ItemCola, politica: PoliticaCola) -> str:
    error = f" Último error: {item.ultimo_error}" if item.ultimo_error else ""
    return (
        f"No se obtuvo la sugerencia del LLM: la cola estuvo en pausa {politica.max_minutos:g} minutos por la "
        f"configuración {_del_proveedor(politica.proveedor_llm)} (clave inválida o modelo inexistente).{error}"
    )


def motivo_de_vencimiento(item: ItemCola, politica: PoliticaCola) -> str:
    return motivo_por_pausa(item, politica) if item.pausa_desde else motivo_por_tiempo(item, politica)


def motivo_por_intentos(intentos: int, error: str) -> str:
    return f"No se obtuvo la sugerencia del LLM tras {intentos} intentos fallidos. Último error: {error}"


# --- la notificación de la pausa: una sola por causa, con el conteo de las que salieron sin sugerencia ---------

Abierta = tuple[str, Mapping[str, Any]] | None  # (clave, datos) de la notificación abierta de la pausa


def con_conteo_de_la_pausa(aviso: Causa, abierta: Abierta) -> Causa:
    """El reintento de cada minuto actualiza la notificación de la pausa sin borrar su conteo."""
    if aviso.clave not in CLAVES_LLM_CONFIGURACION or abierta is None:
        return aviso
    return causa_llm_configuracion(aviso.clave, aviso.datos, sin_sugerencia_de_la_pausa(abierta[1]))


def aviso_de_salida_por_pausa(abierta: Abierta, item: ItemCola, proveedor: str = "") -> Causa:
    """Una factura más salió sin sugerencia por la pausa: suma 1 al conteo de la notificación de la pausa."""
    if abierta is None:  # ya no está abierta (p. ej., el ADMIN la atendió a mano): una notificación por factura
        configuracion = f"La cola del LLM estuvo en pausa por la configuración {_del_proveedor(proveedor)}."
        motivo = f"{configuracion} {item.ultimo_error or ''}".strip()
        return causa_llm_sin_sugerencia(item.transaccion_id, item.numero_factura, motivo, None)
    clave, datos = abierta
    return causa_llm_configuracion(clave, datos, sin_sugerencia_de_la_pausa(datos) + 1)
