"""Cuentas activas y su origen (csv / contador)

- cuenta_puc.activa: sembrar_puc.py --sincronizar desactiva (no borra) las cuentas de origen "csv" que ya no
  están en data/puc/cuentas_ventas.csv. Las transacciones existentes las siguen mostrando; ninguna transacción
  nueva, regla ni fragmento las usa.
- cuenta_puc.origen: "csv" (la sembró sembrar_puc.py) o "contador" (POST /cuentas). Como en las reglas, la
  sincronización nunca toca las del contador. Las que ya existen vienen de la siembra: quedan con "csv".

Revision ID: 0014
Revises: 0013
"""

import sqlalchemy as sa
from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("cuenta_puc", sa.Column("activa", sa.Boolean, server_default=sa.text("true"), nullable=False))
    op.add_column("cuenta_puc", sa.Column("origen", sa.String(10), server_default=sa.text("'csv'"), nullable=False))
    op.create_check_constraint("ck_cuenta_puc_origen", "cuenta_puc", "origen IN ('csv', 'contador')")


def downgrade() -> None:
    op.drop_constraint("ck_cuenta_puc_origen", "cuenta_puc", type_="check")
    op.drop_column("cuenta_puc", "origen")
    op.drop_column("cuenta_puc", "activa")
