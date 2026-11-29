"""Base de conocimiento en memoria: para FUENTE_CATALOGO=csv (sin base de datos) y para las pruebas.

Vectoriza todos los fragmentos del catálogo la primera vez que se consulta y busca por similitud del coseno.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from ...domain.conocimiento import FragmentoRecuperado, TextoOficial, fragmentos, similitud_coseno
from ...domain.puc import CatalogoPUC
from .embeddings import GeneradorEmbeddings


class BaseConocimientoMemoria:
    def __init__(
        self, catalogo: CatalogoPUC, oficiales: dict[str, TextoOficial], generador: GeneradorEmbeddings
    ) -> None:
        self._fragmentos = fragmentos(catalogo, oficiales)
        self._generador = generador
        self._vectores: dict[str, list[float]] | None = None

    def _indice(self) -> dict[str, list[float]]:
        if self._vectores is None:
            vectores = self._generador.vectores([f.texto for f in self._fragmentos])
            self._vectores = {f.codigo: v for f, v in zip(self._fragmentos, vectores, strict=True)}
        return self._vectores

    def buscar(self, vector: Sequence[float], k: int, cuentas: Iterable[str]) -> list[FragmentoRecuperado]:
        cuentas = set(cuentas)
        indice = self._indice()
        encontrados = [
            FragmentoRecuperado(f.codigo, f.texto, round(similitud_coseno(vector, indice[f.codigo]), 4))
            for f in self._fragmentos
            if f.codigo in cuentas
        ]
        encontrados.sort(key=lambda f: (-f.similitud, f.codigo))
        return encontrados[:k]
