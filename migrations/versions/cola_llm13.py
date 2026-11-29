"""Cola del LLM (RF03): estado EN_COLA_LLM, tabla cola_llm, tiempo en cola y notificación LLM_NO_DISPONIBLE

- cola_llm: una fila por transacción que espera la sugerencia del LLM, en orden de llegada (orden, una
  identidad: dos facturas pueden llegar en el mismo instante) y primer_intento_en (desde ahí corre el límite de
  minutos: esperar el turno no lo gasta) y pausa_desde (una pausa por configuración de Groq sí gasta el límite, para
  toda la cola a la vez). Su estado
  EN_COLA_LLM vive en transaccion.estado (sin CHECK).
- transaccion.duracion_cola_ms: la espera en la cola; duracion_clasificacion_ms queda como el procesamiento.
- notificacion.tipo admite LLM_NO_DISPONIBLE (técnica, para el ADMIN).

Revision ID: 0013
Revises: 0012
"""

import sqlalchemy as sa
from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None

_ANTES = (
    "tipo IN ('TRANSACCION_EN_ALERTA', 'CONSOLIDACION_BLOQUEADA', 'REPORTE_DISPONIBLE', 'FACTURA_DUPLICADA', "
    "'DESCUADRE', 'EXPORTACION_FALLIDA', 'JORNADA_SIN_CIERRE', 'ARCHIVO_NO_RECIBIDO', 'DIRECTORIO_NO_DISPONIBLE', "
    "'ERROR_RECEPCION', 'CORREO_NO_ENVIADO')"
)
_DESPUES = _ANTES[:-1] + ", 'LLM_NO_DISPONIBLE')"


def upgrade() -> None:
    op.create_table(
        "cola_llm",
        sa.Column(
            "transaccion_id",
            sa.UUID(),
            sa.ForeignKey("transaccion.id", ondelete="CASCADE", name="fk_cola_llm_transaccion"),
            primary_key=True,
        ),
        sa.Column("orden", sa.BigInteger, sa.Identity(), nullable=False),
        sa.Column("encolada_en", sa.DateTime(timezone=True), nullable=False),
        sa.Column("primer_intento_en", sa.DateTime(timezone=True), nullable=True),
        sa.Column("pausa_desde", sa.DateTime(timezone=True), nullable=True),
        sa.Column("intentos", sa.Integer, server_default=sa.text("0"), nullable=False),
        sa.Column("proximo_intento_en", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ultimo_error", sa.Text, nullable=True),
        sa.UniqueConstraint("orden", name="uq_cola_llm_orden"),
    )
    op.add_column("transaccion", sa.Column("duracion_cola_ms", sa.Integer, nullable=True))
    op.drop_constraint("ck_notificacion_tipo", "notificacion", type_="check")
    op.create_check_constraint("ck_notificacion_tipo", "notificacion", _DESPUES)


def downgrade() -> None:
    # Una transacción que quedó en cola vuelve a EN_ALERTA, sin sugerencia (el estado no existe antes de la 0013).
    op.execute(
        "UPDATE transaccion SET estado = 'EN_ALERTA', motivos_alerta = '[\"Quedó en la cola del LLM al revertir la "
        "migración 0013: falta la sugerencia del LLM.\"]' WHERE estado = 'EN_COLA_LLM'"
    )
    del_tipo = "SELECT id FROM notificacion WHERE tipo = 'LLM_NO_DISPONIBLE'"
    op.execute(f"DELETE FROM envio_correo WHERE notificacion_id IN ({del_tipo})")
    op.execute(f"DELETE FROM notificacion_usuario WHERE notificacion_id IN ({del_tipo})")
    op.execute("DELETE FROM notificacion WHERE tipo = 'LLM_NO_DISPONIBLE'")
    op.drop_constraint("ck_notificacion_tipo", "notificacion", type_="check")
    op.create_check_constraint("ck_notificacion_tipo", "notificacion", _ANTES)
    op.drop_column("transaccion", "duracion_cola_ms")
    op.drop_table("cola_llm")
