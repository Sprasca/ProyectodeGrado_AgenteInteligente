"""El proceso del vigilante (lo arranca scripts/recibir_facturas.py).

Recepción automática de facturas (RF01): vigila DIRECTORIO_ENTRADA y procesa cada XML o PDF nuevo.

La carpeta vigilada se elige en la interfaz web (Cargar facturas) y se guarda en la base: el proceso la consulta en
cada revisión y cambia de carpeta sin reiniciarse. Sin ninguna elegida, vigila DIRECTORIO_ENTRADA.

Cada factura pasa por el mismo flujo de la carga por la API (clasificación híbrida y persistencia),
con canal "carpeta" y sin usuario. Los archivos procesados van a DIRECTORIO_RECIBIDOS y los que
fallan a DIRECTORIO_NO_RECIBIDOS, con un <archivo>.motivo.json.

El mismo proceso hace el cierre diario programado (RF06): un solo intento a la HORA_CIERRE de Colombia
(guardada en la base: GET/PUT /reportes/horario), o al arrancar si esa hora ya pasó y la jornada no tiene
cierre ni un intento registrado. Si no puede cerrar, registra la alerta técnica JORNADA_SIN_CIERRE.

También corre el trabajador de la cola del LLM (las facturas EN_COLA_LLM, en orden de llegada). La API corre
otro; basta uno de los dos procesos para que la cola avance, y el candado de la base deja trabajar a uno solo.
Con --una-vez, después de recibir lo pendiente atiende la cola hasta vaciarla.

Uso (los mismos comandos de siempre):
    uv run python scripts/recibir_facturas.py               # vigila y hace el cierre diario, hasta Ctrl+C
    uv run python scripts/recibir_facturas.py --una-vez     # procesa lo pendiente y termina (sin cierre)
    uv run python scripts/recibir_facturas.py --sin-nlp     # solo reglas, sin consultar a Groq
    uv run python scripts/recibir_facturas.py --sin-cierre  # vigila sin hacer el cierre diario
"""

import argparse
import logging
import signal
import threading
import time
from collections.abc import Callable

from ...application.cierre import CierreProgramado
from ...application.cola_llm import iniciar_trabajador
from ...application.conocimiento import IndexacionPeriodica, precalentar_en_segundo_plano
from ...application.recepcion import ConfiguracionRecepcion, ReceptorFacturas
from ...composicion import (
    CatalogoNoArrancaError,
    carpeta_a_vigilar_por_defecto,
    cierre_por_defecto,
    despachador_por_defecto,
    indexacion_por_defecto,
    receptor_por_defecto,
    trabajador_por_defecto,
    verificar_catalogo_al_arrancar,
)
from ...config import get_settings
from .vigilante import VigilanteEntrada, observador_segun


def construir_receptor(usar_nlp: bool = True) -> ReceptorFacturas:
    return receptor_por_defecto(ConfiguracionRecepcion.desde_settings(get_settings()), usar_nlp)


def notificaciones_por_defecto():
    from ...composicion import repositorio_notificaciones

    return repositorio_notificaciones()


def main(argv: list[str] | None = None, crear_cierre: Callable[[], CierreProgramado] | None = None) -> int:
    """crear_cierre: el cierre programado (por defecto, el de la raíz de composición)."""
    parser = argparse.ArgumentParser(description="Recepción automática de facturas desde DIRECTORIO_ENTRADA.")
    parser.add_argument("--una-vez", action="store_true", help="procesa los archivos pendientes y termina")
    parser.add_argument("--sin-nlp", action="store_true", help="clasifica solo con reglas (no consulta a Groq)")
    parser.add_argument("--intervalo", type=float, default=5.0, help="segundos entre revisiones del directorio")
    parser.add_argument("--sin-cierre", action="store_true", help="no hace el cierre diario programado (HORA_CIERRE)")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        verificar_catalogo_al_arrancar()
    except CatalogoNoArrancaError as exc:
        logging.getLogger("agente.recepcion").error("%s", exc)
        return 1
    receptor = construir_receptor(usar_nlp=not args.sin_nlp)
    settings = get_settings()
    crear_observador = observador_segun(settings)
    if settings.vigilante_sondeo:
        logging.getLogger("agente.recepcion").info(
            "La carpeta se observa por sondeo cada %g s (VIGILANTE_SONDEO).", settings.vigilante_sondeo_segundos
        )

    if args.una_vez:
        vigilante = VigilanteEntrada(
            receptor,
            intervalo=args.intervalo,
            carpeta=carpeta_a_vigilar_por_defecto(),
            crear_observador=crear_observador,
        )
        vigilante.revisar()
        procesados = vigilante.atender_cola()
        logging.getLogger("agente.recepcion").info("Procesados %d archivos pendientes.", procesados)
        if not args.sin_nlp:
            atendidas = trabajador_por_defecto().vaciar(time.sleep)
            logging.getLogger("agente.cola_llm").info("Cola del LLM vacía: %d factura(s) atendida(s).", atendidas)
        return 0

    tareas = []
    if not args.sin_cierre:
        cierre = (crear_cierre or cierre_por_defecto)()
        logging.getLogger("agente.reportes").info(
            "Cierre diario programado a la HORA_CIERRE guardada en la base (hora de Colombia)."
        )
        tareas.append(cierre.revisar)
    if not args.sin_nlp:
        precalentar_en_segundo_plano(settings)
    # La base de conocimiento del PUC se mantiene al día (cuentas, reglas o textos que cambien), cada minuto.
    tareas.append(IndexacionPeriodica(indexacion_por_defecto(settings), intervalo=60).revisar)
    if settings.correo_activo:
        tareas.append(despachador_por_defecto(settings).revisar)
        logging.getLogger("agente.notificaciones").info(
            "Notificaciones por correo activas (SMTP %s:%s).", settings.smtp_host, settings.smtp_puerto
        )
    vigilante = VigilanteEntrada(
        receptor,
        intervalo=args.intervalo,
        crear_observador=crear_observador,
        tareas=tareas,
        notificaciones=notificaciones_por_defecto(),
        carpeta=carpeta_a_vigilar_por_defecto(),
    )
    detener = threading.Event()
    signal.signal(signal.SIGINT, lambda *_: detener.set())
    signal.signal(signal.SIGTERM, lambda *_: detener.set())
    trabajador = None if args.sin_nlp else iniciar_trabajador(settings)
    try:
        vigilante.ejecutar(detener)
    finally:
        if trabajador is not None:
            hilo, detener_trabajador = trabajador
            detener_trabajador.set()
            hilo.join(timeout=15)
    return 0
