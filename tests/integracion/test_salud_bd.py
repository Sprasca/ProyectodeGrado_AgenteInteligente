"""GET /salud con la base real: el healthcheck del contenedor de la API (Docker) depende de esta respuesta."""

import pytest
from fastapi.testclient import TestClient

from agente.api.main import app

pytestmark = pytest.mark.integracion


def test_salud_con_la_base_levantada_responde_ok(fabrica_bd):
    r = TestClient(app).get("/salud")
    assert r.status_code == 200
    assert r.json() == {"estado": "ok"}
