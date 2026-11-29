"""Extrae del Decreto 2650 de 1993 (gestor normativo de la CREG) el texto oficial de las cuentas del catálogo.

Genera data/puc/descripciones_puc.csv con el nombre oficial, la descripción y la dinámica (débitos y créditos)
de las cuentas de data/puc/cuentas_ventas.csv, más 2408 y 1355. El texto sale de la página palabra por
palabra: nada se redacta ni se completa. Lo que no aparece queda vacío y se informa.

La página y sus notas de vigencia se guardan en data/puc/fuente_oficial/ (fuera de git), para repetir la
extracción sin internet con --sin-internet.

Uso:
    uv run python scripts/extraer_puc_oficial.py                 # descarga y extrae
    uv run python scripts/extraer_puc_oficial.py --sin-internet  # usa la copia guardada
"""

from __future__ import annotations

import argparse
import csv
import sys
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

from agente.infrastructure.conocimiento.decreto_2650 import (
    COLUMNAS,
    URL_DECRETO,
    URL_NOTAS,
    analizar,
    decodificar,
    fila_csv,
)

RAIZ = Path(__file__).resolve().parents[1]
CUENTAS = RAIZ / "data" / "puc" / "cuentas_ventas.csv"
SALIDA = RAIZ / "data" / "puc" / "descripciones_puc.csv"
FUENTE = RAIZ / "data" / "puc" / "fuente_oficial"
ADICIONALES = ("2408", "1355")  # el IVA por pagar del decreto y los anticipos (para la Fase 6B)


def descargar(url: str, destino: Path) -> bytes:
    pedido = urllib.request.Request(url, headers={"User-Agent": "agente-puc/extraccion-decreto-2650"})
    with urllib.request.urlopen(pedido, timeout=60) as respuesta:
        datos = respuesta.read()
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_bytes(datos)
    return datos


def codigos_a_extraer(cuentas_csv: Path) -> tuple[list[str], dict[str, str]]:
    with cuentas_csv.open(encoding="utf-8", newline="") as f:
        nuestros = {fila["codigo"]: fila["nombre"] for fila in csv.DictReader(f)}
    return list(nuestros) + [c for c in ADICIONALES if c not in nuestros], nuestros


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--sin-internet", action="store_true", help="usa la copia guardada en data/puc/fuente_oficial/")
    parser.add_argument("--salida", type=Path, default=SALIDA)
    args = parser.parse_args(argv)

    pagina_local, notas_local = FUENTE / "decreto_2650_1993.htm", FUENTE / "decreto_2650_1993.js"
    if args.sin_internet:
        if not pagina_local.is_file():
            print(f"No hay copia guardada en {pagina_local}. Ejecute sin --sin-internet.", file=sys.stderr)
            return 1
        pagina, notas = pagina_local.read_bytes(), notas_local.read_bytes() if notas_local.is_file() else b""
    else:
        pagina, notas = descargar(URL_DECRETO, pagina_local), descargar(URL_NOTAS, notas_local)
    fecha = datetime.fromtimestamp(pagina_local.stat().st_mtime, UTC).date().isoformat()

    texto_pagina, codificacion = decodificar(pagina)
    texto_notas, _ = decodificar(notas)
    decreto = analizar(texto_pagina, texto_notas)
    codigos, nuestros = codigos_a_extraer(CUENTAS)
    filas = [fila_csv(c, decreto, fecha) for c in codigos]

    with args.salida.open("w", encoding="utf-8", newline="") as f:
        escritor = csv.DictWriter(f, fieldnames=COLUMNAS)
        escritor.writeheader()
        escritor.writerows(filas)

    print(f"Página: {URL_DECRETO} ({codificacion}, {len(pagina)} bytes, descargada el {fecha}).")
    print(f"Catálogo del decreto: {len(decreto.catalogo)} códigos; descripciones: {len(decreto.secciones)} cuentas.")
    print(f"CSV: {args.salida} ({len(filas)} cuentas).\n")
    print("| Código | Nombre en cuentas_ventas.csv | Nombre oficial | Existe en el decreto |")
    print("|---|---|---|---|")
    for fila in filas:
        print(f"| {fila['codigo']} | {nuestros.get(fila['codigo'], '(no está)')} | {fila['nombre_oficial']} | "
              f"{fila['existe_en_decreto']} |")
    no_existen = [f["codigo"] for f in filas if f["existe_en_decreto"] == "no"]
    sin_descripcion = [f["codigo"] for f in filas if not f["descripcion"]]
    con_notas = [f["codigo"] for f in filas if f["notas_vigencia"]]
    sin_columna = [f["codigo"] for f in filas if f["dinamica_sin_columna"]]
    print(f"\nNo existen en el catálogo del decreto: {', '.join(no_existen) or 'ninguno'}.")
    print(f"Sin descripción (ni la propia ni la de su cuenta de 4 dígitos): {', '.join(sin_descripcion) or 'ninguno'}.")
    print(f"Con notas de vigencia o modificaciones: {', '.join(con_notas) or 'ninguno'}.")
    print(f"Con ítems de la dinámica que no se pueden asignar a una columna: {', '.join(sin_columna) or 'ninguno'}.")
    if decreto.reparaciones:
        print(f"Textos con doble codificación reparada: {len(decreto.reparaciones)}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
