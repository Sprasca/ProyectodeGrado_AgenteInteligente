"""Cola del LLM en memoria, sobre RepositorioMemoria. SOLO para pruebas; misma interfaz que ColaLLMSQL."""

import uuid
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime

from repositorio_memoria import RepositorioMemoria

from agente.domain.cola_llm import (
    ESPERA_SIN_TRABAJO_S,
    Desenlace,
    ItemCola,
    Paso,
    PoliticaCola,
    Reintentar,
    hasta_cuando_espera,
    vencida,
)
from agente.domain.enums import TipoNotificacion
from agente.domain.notificaciones import CLAVES_LLM_CONFIGURACION, resolucion_llm_disponible
from agente.infrastructure.db.cola_llm import datos_de_cola
from agente.infrastructure.db.transacciones import datos_clasificacion


class ColaLLMMemoria:
    def __init__(self, repo: RepositorioMemoria) -> None:
        self.repo = repo
        self.ocupada = False  # simula otro trabajador con el candado de la cola

    def _cabeza_id(self) -> uuid.UUID | None:
        # El diccionario conserva el orden de inserción: el de llegada (como la columna orden en SQL).
        return next(iter(self.repo.cola), None)

    def _item(self, id_: uuid.UUID) -> ItemCola:
        fila = self.repo.cola[id_]
        documento = self.repo.documento_original(id_)
        return ItemCola(
            id_,
            self.repo.obtener(id_).numero_factura,
            fila.encolada_en,
            fila.intentos,
            fila.proximo_intento_en,
            fila.ultimo_error,
            documento.contenido,
            documento.tipo,
            fila.primer_intento_en,
        )

    def atender_siguiente(
        self, ahora: datetime, atender: Callable[[ItemCola, datetime], Desenlace], politica: PoliticaCola
    ) -> Paso:
        if self.ocupada:
            return Paso(False, ESPERA_SIN_TRABAJO_S)
        id_ = self._cabeza_id()
        if id_ is None:
            return Paso(False, ESPERA_SIN_TRABAJO_S)
        item = self._item(id_)
        if item.proximo_intento_en > ahora and not vencida(item, ahora, politica):
            hasta = hasta_cuando_espera(item, politica)
            return Paso(False, max(0.05, (hasta - ahora).total_seconds()))
        fila = self.repo.cola[id_]
        if fila.primer_intento_en is None:  # desde aquí corre COLA_LLM_MAX_MINUTOS
            fila.primer_intento_en = ahora
            item = replace(item, primer_intento_en=ahora)
        desenlace = atender(item, ahora)
        notificaciones = self.repo.notificaciones
        for aviso in desenlace.avisos:
            if notificaciones is not None:
                notificaciones.notificar(aviso)
        if isinstance(desenlace, Reintentar):
            fila = self.repo.cola[id_]
            fila.intentos += 1 if desenlace.cuenta_como_intento else 0
            fila.proximo_intento_en = desenlace.proximo_intento_en
            fila.ultimo_error = desenlace.error
            hasta = hasta_cuando_espera(replace(item, proximo_intento_en=desenlace.proximo_intento_en), politica)
            return Paso(False, max(0.05, (hasta - ahora).total_seconds()))
        despues = datos_clasificacion(desenlace.resultado) | {"cola_llm": datos_de_cola(item)}
        self.repo.terminar_en_cola(id_, desenlace.resultado, despues)
        if desenlace.groq_respondio and notificaciones is not None:
            for clave in CLAVES_LLM_CONFIGURACION:
                notificaciones.atender_causa(TipoNotificacion.LLM_NO_DISPONIBLE, clave, resolucion_llm_disponible())
        return Paso(True, 0)

    def registrar_falla(
        self, transaccion_id: uuid.UUID, error: str, proximo_intento_en: datetime, ahora: datetime
    ) -> None:
        fila = self.repo.cola.get(transaccion_id)
        if fila is not None:
            fila.intentos += 1
            fila.ultimo_error = error
            fila.proximo_intento_en = proximo_intento_en
            fila.primer_intento_en = fila.primer_intento_en or ahora

    def cabeza(self) -> ItemCola | None:
        id_ = self._cabeza_id()
        return self._item(id_) if id_ is not None else None

    def pendientes(self) -> int:
        return len(self.repo.cola)
