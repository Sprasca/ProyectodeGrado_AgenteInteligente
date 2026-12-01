"""scripts/prueba_carga.py de punta a punta con pocas facturas: base temporal, API, vigilante y cola reales.

Con embeddings falsos y el LLM falso: nunca descarga el modelo ni llama a Groq. La base de DATABASE_URL no se toca.
"""

import importlib.util
import os
import sys
from pathlib import Path

import pytest
from embeddings_falsos import EmbeddingsFalsos
from sqlalchemy import create_engine, text

import agente.infrastructure.conocimiento.embeddings as embeddings
from agente.config import get_settings

pytestmark = pytest.mark.integracion

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


@pytest.fixture
def carga(monkeypatch, fabrica_bd):
    monkeypatch.syspath_prepend(str(SCRIPTS))
    spec = importlib.util.spec_from_file_location("prueba_carga", SCRIPTS / "prueba_carga.py")
    modulo = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, "prueba_carga", modulo)
    spec.loader.exec_module(modulo)
    generador = EmbeddingsFalsos()
    monkeypatch.setattr(embeddings, "generador_por_defecto", lambda: generador)
    yield modulo
    sys.modules.pop("medir_clasificacion", None)
    sys.modules.pop("base_temporal", None)


def _bases_de_carga() -> set[str]:
    motor = create_engine(get_settings().database_url)
    try:
        with motor.connect() as conexion:
            return set(conexion.scalars(text("SELECT datname FROM pg_database WHERE datname LIKE 'agente_carga_%'")))
    finally:
        motor.dispose()


def test_la_prueba_de_carga_clasifica_todas_y_borra_su_base(carga, capsys):
    antes, url = _bases_de_carga(), os.environ.get("DATABASE_URL")
    codigo = carga.main(["--n", "6", "--fraccion-llm", "0.5", "--latencia", "0", "--intervalo", "0.5"])
    salida = capsys.readouterr().out
    assert codigo == 0, salida
    assert "6 de 6 clasificadas" in salida
    assert "Errores: 0." in salida
    assert "Facturas con LLM que salieron de la cola sin sugerencia: 0." in salida
    assert "| Punta a punta, por api | 3 |" in salida and "| Punta a punta, por carpeta | 3 |" in salida
    assert _bases_de_carga() == antes  # la base temporal se borró
    assert os.environ.get("DATABASE_URL") == url
