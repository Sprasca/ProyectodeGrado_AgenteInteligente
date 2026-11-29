"""Base de conocimiento del PUC en PostgreSQL + pgvector (sin motor vectorial aparte, p. 32 del manual)."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, sessionmaker

from ...domain.conocimiento import FragmentoRecuperado, TextoOficial, fragmentos, huella
from ..conocimiento.embeddings import GeneradorEmbeddings
from .conexion import transaccion_bd
from .models import FragmentoPUCModel
from .repositorio import cargar_catalogo


@dataclass(frozen=True)
class ResumenIndexacion:
    modelo: str
    vectorizados: tuple[str, ...]  # cuentas cuyo fragmento se (re)vectorizó
    al_dia: int


class BaseConocimiento(Protocol):
    def buscar(self, vector: Sequence[float], k: int, cuentas: Iterable[str]) -> list[FragmentoRecuperado]:
        """Los k fragmentos más parecidos entre esas cuentas, del más al menos parecido."""
        ...


class RepositorioConocimientoSQL:
    def __init__(self, fabrica_sesiones: sessionmaker[Session], modelo: str) -> None:
        """modelo: solo se buscan vectores de ese modelo (no se mezclan espacios de embeddings distintos)."""
        self._fabrica = fabrica_sesiones
        self.modelo = modelo

    def indexar(
        self, generador: GeneradorEmbeddings, oficiales: dict[str, TextoOficial], *, forzar: bool = False
    ) -> ResumenIndexacion:
        """
        Vectoriza los fragmentos que faltan o cuya huella cambió (cuenta, texto oficial, reglas activas o
        modelo). Con forzar, todos. Los vectores se calculan antes de abrir la transacción de escritura.
        """
        with transaccion_bd(self._fabrica) as sesion:
            catalogo = cargar_catalogo(sesion)
            existentes = dict(sesion.execute(select(FragmentoPUCModel.cuenta_codigo, FragmentoPUCModel.huella)).all())
        todos = fragmentos(catalogo, oficiales)
        sobrantes = set(existentes) - {f.codigo for f in todos}
        if sobrantes:  # cuentas inactivas: ningún fragmento las usa
            with transaccion_bd(self._fabrica) as sesion:
                sesion.execute(delete(FragmentoPUCModel).where(FragmentoPUCModel.cuenta_codigo.in_(sobrantes)))
        pendientes = [f for f in todos if forzar or existentes.get(f.codigo) != huella(f.texto, generador.modelo)]
        if not pendientes:
            return ResumenIndexacion(generador.modelo, (), len(todos))
        vectores = generador.vectores([f.texto for f in pendientes])
        ahora = datetime.now(UTC)
        with transaccion_bd(self._fabrica) as sesion:
            for f, vector in zip(pendientes, vectores, strict=True):
                valores = {
                    "texto": f.texto,
                    "modelo": generador.modelo,
                    "huella": huella(f.texto, generador.modelo),
                    "embedding": vector,
                    "actualizado_en": ahora,
                }
                sesion.execute(
                    insert(FragmentoPUCModel)
                    .values(cuenta_codigo=f.codigo, **valores)
                    .on_conflict_do_update(index_elements=["cuenta_codigo"], set_=valores)
                )
        return ResumenIndexacion(generador.modelo, tuple(f.codigo for f in pendientes), len(todos) - len(pendientes))

    def buscar(self, vector: Sequence[float], k: int, cuentas: Iterable[str]) -> list[FragmentoRecuperado]:
        cuentas = list(cuentas)
        if not cuentas or k <= 0:
            return []
        distancia = FragmentoPUCModel.embedding.cosine_distance(list(vector))
        with transaccion_bd(self._fabrica) as sesion:
            filas = sesion.execute(
                select(FragmentoPUCModel.cuenta_codigo, FragmentoPUCModel.texto, distancia.label("distancia"))
                .where(FragmentoPUCModel.cuenta_codigo.in_(cuentas), FragmentoPUCModel.modelo == self.modelo)
                .order_by(distancia, FragmentoPUCModel.cuenta_codigo)
                .limit(k)
            ).all()
        return [FragmentoRecuperado(codigo, texto, round(1 - float(d), 4)) for codigo, texto, d in filas]

    def indexadas(self) -> dict[str, str]:
        """Cuenta → modelo de su vector (para diagnosticar)."""
        with transaccion_bd(self._fabrica) as sesion:
            return dict(sesion.execute(select(FragmentoPUCModel.cuenta_codigo, FragmentoPUCModel.modelo)).all())
