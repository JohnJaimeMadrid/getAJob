"""initial schema — candidates and job_postings with pgvector

Revision ID: 0001
Revises:
Create Date: 2026-05-21
"""
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute("CREATE EXTENSION IF NOT EXISTS pgcrypto")

    op.execute("""
        CREATE TABLE candidates (
            id                  uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
            created_at          timestamptz NOT NULL DEFAULT now(),
            cv_id               text,
            embedding           vector(768),
            isco_unit_group     smallint,
            isco_minor_group    smallint,
            isco_major_group    smallint,
            seniority_level     smallint    NOT NULL DEFAULT 0,
            esco_occupation_uri text,
            alternative_labels  text[]      NOT NULL DEFAULT '{}',
            essential_skill_uris text[]     NOT NULL DEFAULT '{}',
            esco_skill_uris     text[]      NOT NULL DEFAULT '{}',
            skills_mentioned    text[]      NOT NULL DEFAULT '{}',
            suggested_job_roles text[]      NOT NULL DEFAULT '{}',
            raw_titles          text[]      NOT NULL DEFAULT '{}',
            occupation_labels   text[]      NOT NULL DEFAULT '{}',
            fallback_skills     text[]      NOT NULL DEFAULT '{}'
        )
    """)

    op.execute("""
        CREATE TABLE job_postings (
            id                   uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
            created_at           timestamptz NOT NULL DEFAULT now(),
            title                text,
            company              text,
            source               text,
            url                  text        UNIQUE,
            embedding            vector(768),
            isco_unit_group      smallint,
            isco_minor_group     smallint,
            isco_major_group     smallint,
            seniority_level      smallint    NOT NULL DEFAULT 0,
            description          text,
            tags                 text[]      NOT NULL DEFAULT '{}',
            essential_skill_uris text[]      NOT NULL DEFAULT '{}'
        )
    """)

    # btree indexes for ISCO filtering and seniority range queries
    op.execute("CREATE INDEX ON candidates (isco_unit_group)")
    op.execute("CREATE INDEX ON candidates (seniority_level)")
    op.execute("CREATE INDEX ON job_postings (isco_unit_group)")
    op.execute("CREATE INDEX ON job_postings (seniority_level)")

    # HNSW index on embeddings added in Phase 3 migration once rows are populated


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS job_postings")
    op.execute("DROP TABLE IF EXISTS candidates")
