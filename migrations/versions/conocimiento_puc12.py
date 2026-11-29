"""Base de conocimiento del PUC con embeddings (RF03) y tiempos de la clasificación

- fragmento_puc: un fragmento por cuenta (texto oficial del Decreto 2650 y reglas activas) con su vector de
  384 dimensiones, el modelo y la huella del texto. Se llena con scripts/indexar_puc.py.
- Se elimina regla_clasificacion.embedding: nunca se usó (los vectores son por cuenta, no por regla).
- transaccion: duracion_clasificacion_ms, duracion_llm_ms y duracion_embeddings_ms.

Revision ID: 0012
Revises: 0011
"""

import pgvector.sqlalchemy
import sqlalchemy as sa
from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "fragmento_puc",
        sa.Column(
            "cuenta_codigo",
            sa.String(10),
            sa.ForeignKey("cuenta_puc.codigo", name="fk_fragmento_puc_cuenta"),
            primary_key=True,
        ),
        sa.Column("texto", sa.Text, nullable=False),
        sa.Column("modelo", sa.String(200), nullable=False),
        sa.Column("huella", sa.String(64), nullable=False),
        sa.Column("embedding", pgvector.sqlalchemy.Vector(384), nullable=False),
        sa.Column("actualizado_en", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.drop_column("regla_clasificacion", "embedding")
    for columna in ("duracion_clasificacion_ms", "duracion_llm_ms", "duracion_embeddings_ms"):
        op.add_column("transaccion", sa.Column(columna, sa.Integer, nullable=True))


def downgrade() -> None:
    for columna in ("duracion_embeddings_ms", "duracion_llm_ms", "duracion_clasificacion_ms"):
        op.drop_column("transaccion", columna)
    op.add_column("regla_clasificacion", sa.Column("embedding", pgvector.sqlalchemy.Vector(384), nullable=True))
    op.drop_table("fragmento_puc")
