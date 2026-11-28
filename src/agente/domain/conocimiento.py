"""Base de conocimiento del PUC (RF03 paso 1; RF05 paso 4: "los fragmentos del PUC consultados").

Un fragmento por cuenta del catálogo, armado SOLO con texto existente: el código, el nombre oficial y la
descripción y la dinámica del Decreto 2650 (data/puc/descripciones_puc.csv, extraídas palabra por palabra),
más el nombre en el catálogo y las descripciones y palabras clave de las reglas activas de esa cuenta (lo que
mantiene el contador). Nada se redacta. Si una cuenta no tiene texto oficial, el fragmento lleva lo demás.

La huella (SHA-256 del texto y del modelo de embeddings) dice si el vector está al día: si cambia la cuenta,
su texto oficial, una de sus reglas o el modelo, el fragmento se vuelve a vectorizar.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable
from dataclasses import dataclass

from .puc import CatalogoPUC


@dataclass(frozen=True)
class TextoOficial:
    """Una fila de data/puc/descripciones_puc.csv."""

    codigo: str
    nombre_oficial: str
    descripcion: str
    dinamica_debitos: str
    dinamica_creditos: str
    dinamica_sin_columna: str = ""
    descripcion_de_la_cuenta: str = ""  # la descripción es de su cuenta de 4 dígitos


@dataclass(frozen=True)
class FragmentoPUC:
    codigo: str
    texto: str


@dataclass(frozen=True)
class FragmentoRecuperado:
    """Un fragmento consultado para una línea, con su similitud (coseno, de -1 a 1)."""

    codigo: str
    texto: str
    similitud: float


def _items(texto: str) -> str:
    return "; ".join(item.strip() for item in texto.splitlines() if item.strip())


def texto_fragmento(codigo: str, catalogo: CatalogoPUC, oficial: TextoOficial | None) -> str:
    cuenta = catalogo.obtener(codigo)
    partes = [f"Cuenta {codigo}: {oficial.nombre_oficial if oficial and oficial.nombre_oficial else cuenta.nombre}."]
    if oficial and oficial.nombre_oficial and oficial.nombre_oficial.casefold() != cuenta.nombre.casefold():
        partes.append(f"Nombre en el catálogo: {cuenta.nombre}.")
    if oficial and oficial.descripcion:
        de_la_cuenta = f" (de la cuenta {oficial.descripcion_de_la_cuenta})" if oficial.descripcion_de_la_cuenta else ""
        partes.append(f"Descripción{de_la_cuenta}: {oficial.descripcion}")
    if oficial and oficial.dinamica_creditos:
        partes.append(f"Dinámica, créditos: {_items(oficial.dinamica_creditos)}")
    if oficial and oficial.dinamica_debitos:
        partes.append(f"Dinámica, débitos: {_items(oficial.dinamica_debitos)}")
    if oficial and oficial.dinamica_sin_columna:
        partes.append(f"Dinámica: {_items(oficial.dinamica_sin_columna)}")
    for regla in sorted((r for r in catalogo.reglas if r.cuenta_ingreso == codigo), key=lambda r: r.codigo):
        descripcion = f"{regla.descripcion}. " if regla.descripcion else ""
        partes.append(f"Regla {regla.codigo}: {descripcion}Palabras clave: {', '.join(regla.palabras_clave)}.")
    return "\n".join(partes)


def fragmentos(catalogo: CatalogoPUC, oficiales: dict[str, TextoOficial]) -> list[FragmentoPUC]:
    """Uno por cuenta del catálogo, en orden de código."""
    return [
        FragmentoPUC(c.codigo, texto_fragmento(c.codigo, catalogo, oficiales.get(c.codigo)))
        for c in sorted(catalogo.cuentas, key=lambda c: c.codigo)
    ]


def huella(texto: str, modelo: str) -> str:
    return hashlib.sha256(f"{modelo}\n{texto}".encode()).hexdigest()


def cuentas_de_ingreso(catalogo: CatalogoPUC) -> set[str]:
    """Las candidatas para una línea de venta: cuentas de clase 4 y naturaleza CREDITO (como las reglas)."""
    return {c.codigo for c in catalogo.cuentas if c.clase == "4" and c.naturaleza.value == "CREDITO"}


def similitud_coseno(a: Iterable[float], b: Iterable[float]) -> float:
    a, b = list(a), list(b)
    producto = sum(x * y for x, y in zip(a, b, strict=True))
    norma = (sum(x * x for x in a) ** 0.5) * (sum(y * y for y in b) ** 0.5)
    return producto / norma if norma else 0.0
