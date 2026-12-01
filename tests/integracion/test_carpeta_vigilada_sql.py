"""Migraciones 0015 (carpeta vigilada) y 0016 (relativa a la raíz) y su repositorio, sobre una base temporal."""

import os

import pytest
from alembic import command
from alembic_pruebas import configuracion_alembic
from sqlalchemy import inspect, text
from sqlalchemy.orm import sessionmaker

from agente.application import carpetas as casos
from agente.application.carpetas import LimitesCarpetas
from agente.config import get_settings
from agente.infrastructure.db.recepcion import RepositorioCarpetaVigiladaSQL

pytestmark = pytest.mark.integracion


def test_la_0015_crea_la_tabla_vacia_y_se_revierte(base_temporal):
    alembic = configuracion_alembic()
    command.upgrade(alembic, "0015")
    assert {"id", "ruta", "usuario_id", "creado_en"} == {
        c["name"] for c in inspect(base_temporal).get_columns("carpeta_vigilada")
    }
    with base_temporal.begin() as conexion:  # sin filas: el vigilante sigue con DIRECTORIO_ENTRADA, como antes
        assert conexion.execute(text("SELECT count(*) FROM carpeta_vigilada")).scalar() == 0
    command.downgrade(alembic, "0014")
    assert "carpeta_vigilada" not in inspect(base_temporal).get_table_names()


def test_el_repositorio_guarda_la_vigente_y_el_historial(base_temporal):
    command.upgrade(configuracion_alembic(), "head")
    repositorio = RepositorioCarpetaVigiladaSQL(sessionmaker(base_temporal))
    assert repositorio.vigente() is None and repositorio.historial() == []
    with base_temporal.begin() as conexion:
        conexion.execute(
            text(
                "INSERT INTO usuario (nombre_usuario, nombre_completo, hash_contrasena, rol) "
                "VALUES ('aux', 'Aux', 'x', 'AUXILIAR')"
            )
        )
        usuario = conexion.execute(text("SELECT id FROM usuario WHERE nombre_usuario = 'aux'")).scalar()
    primera = repositorio.cambiar("/facturas/proveedor", usuario_id=usuario)
    segunda = repositorio.cambiar("/facturas/otra", usuario_id=None)
    assert repositorio.vigente() == segunda
    assert primera.actualizado_por == usuario and primera.actualizado_en is not None
    assert [c.ruta for c in repositorio.historial()] == ["/facturas/otra", "/facturas/proveedor"]


def _raiz(tmp_path, nombre) -> LimitesCarpetas:
    """Una raíz con su entrada (recibidos y no recibidos adentro) y la subcarpeta sede/."""
    raiz = tmp_path / nombre
    entrada = raiz / "entrada"
    for carpeta in (entrada / "recibidos", entrada / "no_recibidos", raiz / "sede"):
        carpeta.mkdir(parents=True)
    return LimitesCarpetas(raiz, entrada, (entrada / "recibidos", entrada / "no_recibidos"))


def _rutas(motor) -> list[str]:
    with motor.begin() as conexion:
        return list(conexion.scalars(text("SELECT ruta FROM carpeta_vigilada ORDER BY id")))


def test_la_0016_convierte_a_relativas_las_absolutas_dentro_de_la_raiz(base_temporal, tmp_path, monkeypatch):
    raiz = _raiz(tmp_path, "facturas").raiz
    monkeypatch.setenv("RAIZ_CARPETAS_VIGILADAS", str(raiz))  # la del entorno donde corre la migración
    get_settings.cache_clear()
    alembic = configuracion_alembic()
    command.upgrade(alembic, "0015")
    de_otro_sistema = "/facturas/sede" if os.name == "nt" else "C:/FacturasAgente/sede"
    fuera = str(tmp_path / "fuera")
    with base_temporal.begin() as conexion:
        for ruta in (str(raiz / "sede"), str(raiz), fuera, de_otro_sistema):
            conexion.execute(text("INSERT INTO carpeta_vigilada (ruta) VALUES (:ruta)"), {"ruta": ruta})

    command.upgrade(alembic, "0016")
    # Las de esta raíz quedan relativas; las demás, como estaban (el vigilante las ignora con un ERROR).
    assert _rutas(base_temporal) == ["sede", "", fuera, de_otro_sistema]

    command.downgrade(alembic, "0015")
    assert _rutas(base_temporal) == [str(raiz.resolve() / "sede"), str(raiz.resolve()), fuera, de_otro_sistema]


def test_la_misma_base_sirve_con_dos_raices(base_temporal, tmp_path):
    """El modo de desarrollo y Docker con la misma base: cada uno ubica la carpeta con su raíz."""
    command.upgrade(configuracion_alembic(), "head")
    repositorio = RepositorioCarpetaVigiladaSQL(sessionmaker(base_temporal))
    desarrollo, docker = _raiz(tmp_path, "equipo"), _raiz(tmp_path, "contenedor")
    casos.cambiar_carpeta_vigilada(repositorio, "sede", desarrollo, usuario_id=None)
    assert _rutas(base_temporal) == ["sede"]
    assert casos.carpeta_a_vigilar(repositorio, docker) == (tmp_path / "contenedor" / "sede").resolve()
    assert casos.carpeta_a_vigilar(repositorio, desarrollo) == (tmp_path / "equipo" / "sede").resolve()
    assert casos.carpeta_vigilada(repositorio, docker).relativa == "sede"
