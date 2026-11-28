"""Vectoriza la base de conocimiento del PUC (un fragmento por cuenta) en PostgreSQL con pgvector.

Solo vectoriza lo que falta o cambió (la cuenta, su texto oficial de data/puc/descripciones_puc.csv, sus
reglas activas o el modelo). La primera vez descarga el modelo de embeddings (unos 0,22 GB) a EMBEDDINGS_CACHE.

Uso:
    uv run python scripts/indexar_puc.py           # lo que cambió
    uv run python scripts/indexar_puc.py --forzar  # todo
"""

import argparse
import logging

from agente.application.conocimiento import indexacion_por_defecto
from agente.config import get_settings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Vectoriza la base de conocimiento del PUC.")
    parser.add_argument("--forzar", action="store_true", help="vuelve a vectorizar todos los fragmentos")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    resumen = indexacion_por_defecto(get_settings())(forzar=args.forzar)
    print(
        f"Modelo {resumen.modelo}: {len(resumen.vectorizados)} fragmento(s) vectorizado(s)"
        f"{' (' + ', '.join(resumen.vectorizados) + ')' if resumen.vectorizados else ''}; {resumen.al_dia} al día "
        f"(sin cambios); {len(resumen.vectorizados) + resumen.al_dia} fragmento(s) en total."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
