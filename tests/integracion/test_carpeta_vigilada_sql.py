"""Migración 0015 (carpeta vigilada) y su repositorio en PostgreSQL, sobre una base temporal."""

import pytest
from alembic import command
from alembic_pruebas import configuracion_alembic
from sqlalchemy import inspect, text
from sqlalchemy.orm import sessionmaker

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
