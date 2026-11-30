"""Cola del LLM en memoria, sobre RepositorioMemoria. SOLO para pruebas; misma interfaz que ColaLLMSQL."""

import uuid
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timedelta

from repositorio_memoria import RepositorioMemoria

from agente.domain.cola_llm import (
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
            fila.pausa_desde,
        )

    def _inicio_de_pausa(self) -> datetime | None:
        return min((f.pausa_desde for f in self.repo.cola.values() if f.pausa_desde), default=None)

    def atender_siguiente(
        self, ahora: datetime, atender: Callable[[ItemCola, datetime], Desenlace], politica: PoliticaCola
    ) -> Paso:
        if self.ocupada:
            return Paso(False, ESPERA_SIN_TRABAJO_S)
        inicio = self._inicio_de_pausa()
        if inicio is not None:
            # Las que llegaron durante la pausa cuentan desde su llegada (o el inicio de la pausa, si es después).
            motivo = next(f.ultimo_error for f in self.repo.cola.values() if f.pausa_desde)
            for fila in self.repo.cola.values():
                if fila.pausa_desde is None:
                    fila.pausa_desde, fila.ultimo_error = max(fila.encolada_en, inicio), motivo
            umbral = ahora - timedelta(minutes=politica.max_minutos)
            vencidas = [i for i, f in self.repo.cola.items() if f.pausa_desde <= umbral]
            for id_ in vencidas:
                item = self._item(id_)
                self._guardar(id_, item, atender(item, ahora), ahora)
            if vencidas:
                return Paso(True, 0)
        id_ = self._cabeza_id()
        if id_ is None:
            return Paso(False, ESPERA_SIN_TRABAJO_S)
        item = self._item(id_)
        if item.proximo_intento_en > ahora and not vencida(item, ahora, politica):
            return self._esperar(item, ahora, politica)
        fila = self.repo.cola[id_]
        if fila.primer_intento_en is None:  # desde aquí corre COLA_LLM_MAX_MINUTOS
            fila.primer_intento_en = ahora
            item = replace(item, primer_intento_en=ahora)
        desenlace = atender(item, ahora)
        self._guardar(id_, item, desenlace, ahora)
        if isinstance(desenlace, Reintentar):
            return self._esperar(self._item(id_), ahora, politica)
        return Paso(True, 0)

    def _esperar(self, cabeza: ItemCola, ahora: datetime, politica: PoliticaCola) -> Paso:
        hasta = hasta_cuando_espera(cabeza, politica)
        inicio = self._inicio_de_pausa()
        if inicio is not None:
            hasta = min(hasta, inicio + timedelta(minutes=politica.max_minutos))
        return Paso(False, max(0.05, (hasta - ahora).total_seconds()))

    def _guardar(self, id_: uuid.UUID, item: ItemCola, desenlace: Desenlace, ahora: datetime) -> None:
        notificaciones = self.repo.notificaciones
        for aviso in desenlace.avisos:
            if notificaciones is not None:
                abierta = notificaciones.abierta(aviso.tipo, (aviso.clave,))
                notificaciones.notificar(con_conteo_de_la_pausa(aviso, abierta))
        if desenlace.llm_respondio:
            for fila in self.repo.cola.values():
                if fila.pausa_desde is not None and fila.primer_intento_en is not None:
                    fila.primer_intento_en += max(timedelta(0), ahora - fila.pausa_desde)
                fila.pausa_desde = None
            if notificaciones is not None:
                for clave in CLAVES_LLM_CONFIGURACION:
                    notificaciones.atender_causa(
                        TipoNotificacion.LLM_NO_DISPONIBLE, clave, resolucion_llm_disponible(desenlace.proveedor_llm)
                    )
        if isinstance(desenlace, Reintentar):
            fila = self.repo.cola[id_]
            fila.intentos += 1 if desenlace.cuenta_como_intento else 0
            fila.proximo_intento_en = desenlace.proximo_intento_en
            fila.ultimo_error = desenlace.error
            if desenlace.pausa_cola:
                for otra in self.repo.cola.values():
                    if otra.pausa_desde is None:
                        otra.pausa_desde, otra.ultimo_error = max(otra.encolada_en, ahora), desenlace.error
            return
        despues = datos_clasificacion(desenlace.resultado) | {"cola_llm": datos_de_cola(item)}
        self.repo.terminar_en_cola(id_, desenlace.resultado, despues)
        if isinstance(desenlace, Terminar) and desenlace.por_pausa and notificaciones is not None:
            abierta = notificaciones.abierta(TipoNotificacion.LLM_NO_DISPONIBLE, CLAVES_LLM_CONFIGURACION)
            notificaciones.notificar(aviso_de_salida_por_pausa(abierta, item, desenlace.proveedor_llm))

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
