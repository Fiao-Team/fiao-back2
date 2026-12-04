"""Agrega las tasas máximas BCRP vigentes de noviembre 2026 a abril 2027.

Valores compensatorios de las series oficiales BCRP PD38032DD (PEN) y
PD38033DD (USD). La mora sigue la regla del proyecto: 15 % de la compensatoria.
Series: https://estadisticas.bcrp.gob.pe/estadisticas/series/diarias/resultados/pd38032dd/html/
        https://estadisticas.bcrp.gob.pe/estadisticas/series/diarias/resultados/PD38033DD
Regla de vigencia semestral: Circular 0008-2021-BCRP.

Revision ID: 0003
Revises: 0002
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        INSERT INTO tasas_maximas_bcrp
            (moneda, vigente_desde, vigente_hasta, tasa_max_compensatoria, tasa_max_moratoria)
        VALUES
            ('PEN', '2026-11-01', '2027-04-30', 114.6800000, 17.2020000),
            ('USD', '2026-11-01', '2027-04-30', 103.1400000, 15.4710000)
        """
    )


def downgrade() -> None:
    op.execute("DELETE FROM tasas_maximas_bcrp WHERE vigente_desde = '2026-11-01'")
