"""Lectura de data/puc/descripciones_puc.csv (texto oficial del Decreto 2650, ver scripts/extraer_puc_oficial.py).

Junto a él, data/puc/correspondencia_decreto.csv (codigo, corresponde, motivo) corrige la decisión automática
de si el texto del decreto corresponde a la cuenta del catálogo del experto (ver corresponde_al_decreto).
"""

from __future__ import annotations

import csv
from pathlib import Path

from ...domain.conocimiento import TextoOficial

ARCHIVO_CORRESPONDENCIA = "correspondencia_decreto.csv"


def cargar_correspondencia(ruta: Path) -> dict[str, bool]:
    """Código → corresponde (si/no). Sin el archivo, ninguna excepción."""
    if not ruta.is_file():
        return {}
    with ruta.open(encoding="utf-8", newline="") as f:
        return {fila["codigo"].strip(): fila["corresponde"].strip().lower() == "si" for fila in csv.DictReader(f)}


def cargar_textos_oficiales(ruta: Path) -> dict[str, TextoOficial]:
    """Código → texto oficial. Sin el archivo, ninguno (los fragmentos llevan solo el catálogo y las reglas)."""
    if not ruta.is_file():
        return {}
    excepciones = cargar_correspondencia(ruta.with_name(ARCHIVO_CORRESPONDENCIA))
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
                existe_en_decreto=fila.get("existe_en_decreto", "si") != "no",
                nombre_de_la_cuenta=fila.get("nombre_de_la_cuenta", ""),
                corresponde=excepciones.get(fila["codigo"]),
            )
            for fila in csv.DictReader(f)
        }
