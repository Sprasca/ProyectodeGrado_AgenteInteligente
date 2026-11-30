"""Compatibilidad: la API se mudó a agente.interfaces.api (un router por tema).

Este módulo solo reexporta la aplicación para que siga funcionando el comando de siempre:
    uv run uvicorn agente.api.main:app --reload
"""

from ..interfaces.api.app import app

__all__ = ["app"]
