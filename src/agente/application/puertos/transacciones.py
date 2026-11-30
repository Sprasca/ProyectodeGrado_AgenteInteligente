"""Puerto de las transacciones: lo que se guarda de cada factura clasificada y su trazabilidad."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Protocol

from ...domain.asiento import Partida
from ...domain.documento import DocumentoOriginal, DocumentoRegistrado
from ...domain.enums import (
    CanalRecepcion,
    EstadoTransaccion,
    TipoEvento,
)
from ...domain.resultado import ResultadoClasificacion
from ...domain.transacciones import CriteriosBusqueda


@dataclass(frozen=True)
class TransaccionRegistrada:
    """Transacción tal como quedó guardada, con sus partidas y el detalle por línea."""

    id: uuid.UUID
    numero_factura: str
    fecha: date
    nit_adquirente: str
    valor_total: Decimal
    estado: EstadoTransaccion
    confianza: Decimal
    reglas_aplicadas: tuple[str, ...]
    motivos_alerta: tuple[str, ...]
    detalle_lineas: tuple[dict[str, Any], ...]
    partidas: tuple[Partida, ...]
    creado_en: datetime | None = None
    # Lo que propuso el agente antes de la corrección del contador (None si nunca se corrigió).
    asiento_propuesto: tuple[Partida, ...] | None = None
    corregido_en: datetime | None = None
    cufe: str | None = None
    # Reporte diario vigente (RF06). Con reporte, la transacción no se puede corregir ni rechazar.
    reporte_id: uuid.UUID | None = None
    # Jornada a la que pertenece (fijada al recibirla con la HORA_CIERRE vigente, en hora de Colombia).
    fecha_jornada: date | None = None
    # Tiempos de la clasificación, en milisegundos (RF03; menos de 3 s).
    duracion_clasificacion_ms: int | None = None
    duracion_llm_ms: int | None = None
    duracion_embeddings_ms: int | None = None
    duracion_cola_ms: int | None = None  # espera en la cola del LLM (None si no hizo cola)

@dataclass(frozen=True)
class EventoTransaccion:
    """Un hecho de la transacción (no repudio). usuario_id es None en los eventos automáticos."""

    id: int
    transaccion_id: uuid.UUID
    tipo: TipoEvento
    usuario_id: int | None
    fecha: datetime | None
    motivo: str | None = None
    antes: dict[str, Any] | None = None
    despues: dict[str, Any] | None = None

class RepositorioTransacciones(Protocol):
    def guardar(
        self,
        resultado: ResultadoClasificacion,
        *,
        usuario_id: int | None = None,
        documento: DocumentoOriginal | None = None,
        canal: CanalRecepcion | None = None,
    ) -> uuid.UUID:
        """
        Registra el resultado, el documento original y los eventos RECIBIDA (de usuario_id, que es
        None en la recepción automática, y con el canal de llegada) y CLASIFICADA (automático).
        FacturaDuplicadaError si el número, el CUFE o el SHA-256 del documento ya existen.
        """
        ...

    def documento(self, id_transaccion: uuid.UUID) -> DocumentoOriginal | None:
        """El archivo original, o None si no se guardó. TransaccionNoEncontradaError si no existe."""
        ...

    def documento_registrado(self, sha256: str) -> DocumentoRegistrado | None:
        """La transacción que ya tiene un documento con ese SHA-256 (con su nombre y canal), o None."""
        ...

    def obtener(self, id_transaccion: uuid.UUID) -> TransaccionRegistrada | None: ...

    def listar(self, estado: EstadoTransaccion | None = None) -> list[TransaccionRegistrada]: ...

    def buscar(self, criterios: CriteriosBusqueda, limite: int | None = None) -> list[TransaccionRegistrada]:
        """Las que cumplen todos los criterios (RF08), en el orden de listar(); a lo sumo `limite`."""
        ...

    def aprobar(
        self, id_transaccion: uuid.UUID, *, usuario_id: int | None = None, motivo: str | None = None
    ) -> TransaccionRegistrada:
        """EN_ALERTA con partidas → APROBADA_CONTADOR, con evento APROBADA. Si no, TransicionInvalidaError."""
        ...

    def corregir(
        self,
        id_transaccion: uuid.UUID,
        partidas: Sequence[Partida],
        *,
        motivo: str,
        usuario_id: int | None = None,
    ) -> TransaccionRegistrada:
        """
        Reemplaza las partidas (validadas) y pasa a CORREGIDA_CONTADOR, con evento CORREGIDA.
        Con reporte vigente (RF06) no se corrige: TransicionInvalidaError.
        Exige un motivo de al menos 10 caracteres (MotivoInvalidoError).

        Antes guarda en asiento_propuesto las partidas del agente (solo si aún no hay una
        propuesta guardada, para no perder la original) y marca corregido_en.
        """
        ...

    def rechazar(
        self, id_transaccion: uuid.UUID, *, motivo: str, usuario_id: int | None = None
    ) -> TransaccionRegistrada:
        """
        EN_ALERTA o APROBADA_AUTOMATICA → RECHAZADA (estado final), con evento RECHAZADA.
        Exige un motivo de al menos 10 caracteres. Desde otro estado, o con reporte vigente (RF06):
        TransicionInvalidaError.
        """
        ...

    def eventos(self, id_transaccion: uuid.UUID) -> list[EventoTransaccion]:
        """Eventos de la transacción, del más antiguo al más reciente. TransaccionNoEncontradaError si no existe."""
        ...
