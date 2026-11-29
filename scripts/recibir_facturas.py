"""Recepción automática de facturas (RF01): vigila DIRECTORIO_ENTRADA y procesa cada XML o PDF nuevo.

Cada factura pasa por el mismo flujo de la carga por la API (clasificación híbrida y persistencia),
con canal "carpeta" y sin usuario. Los archivos procesados van a DIRECTORIO_RECIBIDOS y los que
fallan a DIRECTORIO_NO_RECIBIDOS, con un <archivo>.motivo.json.

El mismo proceso hace el cierre diario programado (RF06): un solo intento a la HORA_CIERRE de Colombia
(guardada en la base: GET/PUT /reportes/horario), o al arrancar si esa hora ya pasó y la jornada no tiene
cierre ni un intento registrado. Si no puede cerrar, registra la alerta técnica JORNADA_SIN_CIERRE.

También corre el trabajador de la cola del LLM (las facturas EN_COLA_LLM, en orden de llegada). La API corre
otro; basta uno de los dos procesos para que la cola avance, y el candado de la base deja trabajar a uno solo.
Con --una-vez, después de recibir lo pendiente atiende la cola hasta vaciarla.

Uso:
    uv run python scripts/recibir_facturas.py               # vigila y hace el cierre diario, hasta Ctrl+C
    uv run python scripts/recibir_facturas.py --una-vez     # procesa lo pendiente y termina (sin cierre)
    uv run python scripts/recibir_facturas.py --sin-nlp     # solo reglas, sin consultar a Groq
    uv run python scripts/recibir_facturas.py --sin-cierre  # vigila sin hacer el cierre diario
"""

from agente.composicion import cierre_por_defecto
from agente.interfaces.vigilante import proceso
from agente.interfaces.vigilante.proceso import construir_receptor, notificaciones_por_defecto

__all__ = ["construir_receptor", "main", "notificaciones_por_defecto"]


def main(argv: list[str] | None = None) -> int:
    """El proceso del vigilante (agente.interfaces.vigilante.proceso), con el cierre programado de la composición."""
    return proceso.main(argv, crear_cierre=cierre_por_defecto)


if __name__ == "__main__":
    raise SystemExit(main())
