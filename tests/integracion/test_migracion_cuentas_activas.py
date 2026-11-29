"""Migración 0014 (cuentas activas y su origen) sobre una base temporal."""

import pytest
from alembic import command
from alembic_pruebas import configuracion_alembic
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

pytestmark = pytest.mark.integracion


def _columnas(motor):
    return {c["name"] for c in inspect(motor).get_columns("cuenta_puc")}


def test_la_0014_deja_las_cuentas_existentes_activas_con_origen_csv_y_se_revierte(base_temporal):
    alembic = configuracion_alembic()
    command.upgrade(alembic, "0013")
    with base_temporal.begin() as conexion:
        conexion.execute(text("INSERT INTO cuenta_puc (codigo, nombre, naturaleza) VALUES ('241004', 'X', 'CREDITO')"))
    command.upgrade(alembic, "0014")
    with base_temporal.begin() as conexion:
        assert conexion.execute(text("SELECT activa, origen FROM cuenta_puc WHERE codigo = '241004'")).one() == (
            True,
            "csv",
        )
    with pytest.raises(IntegrityError), base_temporal.begin() as conexion:
        conexion.execute(
            text("INSERT INTO cuenta_puc (codigo, nombre, naturaleza, origen) VALUES ('9', 'x', 'DEBITO', 'otro')")
        )
    command.downgrade(alembic, "0013")
    assert not {"activa", "origen"} & _columnas(base_temporal)
    with base_temporal.begin() as conexion:
        assert conexion.execute(text("SELECT count(*) FROM cuenta_puc")).scalar() == 1
