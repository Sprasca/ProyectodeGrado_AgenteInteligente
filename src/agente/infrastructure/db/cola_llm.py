"""Cola del LLM en PostgreSQL (tabla cola_llm).

Bloqueo, en cada vuelta del trabajador (una transacción de base de datos):
1. pg_try_advisory_xact_lock(CANDADO_COLA_LLM): un solo trabajador activo a la vez, aunque corran la API y el
   vigilante. Si otro lo tiene, esta vuelta no hace nada. El candado se libera solo al terminar la transacción
   (COMMIT, ROLLBACK o caída del proceso): una caída nunca deja la cola trabada.
2. SELECT ... ORDER BY orden LIMIT 1 FOR UPDATE SKIP LOCKED: la cabeza de la cola, bloqueada; dos
   trabajadores nunca procesan la misma factura.
3. Groq se consulta dentro de esa transacción (como mucho GROQ_TIMEOUT); el desenlace (transacción clasificada,
   evento CLASIFICADA, notificaciones y borrado de la fila, o la próxima espera) se guarda en el mismo COMMIT.
Las esperas (429, espera creciente, pausa por clave o modelo inválidos) nunca ocurren con la transacción abierta:
quedan en proximo_intento_en y el trabajador duerme fuera de ella. primer_intento_en se fija en el primer intento:
desde ahí corre COLA_LLM_MAX_MINUTOS.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, selectinload, sessionmaker

from ...domain.cola_llm import (
    ESPERA_SIN_TRABAJO_S,
    Desenlace,
    ItemCola,
    Paso,
    PoliticaCola,
    Reintentar,
    Terminar,
    aviso_de_salida_por_pausa,
    con_conteo_de_la_pausa,
    hasta_cuando_espera,
    vencida,
)
from ...domain.enums import EstadoTransaccion, TipoDocumento, TipoEvento, TipoNotificacion
from ...domain.notificaciones import (
    CLAVES_LLM_CONFIGURACION,
    Causa,
    causa_transaccion_en_alerta,
    resolucion_llm_disponible,
)
from .conexion import transaccion_bd
from .models import ColaLLMModel, DocumentoModel, TransaccionModel
from .notificaciones import abierta_en_sesion, atender_en_sesion, notificar_en_sesion
from .transacciones import a_registro, aplicar_clasificacion, datos_clasificacion, nuevo_evento

_PAUSA = (TipoNotificacion.LLM_NO_DISPONIBLE, CLAVES_LLM_CONFIGURACION)  # la notificación de la pausa

# Clave del candado consultivo de la cola (pg_try_advisory_xact_lock): un número fijo de la aplicación.
CANDADO_COLA_LLM = 6_100_301


def datos_de_cola(item: ItemCola) -> dict:
    primer = item.primer_intento_en.isoformat() if item.primer_intento_en else None
    return {
        "encolada_en": item.encolada_en.isoformat(),
        "primer_intento_en": primer,
        "pausa_desde": item.pausa_desde.isoformat() if item.pausa_desde else None,
        "intentos": item.intentos,
        "ultimo_error": item.ultimo_error,
    }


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
            primer_intento_en=fila.primer_intento_en,
            pausa_desde=fila.pausa_desde,
        )

    def atender_siguiente(
        self, ahora: datetime, atender: Callable[[ItemCola, datetime], Desenlace], politica: PoliticaCola
    ) -> Paso:
        with transaccion_bd(self._fabrica) as sesion:
            if not sesion.scalar(select(func.pg_try_advisory_xact_lock(CANDADO_COLA_LLM))):
                return Paso(False, ESPERA_SIN_TRABAJO_S)  # otro proceso está atendiendo la cola
            limite_de_pausa = self._marcar_llegadas_en_pausa(sesion, politica)
            # En pausa, el límite se revisa para TODA la cola: las vencidas salen juntas, en esta misma vuelta.
            if limite_de_pausa is not None and limite_de_pausa <= ahora:
                umbral = ahora - timedelta(minutes=politica.max_minutos)
                vencidas = sesion.scalars(
                    select(ColaLLMModel)
                    .where(ColaLLMModel.pausa_desde <= umbral)
                    .order_by(ColaLLMModel.orden)
                    .with_for_update(skip_locked=True)
                ).all()
                for fila in vencidas:
                    item = self._item(sesion, fila)
                    self._guardar(sesion, fila, item, atender(item, ahora), ahora)
                if vencidas:
                    return Paso(True, 0)
            fila = sesion.scalars(
                select(ColaLLMModel).order_by(ColaLLMModel.orden).limit(1).with_for_update(skip_locked=True)
            ).first()
            if fila is None:
                return Paso(False, ESPERA_SIN_TRABAJO_S)
            item = self._item(sesion, fila)
            if item.proximo_intento_en > ahora and not vencida(item, ahora, politica):
                return self._esperar(sesion, item, ahora, politica)
            if fila.primer_intento_en is None:  # desde aquí corre COLA_LLM_MAX_MINUTOS
                fila.primer_intento_en = ahora
                item = replace(item, primer_intento_en=ahora)
            desenlace = atender(item, ahora)
            self._guardar(sesion, fila, item, desenlace, ahora)
            if isinstance(desenlace, Reintentar):
                sesion.flush()
                sesion.refresh(fila)
                return self._esperar(sesion, self._item(sesion, fila), ahora, politica)
            return Paso(True, 0)

    def _marcar_llegadas_en_pausa(self, sesion: Session, politica: PoliticaCola) -> datetime | None:
        """
        Si la cola está en pausa, las facturas que llegaron durante ella cuentan su límite desde su llegada (o desde
        el inicio de la pausa, si es más reciente). Devuelve el límite de pausa más próximo (None: sin pausa).
        """
        inicio = sesion.scalar(select(func.min(ColaLLMModel.pausa_desde)))
        if inicio is None:
            return None
        motivo = sesion.scalar(
            select(ColaLLMModel.ultimo_error)
            .where(ColaLLMModel.pausa_desde.is_not(None))
            .order_by(ColaLLMModel.orden)
            .limit(1)
        )
        sesion.execute(
            update(ColaLLMModel)
            .where(ColaLLMModel.pausa_desde.is_(None))
            .values(pausa_desde=func.greatest(ColaLLMModel.encolada_en, inicio), ultimo_error=motivo)
        )
        return inicio + timedelta(minutes=politica.max_minutos)

    def _esperar(self, sesion: Session, cabeza: ItemCola, ahora: datetime, politica: PoliticaCola) -> Paso:
        """Hasta el próximo intento de la cabeza, su límite o el límite de pausa más próximo de la cola."""
        hasta = hasta_cuando_espera(cabeza, politica)
        inicio_pausa = sesion.scalar(select(func.min(ColaLLMModel.pausa_desde)))
        if inicio_pausa is not None:
            hasta = min(hasta, inicio_pausa + timedelta(minutes=politica.max_minutos))
        return Paso(False, max(0.05, (hasta - ahora).total_seconds()))

    def _guardar(
        self, sesion: Session, fila: ColaLLMModel, item: ItemCola, desenlace: Desenlace, ahora: datetime
    ) -> None:
        """El desenlace de un intento, en la misma transacción de la vuelta."""
        for aviso in desenlace.avisos:
            notificar_en_sesion(sesion, self._con_conteo_de_la_pausa(sesion, aviso))
        if desenlace.llm_respondio:
            # La clave y el modelo sirven: termina la pausa. No gastó nada del límite desde el primer intento: este se
            # corre lo que duró la pausa.
            en_pausa = sesion.scalars(select(ColaLLMModel).where(ColaLLMModel.pausa_desde.is_not(None))).all()
            for otra in en_pausa:
                if otra.primer_intento_en is not None:
                    otra.primer_intento_en += max(timedelta(0), ahora - otra.pausa_desde)
                otra.pausa_desde = None
            for clave in CLAVES_LLM_CONFIGURACION:
                atender_en_sesion(
                    sesion,
                    TipoNotificacion.LLM_NO_DISPONIBLE,
                    clave,
                    resolucion_llm_disponible(desenlace.proveedor_llm),
                )
        if isinstance(desenlace, Reintentar):
            fila.intentos += 1 if desenlace.cuenta_como_intento else 0
            fila.proximo_intento_en = desenlace.proximo_intento_en
            fila.ultimo_error = desenlace.error
            if desenlace.pausa_cola:
                # Empieza la pausa (si no estaba): gasta el límite de toda la cola desde ahora.
                sesion.flush()
                sesion.execute(
                    update(ColaLLMModel)
                    .where(ColaLLMModel.pausa_desde.is_(None))
                    .values(
                        pausa_desde=func.greatest(ColaLLMModel.encolada_en, ahora),
                        ultimo_error=desenlace.error,
                    )
                )
            return
        t = sesion.get(TransaccionModel, item.transaccion_id, options=[selectinload(TransaccionModel.partidas)])
        aplicar_clasificacion(t, desenlace.resultado)
        despues = datos_clasificacion(desenlace.resultado) | {"cola_llm": datos_de_cola(item)}
        sesion.add(nuevo_evento(t.id, TipoEvento.CLASIFICADA, None, despues=despues))
        sesion.delete(fila)
        sesion.flush()
        if isinstance(desenlace, Terminar) and desenlace.por_pausa:
            notificar_en_sesion(
                sesion, aviso_de_salida_por_pausa(abierta_en_sesion(sesion, *_PAUSA), item, desenlace.proveedor_llm)
            )
        if t.estado == EstadoTransaccion.EN_ALERTA.value:
            # Recién ahora: mientras estuvo en la cola no hubo notificación al contador ni al auxiliar.
            notificar_en_sesion(sesion, causa_transaccion_en_alerta(a_registro(t)))

    @staticmethod
    def _con_conteo_de_la_pausa(sesion: Session, aviso: Causa) -> Causa:
        return con_conteo_de_la_pausa(aviso, abierta_en_sesion(sesion, aviso.tipo, (aviso.clave,)))

    def registrar_falla(
        self, transaccion_id: uuid.UUID, error: str, proximo_intento_en: datetime, ahora: datetime
    ) -> None:
        with transaccion_bd(self._fabrica) as sesion:
            fila = sesion.get(ColaLLMModel, transaccion_id, with_for_update=True)
            if fila is not None:
                fila.intentos += 1
                fila.ultimo_error = error
                fila.proximo_intento_en = proximo_intento_en
                # El intento fallido se deshizo con su transacción: también fue su primer intento.
                fila.primer_intento_en = fila.primer_intento_en or ahora

    def cabeza(self) -> ItemCola | None:
        with transaccion_bd(self._fabrica) as sesion:
            fila = sesion.scalars(select(ColaLLMModel).order_by(ColaLLMModel.orden).limit(1)).first()
            return self._item(sesion, fila) if fila is not None else None

    def pendientes(self) -> int:
        with transaccion_bd(self._fabrica) as sesion:
            return sesion.scalar(select(func.count()).select_from(ColaLLMModel)) or 0
