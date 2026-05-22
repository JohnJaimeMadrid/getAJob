"""HNSW indexes on embedding columns

Revision ID: 0002
Revises: 0001
Create Date: 2026-05-21
"""
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "CREATE INDEX ON candidates USING hnsw (embedding vector_cosine_ops) "
        "WITH (m=16, ef_construction=64)"
    )
    op.execute(
        "CREATE INDEX ON job_postings USING hnsw (embedding vector_cosine_ops) "
        "WITH (m=16, ef_construction=64)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS candidates_embedding_idx")
    op.execute("DROP INDEX IF EXISTS job_postings_embedding_idx")
