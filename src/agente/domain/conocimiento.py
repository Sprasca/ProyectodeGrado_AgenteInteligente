"""Base de conocimiento del PUC (RF03 paso 1; RF05 paso 4: "los fragmentos del PUC consultados").

Un fragmento por cuenta del catálogo, armado SOLO con texto existente: el código, el nombre oficial y la
descripción y la dinámica del Decreto 2650 (data/puc/descripciones_puc.csv, extraídas palabra por palabra),
más el nombre en el catálogo y las descripciones y palabras clave de las reglas activas de esa cuenta (lo que
mantiene el contador). Nada se redacta. Si una cuenta no tiene texto oficial, el fragmento lleva lo demás.

De la dinámica se excluyen los ítems sobre ajustes por inflación: el artículo 7 del Decreto 1536 de 2007 derogó
la reexpresión de cifras por ajustes integrales por inflación (nota de vigencia en el CSV). El CSV conserva el
texto completo; solo cambia lo que se indexa.

La huella (SHA-256 del texto y del modelo de embeddings) dice si el vector está al día: si cambia la cuenta,
su texto oficial, una de sus reglas o el modelo, el fragmento se vuelve a vectorizar.
"""

from __future__ import annotations

import hashlib
import re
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


# Un ítem de la dinámica empieza con su letra: "a ", "b.", "b)", "a.)", "G ". Las demás líneas lo continúan.
_INICIO_ITEM = re.compile(r"^[A-Za-z](?:\.\)|[.)])?\s")
_AJUSTE_POR_INFLACION = re.compile(r"\bajustes?\s+por\s+inflaci[oó]n\b", re.IGNORECASE)


def items_vigentes(texto: str) -> list[str]:
    """Los ítems de una dinámica, sin los de ajustes por inflación (derogados por el Decreto 1536 de 2007)."""
    items: list[list[str]] = []
    for linea in (linea.strip() for linea in texto.splitlines()):
        if not linea:
            continue
        if _INICIO_ITEM.match(linea) or not items:
            items.append([linea])
        else:
            items[-1].append(linea)
    unidos = (" ".join(partes) for partes in items)
    return [item for item in unidos if not _AJUSTE_POR_INFLACION.search(item)]


def _items(texto: str) -> str:
    return "; ".join(items_vigentes(texto))


def texto_fragmento(codigo: str, catalogo: CatalogoPUC, oficial: TextoOficial | None) -> str:
    cuenta = catalogo.obtener(codigo)
    partes = [f"Cuenta {codigo}: {oficial.nombre_oficial if oficial and oficial.nombre_oficial else cuenta.nombre}."]
    if oficial and oficial.nombre_oficial and oficial.nombre_oficial.casefold() != cuenta.nombre.casefold():
        partes.append(f"Nombre en el catálogo: {cuenta.nombre}.")
    if oficial and oficial.descripcion:
        de_la_cuenta = f" (de la cuenta {oficial.descripcion_de_la_cuenta})" if oficial.descripcion_de_la_cuenta else ""
        partes.append(f"Descripción{de_la_cuenta}: {oficial.descripcion}")
    if oficial and (items := _items(oficial.dinamica_creditos)):
        partes.append(f"Dinámica, créditos: {items}")
    if oficial and (items := _items(oficial.dinamica_debitos)):
        partes.append(f"Dinámica, débitos: {items}")
    if oficial and (items := _items(oficial.dinamica_sin_columna)):
        partes.append(f"Dinámica: {items}")
    for regla in sorted((r for r in catalogo.reglas if r.cuenta_ingreso == codigo), key=lambda r: r.codigo):
        descripcion = f"{regla.descripcion}. " if regla.descripcion else ""
        partes.append(f"Regla {regla.codigo}: {descripcion}Palabras clave: {', '.join(regla.palabras_clave)}.")
    return "\n".join(partes)


def texto_para_llm(codigo: str, catalogo: CatalogoPUC, oficial: TextoOficial | None) -> str:
    """
    Lo que recibe el LLM de cada cuenta recuperada: código, nombre oficial (o el del catálogo si no hay texto
    oficial) y descripción. Sin la dinámica ni las reglas, para gastar menos tokens; el fragmento completo
    queda en la evidencia.
    """
    cuenta = catalogo.obtener(codigo)
    texto = f"Cuenta {codigo}: {oficial.nombre_oficial if oficial and oficial.nombre_oficial else cuenta.nombre}."
    if oficial and oficial.descripcion:
        de_la_cuenta = f" (de la cuenta {oficial.descripcion_de_la_cuenta})" if oficial.descripcion_de_la_cuenta else ""
        texto += f" Descripción{de_la_cuenta}: {oficial.descripcion}"
    return texto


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
