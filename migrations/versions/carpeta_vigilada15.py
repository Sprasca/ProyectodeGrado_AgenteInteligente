"""Carpeta vigilada por la recepción automática

La elige el auxiliar en la interfaz web (siempre dentro de RAIZ_CARPETAS_VIGILADAS). Solo se agregan filas: la
vigente es la de mayor id y las anteriores registran quién la cambió y cuándo. Sin filas, el vigilante sigue
vigilando DIRECTORIO_ENTRADA, como antes.

Revision ID: 0015
Revises: 0014
"""

import sqlalchemy as sa
from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "carpeta_vigilada",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("ruta", sa.Text, nullable=False),
        sa.Column("usuario_id", sa.Integer, sa.ForeignKey("usuario.id", name="fk_carpeta_vigilada_usuario")),
        sa.Column("creado_en", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("carpeta_vigilada")
