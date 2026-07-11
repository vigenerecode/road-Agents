"""rename consultation vector document id

Revision ID: 8b4e1f7ca2d9
Revises: 56b80cf07752
Create Date: 2026-07-11

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "8b4e1f7ca2d9"
down_revision: Union[str, Sequence[str], None] = "56b80cf07752"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Use a backend-neutral document ID column name."""
    op.alter_column(
        "consultations",
        "milvus_doc_id",
        existing_type=sa.String(length=100),
        existing_nullable=True,
        existing_comment="向量化后在 Milvus 中的文档 ID",
        new_column_name="vector_doc_id",
        comment="向量索引中的文档 ID",
    )


def downgrade() -> None:
    """Restore the historical Milvus-specific column name."""
    op.alter_column(
        "consultations",
        "vector_doc_id",
        existing_type=sa.String(length=100),
        existing_nullable=True,
        existing_comment="向量索引中的文档 ID",
        new_column_name="milvus_doc_id",
        comment="向量化后在 Milvus 中的文档 ID",
    )
