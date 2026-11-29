"""Puerto de los reportes de transacciones diarias (RF06, RF07) y del generador del archivo."""

from __future__ import annotations

import uuid
from collections.abc import Callable, Sequence
from datetime import date, datetime
from typing import Protocol

from ...domain.enums import EstadoReporte, TipoReporte
from ...domain.reportes import (
    ArchivoExportado,
    EventoReporte,
    ReporteDiario,
    ResumenJornada,
)
from .transacciones import TransaccionRegistrada

GeneradorArchivo = Callable[[ReporteDiario, Sequence[TransaccionRegistrada], int | None, datetime], bytes]

class RepositorioReportes(Protocol):
    def consolidar(
        self,
        *,
        fecha_jornada: date,
        tipo: TipoReporte,
        corte: datetime,
        usuario_id: int | None = None,
    ) -> ReporteDiario:
        """
        RF06: toma las transacciones aprobadas de la jornada que aún no tienen reporte y las consolida en un
        reporte CONSOLIDADO del tipo pedido, con el siguiente número de la jornada (evento CONSOLIDADO;
        CONSOLIDADA en cada transacción). `corte` queda registrado: el momento de consolidar en un PARCIAL,
        la HORA_CIERRE de la jornada en el CIERRE (lo decide el caso de uso).
        - JornadaCerradaError si la jornada ya tiene un cierre vigente.
        - LimiteDeReportesError si es un PARCIAL y ya hay 4 vigentes.
        - ConsolidacionBloqueadaError si hay transacciones EN_ALERTA o EN_COLA_LLM en la jornada.
        - SinTransaccionesError si un PARCIAL quedaría vacío, o si la jornada no tiene nada que cerrar.
        - ConsolidacionInconsistenteError si débitos y créditos no cuadran (no se guarda nada).
        usuario_id es None cuando consolida el cierre programado.
        """
        ...

    def resumen_jornada(self, fecha_jornada: date) -> ResumenJornada:
        """Reportes vigentes, alertas pendientes y transacciones aprobadas sin reporte de la jornada."""
        ...

    def obtener(self, id_reporte: uuid.UUID) -> ReporteDiario | None: ...

    def listar(self, estado: EstadoReporte | None = None, fecha_jornada: date | None = None) -> list[ReporteDiario]:
        """Del más reciente al más antiguo."""
        ...

    def eventos(self, id_reporte: uuid.UUID) -> list[EventoReporte]:
        """Cambios de estado, del más antiguo al más reciente. ReporteNoEncontradoError si no existe."""
        ...

    def exportar(self, id_reporte: uuid.UUID, *, usuario_id: int | None, generar: GeneradorArchivo) -> ReporteDiario:
        """
        RF07: el contador autoriza y, en el mismo paso y en la misma transacción de base de datos, se genera el
        archivo, se guarda en la base y el reporte pasa a EXPORTADO, con el autor, la fecha y hora y el SHA-256
        del archivo (evento EXPORTADO; EXPORTADA en cada transacción, con el usuario que exportó).
        - TransicionInvalidaError si no está CONSOLIDADO (un EXPORTADO no se exporta dos veces) o si
          alguna de sus transacciones no está aprobada.
        - ExportacionFallidaError si `generar` falla (también si el XML no cumple el esquema XSD): el reporte
          sigue CONSOLIDADO, sin archivo (anomalía 4).
        """
        ...

    def archivo(self, id_reporte: uuid.UUID) -> ArchivoExportado | None:
        """El XML exportado, o None si el reporte no se ha exportado. ReporteNoEncontradoError si no existe."""
        ...

    def anular(self, id_reporte: uuid.UUID, *, motivo: str, usuario_id: int | None) -> ReporteDiario:
        """
        Ampliación del manual: CONSOLIDADO → ANULADO, con motivo obligatorio (MotivoInvalidoError) y evento
        ANULADO. Sus transacciones quedan libres (reporte_id NULL, evento LIBERADA) para corregirse y
        consolidarse de nuevo; el reporte conserva su lista de transacciones y sus totales.
        TransicionInvalidaError si no está CONSOLIDADO (un EXPORTADO nunca se anula) o si es un PARCIAL de una
        jornada con cierre vigente. Anular el CIERRE reabre la jornada.
        """
        ...
