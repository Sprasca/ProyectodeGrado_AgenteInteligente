"""Qué carpetas se pueden usar: las que se procesan a pedido y la que vigila la recepción automática.

- POST /carpeta/procesar: solo carpetas dentro de DIRECTORIO_ENTRADA (carpeta_permitida).
- La carpeta vigilada (RF01): la elige el auxiliar en la interfaz web, siempre dentro de RAIZ_CARPETAS_VIGILADAS
  (el vigilante mueve los archivos de esa carpeta: no puede ser cualquiera del servidor) y nunca la de recibidos
  o la de no recibidos (ni una de sus subcarpetas). Se guarda en la base; el vigilante, que es otro proceso, la
  vuelve a leer en cada revisión y cambia de carpeta sin reiniciarse.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path

from ..config import Settings
from ..domain.errors import CarpetaInvalidaError, RutaNoPermitidaError
from ..domain.recepcion import CarpetaVigilada
from .puertos.recepcion import RepositorioCarpetaVigilada

log = logging.getLogger("agente.recepcion")

# Cuántas subcarpetas muestra el explorador como máximo (una carpeta enorme no bloquea la pantalla).
MAXIMO_SUBCARPETAS = 300


def carpeta_permitida(ruta: str | None, entrada: Path, predeterminada: Path) -> Path:
    """
    Resuelve la carpeta pedida (relativa a DIRECTORIO_ENTRADA o absoluta) siguiendo "..",
    y enlaces simbólicos, y exige que quede DENTRO de DIRECTORIO_ENTRADA.
    Sin ruta se usa la predeterminada (DIRECTORIO_FACTURAS), que también debe quedar dentro.
    """
    raiz = entrada.resolve()
    destino = (raiz / ruta.replace("\\", "/")).resolve() if ruta else predeterminada.resolve()
    if not destino.is_relative_to(raiz):
        raise RutaNoPermitidaError(f"La carpeta {ruta or destino} está fuera del directorio de entrada permitido.")
    return destino


# --- la carpeta vigilada ---------------------------------------------------------------------------------------


@dataclass(frozen=True)
class LimitesCarpetas:
    """Dónde se puede elegir la carpeta vigilada."""

    raiz: Path  # RAIZ_CARPETAS_VIGILADAS
    predeterminada: Path  # DIRECTORIO_ENTRADA: la que se vigila si nunca se eligió otra
    excluidas: tuple[Path, ...]  # recibidos y no recibidos

    @classmethod
    def desde_settings(cls, settings: Settings) -> LimitesCarpetas:
        return cls(
            raiz=settings.raiz_carpetas_vigiladas,
            predeterminada=settings.directorio_entrada,
            excluidas=(settings.directorio_recibidos, settings.directorio_no_recibidos),
        )


def _resolver(ruta: str, limites: LimitesCarpetas) -> Path:
    """La carpeta (absoluta, o relativa a la raíz), resuelta, dentro de la raíz y fuera de las excluidas."""
    raiz = limites.raiz.resolve()
    texto = ruta.strip().replace("\\", "/")
    destino = (raiz / texto).resolve() if texto else raiz
    if not destino.is_relative_to(raiz):
        raise CarpetaInvalidaError(
            [f"La carpeta {ruta.strip()} está fuera de la raíz permitida para la recepción automática ({raiz})."]
        )
    for excluida in limites.excluidas:
        if destino.is_relative_to(excluida.resolve()):
            raise CarpetaInvalidaError(
                [f"La carpeta {destino} es donde la recepción automática deja los archivos procesados: no se vigila."]
            )
    return destino


def carpeta_vigilable(ruta: str, limites: LimitesCarpetas) -> Path:
    """La carpeta elegida, resuelta. CarpetaInvalidaError si está vacía, no existe o no se puede vigilar."""
    if not ruta or not ruta.strip():
        raise CarpetaInvalidaError(["Elija la carpeta que va a vigilar la recepción automática."])
    destino = _resolver(ruta, limites)
    if not destino.is_dir():
        raise CarpetaInvalidaError([f"La carpeta {destino} no existe o no es una carpeta."])
    return destino


def relativa_a_la_raiz(carpeta: Path, limites: LimitesCarpetas) -> str:
    """'' para la raíz; 'sub/otra' para una subcarpeta (con / también en Windows)."""
    relativa = carpeta.resolve().relative_to(limites.raiz.resolve()).as_posix()
    return "" if relativa == "." else relativa


@dataclass(frozen=True)
class Subcarpeta:
    nombre: str
    relativa: str


@dataclass(frozen=True)
class Exploracion:
    """Una carpeta del explorador: dónde está, cómo subir y sus subcarpetas."""

    carpeta: Path
    relativa: str
    padre: str | None  # None en la raíz
    subcarpetas: tuple[Subcarpeta, ...]
    recortada: bool  # tenía más de MAXIMO_SUBCARPETAS


def explorar(relativa: str, limites: LimitesCarpetas) -> Exploracion:
    """
    Las subcarpetas de una carpeta dentro de la raíz, sin las ocultas (.algo) ni la de recibidos o no recibidos.
    CarpetaInvalidaError si está fuera de la raíz o no existe.
    """
    carpeta = carpeta_vigilable(relativa or ".", limites)
    excluidas = [e.resolve() for e in limites.excluidas]
    hijas: list[Subcarpeta] = []
    recortada = False
    try:
        with os.scandir(carpeta) as entradas:
            for entrada in sorted(entradas, key=lambda e: e.name.casefold()):
                if entrada.name.startswith("."):
                    continue
                try:
                    if not entrada.is_dir():
                        continue
                    ruta = Path(entrada.path).resolve()
                except OSError:
                    continue
                if any(ruta.is_relative_to(e) for e in excluidas) or not ruta.is_relative_to(limites.raiz.resolve()):
                    continue
                if len(hijas) == MAXIMO_SUBCARPETAS:
                    recortada = True
                    break
                hijas.append(Subcarpeta(entrada.name, relativa_a_la_raiz(ruta, limites)))
    except OSError as exc:
        raise CarpetaInvalidaError([f"No se pudo leer la carpeta {carpeta}: {exc.strerror or exc}."]) from exc
    actual = relativa_a_la_raiz(carpeta, limites)
    padre = None if not actual else relativa_a_la_raiz(carpeta.parent, limites)
    return Exploracion(carpeta, actual, padre, tuple(hijas), recortada)


def carpeta_vigilada(repositorio: RepositorioCarpetaVigilada, limites: LimitesCarpetas) -> CarpetaVigilada:
    """La carpeta elegida vigente; sin ninguna, DIRECTORIO_ENTRADA (sin quién ni cuándo)."""
    return repositorio.vigente() or CarpetaVigilada(str(limites.predeterminada.resolve()))


def historial_carpetas(repositorio: RepositorioCarpetaVigilada) -> list[CarpetaVigilada]:
    """Todas las carpetas elegidas con quién y cuándo, de la más reciente a la más antigua."""
    return repositorio.historial()


def cambiar_carpeta_vigilada(
    repositorio: RepositorioCarpetaVigilada, ruta: str, limites: LimitesCarpetas, *, usuario_id: int
) -> CarpetaVigilada:
    """CarpetaInvalidaError si no existe, está fuera de la raíz o es la de recibidos o no recibidos."""
    return repositorio.cambiar(str(carpeta_vigilable(ruta, limites)), usuario_id=usuario_id)


def carpeta_a_vigilar(repositorio: RepositorioCarpetaVigilada, limites: LimitesCarpetas) -> Path:
    """
    La que debe vigilar el vigilante ahora. Si la guardada ya no está permitida (p. ej. cambió la raíz), deja un
    ERROR y vigila DIRECTORIO_ENTRADA. Que no exista NO la descarta: el vigilante avisa que el directorio no está
    disponible y lo retoma cuando vuelva (RF01 3.a). Un error de la base se propaga: el vigilante sigue con la que
    tenía.
    """
    vigente = repositorio.vigente()
    if vigente is None:
        return limites.predeterminada
    try:
        return _resolver(vigente.ruta, limites)
    except CarpetaInvalidaError as exc:
        log.error(
            "La carpeta vigilada guardada no se puede usar (%s). Se vigila %s.", exc.errores[0], limites.predeterminada
        )
        return limites.predeterminada
