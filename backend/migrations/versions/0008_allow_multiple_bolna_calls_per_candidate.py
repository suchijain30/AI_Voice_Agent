"""Allow multiple Bolna calls across distinct screening sessions per candidate.

Revision ID: 0008_allow_multi_bolna_calls
Revises: 0007_bolna_finalization
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0008_allow_multi_bolna_calls"
down_revision: Union[str, None] = "0007_bolna_finalization"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_index("uq_calls_one_bolna_per_candidate", table_name="calls")


def downgrade() -> None:
    connection = op.get_bind()
    duplicates = connection.execute(
        sa.text(
            "SELECT candidate_id, count(*) AS call_count FROM calls WHERE provider = 'bolna' "
            "GROUP BY candidate_id HAVING count(*) > 1 ORDER BY candidate_id"
        )
    ).all()
    if duplicates:
        identifiers = ", ".join(str(row.candidate_id) for row in duplicates)
        raise RuntimeError(
            "Cannot restore uq_calls_one_bolna_per_candidate; multiple Bolna calls exist for candidate IDs: "
            + identifiers
        )
    op.create_index(
        "uq_calls_one_bolna_per_candidate",
        "calls",
        ["candidate_id"],
        unique=True,
        postgresql_where=sa.text("provider = 'bolna'"),
        sqlite_where=sa.text("provider = 'bolna'"),
    )
