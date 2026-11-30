"""La carpeta vigilada por la recepción automática (la elige el auxiliar), en PostgreSQL."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from ...application.puertos.recepcion import (
    RepositorioCarpetaVigilada as RepositorioCarpetaVigilada,
)
from ...domain.recepcion import CarpetaVigilada
from .models import CarpetaVigiladaModel
from .transacciones import transaccion_bd


def _a_carpeta(fila: CarpetaVigiladaModel) -> CarpetaVigilada:
    return CarpetaVigilada(fila.ruta, fila.usuario_id, fila.creado_en)


class RepositorioCarpetaVigiladaSQL:
    def __init__(self, fabrica_sesiones: sessionmaker[Session]) -> None:
        self._fabrica = fabrica_sesiones

    def vigente(self) -> CarpetaVigilada | None:
        with transaccion_bd(self._fabrica) as sesion:
            fila = sesion.scalar(select(CarpetaVigiladaModel).order_by(CarpetaVigiladaModel.id.desc()).limit(1))
            return _a_carpeta(fila) if fila is not None else None

    def cambiar(self, ruta: str, *, usuario_id: int | None) -> CarpetaVigilada:
        with transaccion_bd(self._fabrica) as sesion:
            fila = CarpetaVigiladaModel(ruta=ruta, usuario_id=usuario_id, creado_en=datetime.now(UTC))
            sesion.add(fila)
            sesion.flush()
            return _a_carpeta(fila)

    def historial(self) -> list[CarpetaVigilada]:
        with transaccion_bd(self._fabrica) as sesion:
            filas = sesion.scalars(select(CarpetaVigiladaModel).order_by(CarpetaVigiladaModel.id.desc()))
            return [_a_carpeta(f) for f in filas]
