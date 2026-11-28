"""Lectura de data/puc/descripciones_puc.csv (texto oficial del Decreto 2650, ver scripts/extraer_puc_oficial.py)."""

from __future__ import annotations

import csv
from pathlib import Path

from ...domain.conocimiento import TextoOficial


def cargar_textos_oficiales(ruta: Path) -> dict[str, TextoOficial]:
    """Código → texto oficial. Sin el archivo, ninguno (los fragmentos llevan solo el catálogo y las reglas)."""
    if not ruta.is_file():
        return {}
    with ruta.open(encoding="utf-8", newline="") as f:
        return {
            fila["codigo"]: TextoOficial(
                codigo=fila["codigo"],
                nombre_oficial=fila.get("nombre_oficial", ""),
                descripcion=fila.get("descripcion", ""),
                dinamica_debitos=fila.get("dinamica_debitos", ""),
                dinamica_creditos=fila.get("dinamica_creditos", ""),
                dinamica_sin_columna=fila.get("dinamica_sin_columna", ""),
                descripcion_de_la_cuenta=fila.get("descripcion_de_la_cuenta", ""),
            )
            for fila in csv.DictReader(f)
        }
