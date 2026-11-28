"""Cola del LLM en PostgreSQL (tabla cola_llm).

Bloqueo, en cada vuelta del trabajador (una transacción de base de datos):
1. pg_try_advisory_xact_lock(CANDADO_COLA_LLM): un solo trabajador activo a la vez, aunque corran la API y el
   vigilante. Si otro lo tiene, esta vuelta no hace nada. El candado se libera solo al terminar la transacción
   (COMMIT, ROLLBACK o caída del proceso): una caída nunca deja la cola trabada.
2. SELECT ... ORDER BY orden LIMIT 1 FOR UPDATE SKIP LOCKED: la cabeza de la cola, bloqueada; dos
   trabajadores nunca procesan la misma factura.
3. Groq se consulta dentro de esa transacción (como mucho GROQ_TIMEOUT); el desenlace (transacción clasificada,
   evento CLASIFICADA, notificaciones y borrado de la fila, o la próxima espera) se guarda en el mismo COMMIT.
Las esperas (429, espera creciente, pausa por clave inválida) nunca ocurren con la transacción abierta: quedan
en proximo_intento_en y el trabajador duerme fuera de ella.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload, sessionmaker

from ...domain.cola_llm import (
    ESPERA_SIN_TRABAJO_S,
    Desenlace,
    ItemCola,
    Paso,
    PoliticaCola,
    Reintentar,
    limite_en_cola,
    vencida,
)
from ...domain.enums import EstadoTransaccion, TipoDocumento, TipoEvento, TipoNotificacion
from ...domain.notificaciones import (
    CLAVE_LLM_CLAVE_INVALIDA,
    causa_transaccion_en_alerta,
    resolucion_llm_disponible,
)
from .conexion import transaccion_bd
from .models import ColaLLMModel, DocumentoModel, TransaccionModel
from .notificaciones import atender_en_sesion, notificar_en_sesion
from .transacciones import a_registro, aplicar_clasificacion, datos_clasificacion, nuevo_evento

# Clave del candado consultivo de la cola (pg_try_advisory_xact_lock): un número fijo de la aplicación.
CANDADO_COLA_LLM = 6_100_301


def datos_de_cola(item: ItemCola) -> dict:
    return {"encolada_en": item.encolada_en.isoformat(), "intentos": item.intentos, "ultimo_error": item.ultimo_error}


class ColaLLMSQL:
    def __init__(self, fabrica: sessionmaker[Session]) -> None:
        self._fabrica = fabrica

    def _item(self, sesion: Session, fila: ColaLLMModel) -> ItemCola:
        t = sesion.get(TransaccionModel, fila.transaccion_id)
        documento = sesion.scalar(select(DocumentoModel).where(DocumentoModel.transaccion_id == fila.transaccion_id))
        if documento is None:
            raise RuntimeError(f"La transacción {fila.transaccion_id} está en la cola sin su documento original.")
        return ItemCola(
            transaccion_id=fila.transaccion_id,
            numero_factura=t.numero_factura,
            encolada_en=fila.encolada_en,
            intentos=fila.intentos,
            proximo_intento_en=fila.proximo_intento_en,
            ultimo_error=fila.ultimo_error,
            contenido=documento.contenido,
            tipo=TipoDocumento(documento.tipo),
        )

    def atender_siguiente(
        self, ahora: datetime, atender: Callable[[ItemCola, datetime], Desenlace], politica: PoliticaCola
    ) -> Paso:
        with transaccion_bd(self._fabrica) as sesion:
            if not sesion.scalar(select(func.pg_try_advisory_xact_lock(CANDADO_COLA_LLM))):
                return Paso(False, ESPERA_SIN_TRABAJO_S)  # otro proceso está atendiendo la cola
            fila = sesion.scalars(
                select(ColaLLMModel)
                .order_by(ColaLLMModel.orden)
                .limit(1)
                .with_for_update(skip_locked=True)
            ).first()
            if fila is None:
                return Paso(False, ESPERA_SIN_TRABAJO_S)
            item = self._item(sesion, fila)
            if item.proximo_intento_en > ahora and not vencida(item, ahora, politica):
                hasta = min(item.proximo_intento_en, limite_en_cola(item, politica))
                return Paso(False, max(0.05, (hasta - ahora).total_seconds()))
            desenlace = atender(item, ahora)
            for aviso in desenlace.avisos:
                notificar_en_sesion(sesion, aviso)
            if isinstance(desenlace, Reintentar):
                fila.intentos += 1 if desenlace.cuenta_como_intento else 0
                fila.proximo_intento_en = desenlace.proximo_intento_en
                fila.ultimo_error = desenlace.error
                return Paso(False, max(0.05, (desenlace.proximo_intento_en - ahora).total_seconds()))
            t = sesion.get(TransaccionModel, item.transaccion_id, options=[selectinload(TransaccionModel.partidas)])
            aplicar_clasificacion(t, desenlace.resultado)
            despues = datos_clasificacion(desenlace.resultado) | {"cola_llm": datos_de_cola(item)}
            sesion.add(nuevo_evento(t.id, TipoEvento.CLASIFICADA, None, despues=despues))
            sesion.delete(fila)
            sesion.flush()
            if t.estado == EstadoTransaccion.EN_ALERTA.value:
                # Recién ahora: mientras estuvo en la cola no hubo notificación al contador ni al auxiliar.
                notificar_en_sesion(sesion, causa_transaccion_en_alerta(a_registro(t)))
            if desenlace.groq_respondio:
                atender_en_sesion(
                    sesion, TipoNotificacion.LLM_NO_DISPONIBLE, CLAVE_LLM_CLAVE_INVALIDA, resolucion_llm_disponible()
                )
            return Paso(True, 0)

    def registrar_falla(self, transaccion_id: uuid.UUID, error: str, proximo_intento_en: datetime) -> None:
        with transaccion_bd(self._fabrica) as sesion:
            fila = sesion.get(ColaLLMModel, transaccion_id, with_for_update=True)
            if fila is not None:
                fila.intentos += 1
                fila.ultimo_error = error
                fila.proximo_intento_en = proximo_intento_en

    def cabeza(self) -> ItemCola | None:
        with transaccion_bd(self._fabrica) as sesion:
            fila = sesion.scalars(
                select(ColaLLMModel).order_by(ColaLLMModel.orden).limit(1)
            ).first()
            return self._item(sesion, fila) if fila is not None else None

    def pendientes(self) -> int:
        with transaccion_bd(self._fabrica) as sesion:
            return sesion.scalar(select(func.count()).select_from(ColaLLMModel)) or 0
