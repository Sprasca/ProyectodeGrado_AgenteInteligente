"""Puerto de la cola persistente del LLM (RF03)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Protocol

from ...domain.cola_llm import Desenlace, ItemCola, Paso, PoliticaCola


class ColaLLM(Protocol):
    def atender_siguiente(
        self, ahora: datetime, atender: Callable[[ItemCola, datetime], Desenlace], politica: PoliticaCola
    ) -> Paso:
        """
        Toma la cabeza de la cola (si ningún otro trabajador está activo) y, si ya le toca o venció su límite,
        aplica atender(...) y guarda el desenlace en una sola transacción. Si no, devuelve cuánto esperar.
        """
        ...

    def registrar_falla(self, transaccion_id, error: str, proximo_intento_en: datetime, ahora: datetime) -> None:
        """Un error inesperado al atender la factura: cuenta como intento y espera (nunca traba la cola)."""
        ...

    def cabeza(self) -> ItemCola | None: ...

    def pendientes(self) -> int: ...
