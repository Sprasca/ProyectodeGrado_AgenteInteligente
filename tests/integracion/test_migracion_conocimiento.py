"""Migración 0012 (base de conocimiento y tiempos de clasificación) sobre una base temporal."""

import pytest
from alembic import command
from alembic_pruebas import configuracion_alembic
from sqlalchemy import inspect

pytestmark = pytest.mark.integracion

TIEMPOS = {"duracion_clasificacion_ms", "duracion_llm_ms", "duracion_embeddings_ms"}


def _columnas(motor, tabla):
    return {c["name"] for c in inspect(motor).get_columns(tabla)}


def test_la_0012_crea_fragmento_puc_quita_el_embedding_de_las_reglas_y_se_revierte(base_temporal):
    alembic = configuracion_alembic()
    command.upgrade(alembic, "0011")
    assert "embedding" in _columnas(base_temporal, "regla_clasificacion")

    command.upgrade(alembic, "0012")
    assert "fragmento_puc" in inspect(base_temporal).get_table_names()
    assert {"cuenta_codigo", "texto", "modelo", "huella", "embedding"} <= _columnas(base_temporal, "fragmento_puc")
    assert "embedding" not in _columnas(base_temporal, "regla_clasificacion")
    assert TIEMPOS <= _columnas(base_temporal, "transaccion")

    command.downgrade(alembic, "0011")
    assert "fragmento_puc" not in inspect(base_temporal).get_table_names()
    assert "embedding" in _columnas(base_temporal, "regla_clasificacion")
    assert not TIEMPOS & _columnas(base_temporal, "transaccion")
    command.upgrade(alembic, "head")
