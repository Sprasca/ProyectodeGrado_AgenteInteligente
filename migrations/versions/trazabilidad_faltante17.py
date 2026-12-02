"""Notificación TRANSACCION_SIN_TRAZABILIDAD (RF08 situación 2)

Al consultar una transacción sin eventos de trazabilidad se avisa la inconsistencia y se crea una alerta técnica
para el ADMIN, una sola abierta por transacción. Esta migración solo amplía el CHECK de notificacion.tipo.

Revision ID: 0017
Revises: 0016
"""

from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None

_ANTES = (
    "tipo IN ('TRANSACCION_EN_ALERTA', 'CONSOLIDACION_BLOQUEADA', 'REPORTE_DISPONIBLE', 'FACTURA_DUPLICADA', "
    "'DESCUADRE', 'EXPORTACION_FALLIDA', 'JORNADA_SIN_CIERRE', 'ARCHIVO_NO_RECIBIDO', 'DIRECTORIO_NO_DISPONIBLE', "
    "'ERROR_RECEPCION', 'CORREO_NO_ENVIADO', 'LLM_NO_DISPONIBLE')"
)
_DESPUES = _ANTES[:-1] + ", 'TRANSACCION_SIN_TRAZABILIDAD')"


def upgrade() -> None:
    op.drop_constraint("ck_notificacion_tipo", "notificacion", type_="check")
    op.create_check_constraint("ck_notificacion_tipo", "notificacion", _DESPUES)


def downgrade() -> None:
    del_tipo = "SELECT id FROM notificacion WHERE tipo = 'TRANSACCION_SIN_TRAZABILIDAD'"
    op.execute(f"DELETE FROM envio_correo WHERE notificacion_id IN ({del_tipo})")
    op.execute(f"DELETE FROM notificacion_usuario WHERE notificacion_id IN ({del_tipo})")
    op.execute("DELETE FROM notificacion WHERE tipo = 'TRANSACCION_SIN_TRAZABILIDAD'")
    op.drop_constraint("ck_notificacion_tipo", "notificacion", type_="check")
    op.create_check_constraint("ck_notificacion_tipo", "notificacion", _ANTES)
