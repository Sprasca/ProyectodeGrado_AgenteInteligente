"""Migración 0013 (cola del LLM) sobre una base temporal."""

import pytest
from alembic import command
from alembic_pruebas import configuracion_alembic
from sqlalchemy import inspect, text

pytestmark = pytest.mark.integracion


def _columnas(motor, tabla):
    return {c["name"] for c in inspect(motor).get_columns(tabla)}


def test_la_0013_crea_la_cola_y_se_revierte(base_temporal):
    alembic = configuracion_alembic()
    command.upgrade(alembic, "0012")
    command.upgrade(alembic, "0013")
    assert {
        "transaccion_id",
        "orden",
        "encolada_en",
        "primer_intento_en",
        "pausa_desde",
        "intentos",
        "proximo_intento_en",
        "ultimo_error",
    } == _columnas(base_temporal, "cola_llm")
    assert "duracion_cola_ms" in _columnas(base_temporal, "transaccion")
    with base_temporal.begin() as conexion:
        conexion.execute(
            text(
                "INSERT INTO notificacion (tipo, clase, clave, mensaje, datos, creada_en, actualizada_en) "
                "VALUES ('LLM_NO_DISPONIBLE', 'TECNICA', 'llm:prueba', 'x', '{}', now(), now())"
            )
        )

    command.downgrade(alembic, "0012")
    assert "cola_llm" not in inspect(base_temporal).get_table_names()
    assert "duracion_cola_ms" not in _columnas(base_temporal, "transaccion")
    with base_temporal.connect() as conexion:
        assert conexion.scalar(text("SELECT count(*) FROM notificacion WHERE tipo = 'LLM_NO_DISPONIBLE'")) == 0
    command.upgrade(alembic, "head")
