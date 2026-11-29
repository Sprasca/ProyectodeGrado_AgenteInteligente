"""Puertos de la base de conocimiento del PUC (RF03): embeddings, búsqueda por similitud e indexación."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Protocol

from ...domain.conocimiento import FragmentoRecuperado, TextoOficial


class ErrorEmbeddings(Exception):
    """El modelo de embeddings no se pudo cargar o falló al vectorizar."""

class GeneradorEmbeddings(Protocol):
    modelo: str

    def vectores(self, textos: Sequence[str]) -> list[list[float]]:
        """Un vector de DIMENSIONES por texto. ErrorEmbeddings si falla."""
        ...


@dataclass(frozen=True)
class ResumenIndexacion:
    modelo: str
    vectorizados: tuple[str, ...]  # cuentas cuyo fragmento se (re)vectorizó
    al_dia: int

class BaseConocimiento(Protocol):
    def buscar(self, vector: Sequence[float], k: int, cuentas: Iterable[str]) -> list[FragmentoRecuperado]:
        """Los k fragmentos más parecidos entre esas cuentas, del más al menos parecido."""
        ...


class RepositorioConocimiento(Protocol):
    def indexar(
        self, generador: GeneradorEmbeddings, oficiales: dict[str, TextoOficial], *, forzar: bool = False
    ) -> ResumenIndexacion:
        """Vectoriza los fragmentos que faltan o cuya huella cambió (con forzar, todos)."""
        ...

