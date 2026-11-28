"""Carga el catálogo semilla (data/puc/*.csv) en PostgreSQL.

Sin opciones solo INSERTA las cuentas y reglas que no existan: no sobrescribe lo que
el contador haya editado en la base. Con --forzar sobrescribe desde los CSV.
Con --sincronizar desactiva las reglas de origen "csv" que ya no están en
reglas_ingreso.csv (nunca toca las reglas que creó el contador).

Uso:
    uv run python scripts/sembrar_puc.py
    uv run python scripts/sembrar_puc.py --forzar
    uv run python scripts/sembrar_puc.py --sincronizar
    uv run python scripts/sembrar_puc.py --sin-indexar   # no vectoriza la base de conocimiento (RF03)

Después de sembrar, vectoriza los fragmentos de la base de conocimiento que cambiaron (scripts/indexar_puc.py).
Si el modelo de embeddings no está disponible, lo informa y la siembra queda hecha igual.
"""

import argparse

from agente.application.conocimiento import indexacion_por_defecto
from agente.config import get_settings
from agente.infrastructure.conocimiento.embeddings import ErrorEmbeddings
from agente.infrastructure.db.repositorio import ResumenSiembra, sembrar_desde_csv
from agente.infrastructure.db.transacciones import RepositorioNoDisponibleError


def _informe(resumen: ResumenSiembra, forzar: bool, sincronizar: bool = False) -> str:
    def detalle(insertadas: int, sobrescritas: int, omitidas: int) -> str:
        partes = [f"{insertadas} insertadas"]
        if forzar:
            partes.append(f"{sobrescritas} sobrescritas")
        partes.append(f"{omitidas} omitidas")
        return ", ".join(partes)

    lineas = [
        f"Cuentas: {detalle(resumen.cuentas_insertadas, resumen.cuentas_sobrescritas, resumen.cuentas_omitidas)}.",
        f"Reglas: {detalle(resumen.reglas_insertadas, resumen.reglas_sobrescritas, resumen.reglas_omitidas)}.",
        f"Total: {resumen.insertadas} filas insertadas, "
        + (f"{resumen.sobrescritas} sobrescritas, " if forzar else "")
        + f"{resumen.omitidas} omitidas.",
    ]
    if sincronizar:
        desactivadas = ", ".join(resumen.reglas_desactivadas) or "ninguna"
        lineas.append(f"Reglas desactivadas por --sincronizar ({len(resumen.reglas_desactivadas)}): {desactivadas}.")
    return "\n".join(lineas)


def main(argv: list[str] | None = None) -> ResumenSiembra:
    parser = argparse.ArgumentParser(description="Carga data/puc/*.csv en PostgreSQL.")
    parser.add_argument(
        "--forzar",
        action="store_true",
        help="sobrescribe las cuentas y reglas existentes con lo de los CSV (pierde las ediciones del contador)",
    )
    parser.add_argument(
        "--sincronizar",
        action="store_true",
        help='desactiva las reglas de origen "csv" que ya no están en reglas_ingreso.csv',
    )
    parser.add_argument("--sin-indexar", action="store_true", help="no vectoriza la base de conocimiento del PUC")
    args = parser.parse_args(argv)
    resumen = sembrar_desde_csv(get_settings().directorio_puc, forzar=args.forzar, sincronizar=args.sincronizar)
    print(_informe(resumen, args.forzar, args.sincronizar))
    if not args.sin_indexar:
        try:
            indexado = indexacion_por_defecto(get_settings())()
            vectorizados = len(indexado.vectorizados)
            total = vectorizados + indexado.al_dia
            print(
                f"Base de conocimiento: {vectorizados} fragmento(s) vectorizado(s), {indexado.al_dia} al día; "
                f"{total} en total."
            )
        except (ErrorEmbeddings, RepositorioNoDisponibleError) as exc:
            print(f"Base de conocimiento sin actualizar: {exc} Ejecute scripts/indexar_puc.py cuando se pueda.")
    return resumen


if __name__ == "__main__":
    main()
