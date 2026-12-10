"""Carga el catálogo semilla (data/puc/*.csv) en PostgreSQL.

Sin opciones solo INSERTA las cuentas y reglas que no existan: no sobrescribe lo que
el contador haya editado en la base. Con --forzar sobrescribe desde los CSV.
Con --sincronizar desactiva (no borra) las cuentas de origen "csv" que ya no están en
cuentas_ventas.csv (y reactiva las que vuelvan), las reglas de origen "csv" que ya no están en
reglas_ingreso.csv y las reglas de cuentas inactivas. Nunca toca las cuentas ni las reglas que creó
el contador por la API, salvo una regla suya cuya cuenta quedó inactiva.

También carga data/puc/roles_cuentas.csv (la cuenta de cada rol: inc, descuentos_ventas_servicios, tributo_34...) y
lo valida contra las cuentas activas de la base: si un rol apunta a una cuenta que no existe o está inactiva, termina
con el mensaje y no guarda nada. Informa los roles cargados. La API y el vigilante lo leen al cargar el catálogo:
después de cambiarlo, reinícielos.

Uso:
    uv run python scripts/sembrar_puc.py
    uv run python scripts/sembrar_puc.py --forzar
    uv run python scripts/sembrar_puc.py --sincronizar
    uv run python scripts/sembrar_puc.py --sin-indexar   # no vectoriza la base de conocimiento (RF03)

Después de sembrar, vectoriza los fragmentos de la base de conocimiento que cambiaron (scripts/indexar_puc.py).
Si el modelo de embeddings no está disponible, lo informa y la siembra queda hecha igual.
"""

import argparse
import sys

from agente.composicion import indexacion_por_defecto
from agente.config import get_settings
from agente.domain.errors import RolesCuentasInvalidosError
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
        for titulo, codigos in (
            ("Cuentas desactivadas por --sincronizar", resumen.cuentas_desactivadas),
            ("Cuentas reactivadas por --sincronizar", resumen.cuentas_reactivadas),
        ):
            lineas.append(f"{titulo} ({len(codigos)}): {', '.join(codigos) or 'ninguna'}.")
        desactivadas = ", ".join(resumen.reglas_desactivadas) or "ninguna"
        lineas.append(f"Reglas desactivadas por --sincronizar ({len(resumen.reglas_desactivadas)}): {desactivadas}.")
    roles = ", ".join(f"{rol} → {cuenta}" for rol, cuenta in sorted(resumen.roles.items())) or "ninguno"
    lineas.append(f"Cuentas por rol (data/puc/roles_cuentas.csv): {roles}.")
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
        help='desactiva las cuentas y reglas de origen "csv" que ya no están en los CSV (y las reglas de cuentas '
        "inactivas)",
    )
    parser.add_argument("--sin-indexar", action="store_true", help="no vectoriza la base de conocimiento del PUC")
    args = parser.parse_args(argv)
    try:
        resumen = sembrar_desde_csv(get_settings().directorio_puc, forzar=args.forzar, sincronizar=args.sincronizar)
    except RolesCuentasInvalidosError as exc:
        sys.exit(f"No se sembró nada: {exc}")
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
