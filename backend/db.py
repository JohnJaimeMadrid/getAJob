import os
from typing import Optional

import asyncpg
from pgvector.asyncpg import register_vector

from matching.models import Listing, NormalizedProfile

_pool: asyncpg.Pool | None = None


async def connect() -> None:
    global _pool
    url = os.environ["DATABASE_URL"].replace("postgresql+asyncpg://", "postgresql://")
    # register_vector as init: runs once per new connection, so every conn in the pool
    # has the pgvector codec registered — no need to call it per-acquire.
    _pool = await asyncpg.create_pool(url, min_size=2, max_size=10, init=register_vector)


async def disconnect() -> None:
    if _pool:
        await _pool.close()


def get_pool() -> asyncpg.Pool:
    assert _pool is not None, "DB pool not initialised — lifespan not running?"
    return _pool


async def insert_candidate(
    pool: asyncpg.Pool,
    cv_id: str,
    norm: NormalizedProfile,
    embedding: list[float],
) -> str:
    async with pool.acquire() as conn:

        candidate_id = await conn.fetchval(
            """
            INSERT INTO candidates (
                cv_id, embedding,
                isco_unit_group, isco_minor_group, isco_major_group,
                seniority_level,
                esco_occupation_uri,
                alternative_labels, essential_skill_uris,
                esco_skill_uris, skills_mentioned,
                suggested_job_roles, raw_titles,
                occupation_labels, fallback_skills
            ) VALUES (
                $1, $2,
                $3, $4, $5,
                $6,
                $7,
                $8, $9,
                $10, $11,
                $12, $13,
                $14, $15
            )
            RETURNING id
            """,
            cv_id,
            embedding,
            norm.isco_unit_group,
            norm.isco_minor_group,
            norm.isco_major_group,
            norm.seniority_level,
            norm.esco_occupation_uris[0] if norm.esco_occupation_uris else None,
            norm.alternative_labels,
            norm.essential_skill_uris,
            norm.esco_skill_uris,
            norm.skills_mentioned,
            norm.suggested_job_roles,
            norm.raw_titles,
            norm.occupation_labels,
            norm.fallback_skills,
        )
        return str(candidate_id)


async def insert_job_posting(
    pool: asyncpg.Pool,
    listing: Listing,
    isco_unit: Optional[int],
    isco_minor: Optional[int],
    isco_major: Optional[int],
    seniority: int,
    embedding: list[float],
) -> str:
    async with pool.acquire() as conn:

        job_id = await conn.fetchval(
            """
            INSERT INTO job_postings (
                title, company, source, url, embedding,
                isco_unit_group, isco_minor_group, isco_major_group,
                seniority_level, description, tags
            ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11)
            ON CONFLICT (url) DO UPDATE SET
                embedding = EXCLUDED.embedding,
                title = EXCLUDED.title,
                description = EXCLUDED.description,
                tags = EXCLUDED.tags,
                isco_unit_group = EXCLUDED.isco_unit_group
            RETURNING id
            """,
            listing.title,
            listing.company,
            listing.source,
            listing.url or f"manual:{listing.title[:40]}",
            embedding,
            isco_unit,
            isco_minor,
            isco_major,
            seniority,
            listing.description,
            listing.tags,
        )
        return str(job_id)


async def get_candidate(pool: asyncpg.Pool, candidate_id: str) -> dict | None:
    async with pool.acquire() as conn:

        row = await conn.fetchrow(
            """
            SELECT id, cv_id, embedding,
                   isco_unit_group, isco_minor_group, isco_major_group,
                   seniority_level, skills_mentioned
            FROM candidates
            WHERE id = $1
            """,
            candidate_id,
        )
        if row is None:
            return None
        return {
            "id": str(row["id"]),
            "cv_id": row["cv_id"],
            "embedding": list(row["embedding"]),
            "isco_unit_group": row["isco_unit_group"],
            "isco_minor_group": row["isco_minor_group"],
            "isco_major_group": row["isco_major_group"],
            "seniority_level": row["seniority_level"],
            "skills_mentioned": list(row["skills_mentioned"] or []),
        }
