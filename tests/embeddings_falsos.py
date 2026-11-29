"""Generador de embeddings FALSO y determinista para las pruebas (nunca se descarga el modelo real).

Bolsa de palabras normalizadas (sin tildes, minúsculas) repartidas en 384 dimensiones por un hash estable y
normalizada: dos textos que comparten palabras tienen similitud alta; sin palabras en común, cercana a 0.
"""

import hashlib
import math
from collections.abc import Sequence

from agente.domain.puc import palabras
from agente.infrastructure.conocimiento.embeddings import DIMENSIONES, ErrorEmbeddings


def vector_falso(texto: str) -> list[float]:
    v = [0.0] * DIMENSIONES
    for palabra in palabras(texto):
        indice = int.from_bytes(hashlib.sha256(palabra.encode()).digest()[:4], "big") % DIMENSIONES
        v[indice] += 1.0
    norma = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / norma for x in v]


class EmbeddingsFalsos:
    def __init__(self, modelo: str = "falso/bolsa-de-palabras", falla: bool = False) -> None:
        self.modelo = modelo
        self.falla = falla
        self.llamadas: list[list[str]] = []

    def vectores(self, textos: Sequence[str]) -> list[list[float]]:
        self.llamadas.append(list(textos))
        if self.falla:
            raise ErrorEmbeddings("modelo de embeddings no disponible (prueba)")
        return [vector_falso(t) for t in textos]
