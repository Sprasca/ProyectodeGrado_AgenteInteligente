"""Qué carpetas se pueden procesar a pedido (POST /carpeta/procesar): solo dentro de DIRECTORIO_ENTRADA."""

from pathlib import Path

from ..domain.errors import RutaNoPermitidaError


def carpeta_permitida(ruta: str | None, entrada: Path, predeterminada: Path) -> Path:
    """
    Resuelve la carpeta pedida (relativa a DIRECTORIO_ENTRADA o absoluta) siguiendo "..",
    y enlaces simbólicos, y exige que quede DENTRO de DIRECTORIO_ENTRADA.
    Sin ruta se usa la predeterminada (DIRECTORIO_FACTURAS), que también debe quedar dentro.
    """
    raiz = entrada.resolve()
    destino = (raiz / ruta.replace("\\", "/")).resolve() if ruta else predeterminada.resolve()
    if not destino.is_relative_to(raiz):
        raise RutaNoPermitidaError(f"La carpeta {ruta or destino} está fuera del directorio de entrada permitido.")
    return destino
