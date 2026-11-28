"""Embeddings locales para la base de conocimiento del PUC (RAG con pgvector).

Modelo por defecto: sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2 con fastembed (ONNX, sin
PyTorch): 384 dimensiones, unos 0,22 GB que se descargan la primera vez a EMBEDDINGS_CACHE. Se carga una
sola vez por proceso (generador_por_defecto) y se puede precalentar al arrancar.

Las pruebas automáticas nunca lo descargan: usan un generador falso y determinista.
"""

from __future__ import annotations

import threading
from collections.abc import Sequence
from functools import lru_cache
from pathlib import Path
from typing import Protocol

DIMENSIONES = 384


class ErrorEmbeddings(Exception):
    """El modelo de embeddings no se pudo cargar o falló al vectorizar."""


class GeneradorEmbeddings(Protocol):
    modelo: str

    def vectores(self, textos: Sequence[str]) -> list[list[float]]:
        """Un vector de DIMENSIONES por texto. ErrorEmbeddings si falla."""
        ...


class EmbeddingsFastembed:
    def __init__(self, modelo: str, cache: Path) -> None:
        self.modelo = modelo
        self.cache = cache
        self._motor = None
        self._candado = threading.Lock()

    def _cargar(self):
        with self._candado:
            if self._motor is None:
                try:
                    from fastembed import TextEmbedding

                    self.cache.mkdir(parents=True, exist_ok=True)
                    self._motor = TextEmbedding(model_name=self.modelo, cache_dir=str(self.cache))
                except Exception as exc:  # descarga, archivo dañado, modelo desconocido...
                    raise ErrorEmbeddings(f"No se pudo cargar el modelo de embeddings {self.modelo}: {exc}") from exc
            return self._motor

    def precalentar(self) -> None:
        """Carga el modelo y vectoriza un texto, para que la primera clasificación no pague la carga."""
        self.vectores(["precalentamiento"])

    def vectores(self, textos: Sequence[str]) -> list[list[float]]:
        if not textos:
            return []
        motor = self._cargar()
        try:
            return [list(map(float, v)) for v in motor.embed(list(textos))]
        except Exception as exc:
            raise ErrorEmbeddings(f"Falló el modelo de embeddings {self.modelo}: {exc}") from exc


@lru_cache
def generador_por_defecto() -> EmbeddingsFastembed:
    """El de EMBEDDINGS_MODELO, uno por proceso (el modelo se carga al primer uso o al precalentar)."""
    from ...config import get_settings

    settings = get_settings()
    return EmbeddingsFastembed(settings.embeddings_modelo, settings.embeddings_cache)
