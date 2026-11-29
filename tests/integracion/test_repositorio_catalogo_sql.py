"""Mismas pruebas de contrato que RepositorioCatalogoMemoria, contra PostgreSQL real.

Requisitos: base levantada, migrada (0004) y sembrada. Ejecutar con: uv run pytest -m integracion
"""

import pytest
from contrato_catalogo import ContratoCatalogo

from agente.infrastructure.db.catalogo import RepositorioCatalogoSQL

pytestmark = pytest.mark.integracion


@pytest.fixture
def cambios():
    return []


@pytest.fixture
def repo_catalogo(fabrica_bd, aislamiento, cambios):
    return RepositorioCatalogoSQL(fabrica_bd, al_cambiar=lambda: cambios.append(1))


@pytest.fixture
def nuevo_codigo(aislamiento):
    return aislamiento.codigo


@pytest.fixture
def nueva_cuenta(aislamiento):
    return aislamiento.cuenta


@pytest.fixture
def palabra(aislamiento):
    return aislamiento.palabra


class TestRepositorioCatalogoSQL(ContratoCatalogo):
    pass


# --- solo en SQL: cuentas inactivas y origen (Fase 6B) -----------------------------------------------------


def _desactivar(fabrica_bd, codigo):
    from sqlalchemy import update

    from agente.infrastructure.db.models import CuentaPUCModel

    with fabrica_bd() as sesion, sesion.begin():
        sesion.execute(update(CuentaPUCModel).where(CuentaPUCModel.codigo == codigo).values(activa=False))


def test_la_cuenta_creada_por_la_api_queda_con_origen_contador(repo_catalogo, fabrica_bd, nueva_cuenta):
    from agente.domain.enums import Naturaleza
    from agente.infrastructure.db.models import CuentaPUCModel

    codigo = nueva_cuenta()
    repo_catalogo.crear_cuenta(codigo, "Ingresos de prueba", Naturaleza.CREDITO)
    with fabrica_bd() as sesion:
        fila = sesion.get(CuentaPUCModel, codigo)
    assert (fila.origen, fila.activa) == ("contador", True)


def test_una_cuenta_inactiva_no_se_lista_no_admite_reglas_y_no_se_puede_crear_de_nuevo(
    repo_catalogo, fabrica_bd, nueva_cuenta, nuevo_codigo, palabra
):
    from agente.domain.enums import Naturaleza
    from agente.domain.errors import CuentaDuplicadaError, ReglaInvalidaError
    from agente.domain.puc import ReglaIngreso

    codigo = nueva_cuenta()
    repo_catalogo.crear_cuenta(codigo, "Ingresos de prueba", Naturaleza.CREDITO)
    _desactivar(fabrica_bd, codigo)
    assert codigo not in {c.codigo for c in repo_catalogo.listar_cuentas()}
    with pytest.raises(ReglaInvalidaError):
        repo_catalogo.crear_regla(ReglaIngreso(nuevo_codigo(), codigo, (palabra(),)))
    with pytest.raises(CuentaDuplicadaError, match="inactiva"):
        repo_catalogo.crear_cuenta(codigo, "Otra vez", Naturaleza.CREDITO)
