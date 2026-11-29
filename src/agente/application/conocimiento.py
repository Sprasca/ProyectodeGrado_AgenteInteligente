"""Indexación de la base de conocimiento del PUC (RF03): mantener al día los vectores de cada cuenta.

Se indexa con scripts/indexar_puc.py, al sembrar (scripts/sembrar_puc.py) y, para lo que cambie después
(una cuenta nueva por la API, una regla editada por el contador, un texto oficial nuevo), con la revisión
periódica del vigilante (scripts/recibir_facturas.py). Solo se vectoriza lo que cambió (huella).
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable

from ..config import Settings
from ..infrastructure.conocimiento.embeddings import ErrorEmbeddings, GeneradorEmbeddings
from ..infrastructure.conocimiento.textos_oficiales import cargar_textos_oficiales
from ..infrastructure.db.conocimiento import RepositorioConocimientoSQL, ResumenIndexacion
from ..infrastructure.db.transacciones import RepositorioNoDisponibleError

log = logging.getLogger("agente.conocimiento")


def indexar(
    repositorio: RepositorioConocimientoSQL, generador: GeneradorEmbeddings, settings: Settings, *, forzar=False
) -> ResumenIndexacion:
    resumen = repositorio.indexar(generador, cargar_textos_oficiales(settings.descripciones_puc), forzar=forzar)
    if resumen.vectorizados:
        log.info(
            "Base de conocimiento: %d fragmento(s) vectorizado(s) con %s (%s); %d al día; %d en total.",
            len(resumen.vectorizados),
            resumen.modelo,
            ", ".join(resumen.vectorizados),
            resumen.al_dia,
            len(resumen.vectorizados) + resumen.al_dia,
        )
    return resumen


class IndexacionPeriodica:
    """Tarea del vigilante: cada `intervalo` segundos indexa lo que haya cambiado. Nunca detiene el proceso."""

    def __init__(
        self,
        indexar_ahora: Callable[[], object],
        intervalo: float = 60.0,
        reloj: Callable[[], float] = time.monotonic,
    ) -> None:
        self._indexar = indexar_ahora
        self.intervalo = intervalo
        self._reloj = reloj
        self._ultima: float | None = None

    def revisar(self) -> bool:
        ahora = self._reloj()
        if self._ultima is not None and ahora - self._ultima < self.intervalo:
            return False
        self._ultima = ahora
        try:
            self._indexar()
        except (ErrorEmbeddings, RepositorioNoDisponibleError) as exc:
            log.error("No se pudo actualizar la base de conocimiento del PUC: %s", exc)
        return True


def precalentar_en_segundo_plano(settings: Settings) -> threading.Thread | None:
    """
    Carga el modelo de embeddings una vez por proceso, en un hilo, para que la primera clasificación no pague la
    carga (y no supere los 3 s). Con PRECALENTAR_EMBEDDINGS=false no hace nada. Si falla, queda un ERROR y la
    primera línea que lo necesite quedará en alerta con el motivo.
    """
    if not settings.precalentar_embeddings:
        return None
    from ..infrastructure.conocimiento.embeddings import generador_por_defecto

    def precalentar() -> None:
        inicio = time.perf_counter()
        try:
            generador_por_defecto().precalentar()
        except ErrorEmbeddings as exc:
            log.error("No se pudo precalentar el modelo de embeddings: %s", exc)
            return
        log.info("Modelo de embeddings listo en %d ms.", round((time.perf_counter() - inicio) * 1000))

    hilo = threading.Thread(target=precalentar, name="precalentar-embeddings", daemon=True)
    hilo.start()
    return hilo


def indexacion_por_defecto(settings: Settings) -> Callable[..., ResumenIndexacion]:
    """indexar(forzar=False) sobre PostgreSQL (DATABASE_URL) con el modelo de EMBEDDINGS_MODELO."""
    from ..infrastructure.conocimiento.embeddings import generador_por_defecto
    from ..infrastructure.db.session import fabrica_compartida

    def indexar_ahora(forzar: bool = False) -> ResumenIndexacion:
        generador = generador_por_defecto()
        repositorio = RepositorioConocimientoSQL(fabrica_compartida(), generador.modelo)
        return indexar(repositorio, generador, settings, forzar=forzar)

    return indexar_ahora
