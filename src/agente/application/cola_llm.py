"""Trabajador de la cola del LLM (RF03).

Las facturas que necesitan al LLM quedan EN_COLA_LLM al recibirlas (la API responde enseguida). Este trabajador
las atiende una a una, en orden de llegada:

- Corre como un hilo en la API (lifespan) y en el vigilante (scripts/recibir_facturas.py). Basta que uno de los
  dos procesos esté corriendo para que la cola avance; si corren los dos, el candado consultivo de la base hace
  que solo uno trabaje a la vez (infrastructure/db/cola_llm.py) y FOR UPDATE SKIP LOCKED impide que dos procesen
  la misma factura.
- Sin reintentos del SDK de Groq: con 429 espera lo que indica Groq (o una espera creciente); con 401 (clave
  inválida) o 404 model_not_found (modelo inexistente) pausa la cola completa y vuelve a probar cada minuto,
  releyendo el .env (la clave o el modelo arreglados se toman sin reiniciar).
- Límite por factura: COLA_LLM_MAX_MINUTOS desde su primer intento (esperar el turno no cuenta), o desde el
  inicio de la pausa (o su llegada, si fue después) mientras la cola esté en pausa por configuración, para todas
  a la vez; o COLA_LLM_MAX_INTENTOS fallos (el 401 y el 404 no cuentan). Al superarlo, la factura queda EN_ALERTA sin
  sugerencia y se avisa al ADMIN (LLM_NO_DISPONIBLE).
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Protocol

from ..config import Settings, get_settings
from ..domain.cola_llm import (
    ESPERA_SIN_TRABAJO_S,
    Desenlace,
    ItemCola,
    Paso,
    PoliticaCola,
    Reintentar,
    Terminar,
    espera_creciente,
    motivo_de_vencimiento,
    motivo_por_intentos,
    ms_en_cola,
    vencida,
)
from ..domain.notificaciones import (
    Causa,
    causa_llm_clave_invalida,
    causa_llm_modelo_no_disponible,
    causa_llm_sin_sugerencia,
)
from ..domain.resultado import ResultadoClasificacion
from ..infrastructure.dian.documentos import leer_documento
from ..infrastructure.llm.groq_cliente import (
    ConfiguracionGroqInvalida,
    ErrorGroq,
    LimiteGroq,
    ModeloGroqNoDisponible,
)
from .clasificar_con_nlp import catalogo_por_defecto, clasificar_sin_sugerencia
from .registrar_documento import clasificar_documento

log = logging.getLogger("agente.cola_llm")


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


Clasificador = Callable[[ItemCola], ResultadoClasificacion]


def _clasificar_con_llm(item: ItemCola) -> ResultadoClasificacion:
    return clasificar_documento(item.contenido, item.tipo, usar_nlp=True, relanzar_llm=True)


def sin_sugerencia(item: ItemCola, ahora: datetime, motivo: str, por_pausa: bool = False) -> Terminar:
    """
    Sale de la cola EN_ALERTA, sin sugerencia, con el motivo. Aviso técnico al ADMIN: uno por factura si salió
    por sus propios límites; si salió por la pausa, suma en la notificación de la pausa (una sola por causa).
    """
    resultado = clasificar_sin_sugerencia(leer_documento(item.contenido, item.tipo), catalogo_por_defecto(), motivo)
    resultado = replace(resultado, tiempos=replace(resultado.tiempos, cola_ms=ms_en_cola(item, ahora)))
    log.error("La factura %s salió de la cola del LLM sin sugerencia: %s", item.numero_factura, motivo)
    if por_pausa:
        return Terminar(resultado, por_pausa=True)
    aviso = causa_llm_sin_sugerencia(item.transaccion_id, item.numero_factura, motivo, None)
    return Terminar(resultado, (aviso,))


def _aviso_de_configuracion(exc: ConfiguracionGroqInvalida, item: ItemCola) -> Causa:
    if isinstance(exc, ModeloGroqNoDisponible):
        return causa_llm_modelo_no_disponible(exc.modelo, str(exc), item.numero_factura)
    return causa_llm_clave_invalida(str(exc), item.numero_factura)


def atender_item(
    item: ItemCola,
    ahora: datetime,
    politica: PoliticaCola,
    clasificar: Clasificador = _clasificar_con_llm,
    al_rechazar_clave: Callable[[], None] = get_settings.cache_clear,
) -> Desenlace:
    """Un intento con la cabeza de la cola. Nunca lanza un ErrorGroq: lo convierte en el desenlace."""
    if vencida(item, ahora, politica):
        por_pausa = item.pausa_desde is not None  # suma en la notificación de la pausa, no crea una por factura
        return sin_sugerencia(item, ahora, motivo_de_vencimiento(item, politica), por_pausa=por_pausa)
    try:
        resultado = clasificar(item)
    except ConfiguracionGroqInvalida as exc:
        # Clave inválida (401) o modelo inexistente (404): pausa de la cola completa (la cabeza espera y las demás
        # detrás de ella). No cuenta como intento.
        al_rechazar_clave()  # el siguiente intento vuelve a leer GROQ_API_KEY y GROQ_MODELO del .env
        log.error("La configuración de Groq no sirve: la cola del LLM queda en pausa (%s).", exc)
        proximo = ahora + timedelta(seconds=politica.pausa_clave_invalida_s)
        aviso = _aviso_de_configuracion(exc, item)
        return Reintentar(proximo, str(exc), False, (aviso,), pausa_cola=True)
    except ErrorGroq as exc:
        intentos = item.intentos + 1
        if intentos >= politica.max_intentos:
            return sin_sugerencia(item, ahora, motivo_por_intentos(intentos, str(exc)))
        indicada = exc.espera if isinstance(exc, LimiteGroq) else None
        espera = indicada if indicada is not None else espera_creciente(intentos)
        log.warning(
            "Cola del LLM: la factura %s espera %.1f s (intento %d de %d): %s",
            item.numero_factura,
            espera,
            intentos,
            politica.max_intentos,
            exc,
        )
        respondio = isinstance(exc, LimiteGroq)  # un 429 prueba que la clave y el modelo sirven
        return Reintentar(ahora + timedelta(seconds=espera), str(exc), True, groq_respondio=respondio)
    tiempos = replace(resultado.tiempos, cola_ms=ms_en_cola(item, ahora)) if resultado.tiempos else None
    return Terminar(replace(resultado, tiempos=tiempos), groq_respondio=True)


def politica_desde(settings: Settings) -> PoliticaCola:
    return PoliticaCola(settings.cola_llm_max_minutos, settings.cola_llm_max_intentos)


class TrabajadorColaLLM:
    def __init__(
        self,
        cola: ColaLLM,
        politica: PoliticaCola,
        atender: Callable[[ItemCola, datetime], Desenlace] | None = None,
        reloj: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.cola = cola
        self.politica = politica
        self._atender = atender or (lambda item, ahora: atender_item(item, ahora, politica))
        self._reloj = reloj

    def paso(self) -> Paso:
        """Una vuelta. Un error inesperado queda en el log y como intento fallido de la cabeza."""
        ahora = self._reloj()
        try:
            return self.cola.atender_siguiente(ahora, self._atender, self.politica)
        except Exception as exc:
            log.exception("Cola del LLM: error inesperado al atender la cabeza de la cola.")
            cabeza = self.cola.cabeza()
            if cabeza is None:
                return Paso(False, ESPERA_SIN_TRABAJO_S)
            espera = espera_creciente(cabeza.intentos + 1)
            self.cola.registrar_falla(
                cabeza.transaccion_id, f"Error inesperado: {exc}", ahora + timedelta(seconds=espera), ahora
            )
            return Paso(False, espera)

    def vaciar(self, dormir: Callable[[float], object], detener: threading.Event | None = None) -> int:
        """Atiende hasta que la cola quede vacía (o se pida detener). Devuelve cuántas salieron."""
        atendidas = 0
        while self.cola.pendientes() and not (detener is not None and detener.is_set()):
            paso = self.paso()
            atendidas += paso.atendida
            if not paso.atendida:
                dormir(paso.espera)
        return atendidas

    def ejecutar(self, detener: threading.Event) -> None:
        log.info("Trabajador de la cola del LLM iniciado.")
        while not detener.is_set():
            try:
                paso = self.paso()
            except Exception:  # p. ej. la base no responde
                log.exception("Cola del LLM: la vuelta falló.")
                paso = Paso(False, ESPERA_SIN_TRABAJO_S)
            if not paso.atendida:
                detener.wait(paso.espera)
        log.info("Trabajador de la cola del LLM detenido.")


def trabajador_por_defecto(settings: Settings | None = None) -> TrabajadorColaLLM:
    from ..infrastructure.db.cola_llm import ColaLLMSQL
    from ..infrastructure.db.session import fabrica_compartida

    settings = settings or get_settings()
    return TrabajadorColaLLM(ColaLLMSQL(fabrica_compartida()), politica_desde(settings))


def iniciar_trabajador(settings: Settings | None = None) -> tuple[threading.Thread, threading.Event] | None:
    """Hilo del trabajador (API y vigilante). None si COLA_LLM_TRABAJADOR=false."""
    settings = settings or get_settings()
    if not settings.cola_llm_trabajador:
        return None
    detener = threading.Event()
    hilo = threading.Thread(
        target=trabajador_por_defecto(settings).ejecutar, args=(detener,), name="cola-llm", daemon=True
    )
    hilo.start()
    return hilo, detener
