"""RF04 situación 2 contra PostgreSQL: la notificación de la alerta se guarda en la misma transacción de base de
datos que la transacción en alerta. Si la notificación no se puede guardar, tampoco queda la transacción."""

import pytest
from autenticacion_pruebas import CONTRASENA
from fabricas import resultado_alerta_con_asiento
from sqlalchemy import func, select

import agente.infrastructure.db.transacciones as transacciones_sql
from agente.domain.enums import Rol, TipoNotificacion
from agente.infrastructure.db.models import NotificacionModel, TransaccionModel
from agente.infrastructure.db.notificaciones import RepositorioNotificacionesSQL
from agente.infrastructure.db.transacciones import RepositorioSQL
from agente.infrastructure.db.usuarios import RepositorioUsuariosSQL

pytestmark = pytest.mark.integracion


def _contar(fabrica, modelo) -> int:
    with fabrica() as sesion:
        return sesion.scalar(select(func.count()).select_from(modelo))


def test_la_alerta_y_su_notificacion_quedan_juntas(bd_sembrada, catalogo):
    contadora = RepositorioUsuariosSQL(bd_sembrada).crear("contadora", "Contadora", CONTRASENA, Rol.CONTADOR).id
    id_ = RepositorioSQL(bd_sembrada, catalogo).guardar(resultado_alerta_con_asiento(catalogo, "FV-ATOMICA-1"))
    (notificacion,) = RepositorioNotificacionesSQL(bd_sembrada).listar(contadora)
    assert (notificacion.tipo, notificacion.transaccion_id) == (TipoNotificacion.TRANSACCION_EN_ALERTA, id_)


def test_si_la_notificacion_falla_no_queda_la_transaccion_en_alerta(bd_sembrada, catalogo, monkeypatch):
    def notificar_que_falla(sesion, causa, ahora=None):
        raise RuntimeError("la notificación no se pudo guardar")

    monkeypatch.setattr(transacciones_sql, "notificar_en_sesion", notificar_que_falla)
    antes = _contar(bd_sembrada, TransaccionModel)
    with pytest.raises(RuntimeError, match="no se pudo guardar"):
        RepositorioSQL(bd_sembrada, catalogo).guardar(resultado_alerta_con_asiento(catalogo, "FV-ATOMICA-2"))
    assert _contar(bd_sembrada, TransaccionModel) == antes
    assert _contar(bd_sembrada, NotificacionModel) == 0
