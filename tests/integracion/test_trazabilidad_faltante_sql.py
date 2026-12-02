"""RF08 situación 2 contra PostgreSQL: la 0017 admite la notificación y queda una sola abierta por transacción."""

import pytest
from alembic import command
from alembic_pruebas import configuracion_alembic
from autenticacion_pruebas import CONTRASENA
from fabricas import resultado_alerta_con_asiento
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from agente.application import transacciones as casos
from agente.domain.enums import Rol, TipoNotificacion
from agente.infrastructure.db.notificaciones import RepositorioNotificacionesSQL
from agente.infrastructure.db.transacciones import RepositorioSQL
from agente.infrastructure.db.usuarios import RepositorioUsuariosSQL

pytestmark = pytest.mark.integracion


def _abiertas(fabrica, id_transaccion) -> int:
    with fabrica() as sesion:
        return sesion.scalar(
            text(
                "SELECT count(*) FROM notificacion WHERE tipo = 'TRANSACCION_SIN_TRAZABILIDAD' "
                "AND transaccion_id = :id AND atendida_en IS NULL"
            ),
            {"id": id_transaccion},
        )


def test_sin_eventos_una_sola_notificacion_abierta_para_el_admin(bd_sembrada, catalogo):
    admin = RepositorioUsuariosSQL(bd_sembrada).crear("admin", "Admin", CONTRASENA, Rol.ADMIN).id
    transacciones = RepositorioSQL(bd_sembrada, catalogo)
    notificaciones = RepositorioNotificacionesSQL(bd_sembrada)
    id_ = transacciones.guardar(resultado_alerta_con_asiento(catalogo, "FV-SIN-TRAZA"))
    with bd_sembrada() as sesion, sesion.begin():
        sesion.execute(text("DELETE FROM evento_transaccion WHERE transaccion_id = :id"), {"id": id_})

    for _ in range(2):
        trazabilidad = casos.consultar_trazabilidad(transacciones, notificaciones, id_)
        assert trazabilidad.eventos == [] and "FV-SIN-TRAZA" in trazabilidad.aviso
    assert _abiertas(bd_sembrada, id_) == 1
    (notificacion,) = [
        n for n in notificaciones.listar(admin) if n.tipo is TipoNotificacion.TRANSACCION_SIN_TRAZABILIDAD
    ]
    assert notificacion.transaccion_id == id_

    # Atendida por el ADMIN, una consulta posterior abre otra: el defecto sigue presente.
    notificaciones.atender(admin, notificacion.id)
    casos.consultar_trazabilidad(transacciones, notificaciones, id_)
    assert _abiertas(bd_sembrada, id_) == 1


def test_la_0017_admite_el_tipo_y_se_revierte(base_temporal):
    alembic = configuracion_alembic()
    command.upgrade(alembic, "0017")
    insertar = text(
        "INSERT INTO notificacion (tipo, clase, clave, mensaje, creada_en, actualizada_en) "
        "VALUES ('TRANSACCION_SIN_TRAZABILIDAD', 'TECNICA', 'transaccion:x', 'm', now(), now())"
    )
    with base_temporal.begin() as conexion:
        conexion.execute(insertar)
    command.downgrade(alembic, "0016")
    with base_temporal.begin() as conexion:
        assert conexion.scalar(text("SELECT count(*) FROM notificacion")) == 0
    with pytest.raises(IntegrityError, match="ck_notificacion_tipo"), base_temporal.begin() as conexion:
        conexion.execute(insertar)
