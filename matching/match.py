import logging
import os
import time
from typing import Optional

import httpx

from matching.models import (
    CandidateMatch,
    JobPostingMatch,
    Listing,
    MatchReport,
    MatchResult,
    NormalizedProfile,
)

logger = logging.getLogger(__name__)

ESCO_BASE     = os.getenv("ESCO_BASE_URL", "https://ec.europa.eu/esco/api")
REQUEST_DELAY = float(os.getenv("ESCO_REQUEST_DELAY", "0.2"))

# --- Legacy keyword-based match (kept for Phase 8 parallel-run validation) ---

def _resolve_esco_label(uri: str) -> str:
    try:
        response = httpx.get(
            f"{ESCO_BASE}/resource/skill",
            params={"uri": uri, "language": "en"},
            timeout=10,
        )
        response.raise_for_status()
        return response.json().get("title", "")
    except Exception as e:
        logger.warning("Could not resolve ESCO URI %s: %s", uri, e)
        return ""


def _score_listing(
    listing: Listing,
    skill_labels: list[str],
    fallback_skills: list[str],
) -> tuple[float, list[str]]:
    total = len(skill_labels) + len(fallback_skills)
    if total == 0:
        return 0.0, []

    haystack = " ".join([listing.title, listing.description, *listing.tags]).lower()
    raw_score = 0.0
    matched: list[str] = []

    for label in skill_labels:
        if label.lower() in haystack:
            raw_score += 1.0
            matched.append(label)

    for skill in fallback_skills:
        if skill.lower() in haystack:
            raw_score += 0.5
            matched.append(skill)

    return round(raw_score / total, 3), matched


def match_legacy(profile: NormalizedProfile, listings: list[Listing]) -> list[MatchResult]:
    skill_labels: list[str] = []
    for uri in profile.esco_skill_uris:
        label = _resolve_esco_label(uri)
        if label:
            skill_labels.append(label)
        time.sleep(REQUEST_DELAY)

    logger.info("Resolved %d/%d ESCO skill URIs", len(skill_labels), len(profile.esco_skill_uris))

    occ_terms = [label.lower() for label in profile.occupation_labels + profile.alternative_labels]

    if occ_terms:
        pool = [l for l in listings if any(t in l.title.lower() for t in occ_terms)]
        logger.info("Occupation filter: %d → %d listings", len(listings), len(pool))
    else:
        pool = listings
        logger.info("No occupation labels — scoring full pool (%d listings)", len(pool))

    scored: list[tuple[float, list[str], Listing]] = []
    for listing in pool:
        score, matched = _score_listing(listing, skill_labels, profile.fallback_skills)
        if score == 0.0:
            continue
        scored.append((score, matched, listing))

    scored.sort(key=lambda item: item[0], reverse=True)

    return [
        MatchResult(rank=i + 1, listing=listing, score=score, matched_skills=matched)
        for i, (score, matched, listing) in enumerate(scored[:5])
    ]


# --- SQL vector match (Phase 4) ---

def _rerank_candidates(
    rows: list,
    seniority: int,
    job_skills: list[str],
) -> list[CandidateMatch]:
    results: list[CandidateMatch] = []
    for row in rows:
        distance    = float(row["distance"])
        similarity  = max(0.0, 1.0 - distance)
        row_skills  = list(row["skills_mentioned"] or [])
        row_sen     = row["seniority_level"]
        seniority_gap = abs(seniority - row_sen)
        skill_overlap = len(set(row_skills) & set(job_skills)) if job_skills else 0
        final_score = similarity + 0.1 * skill_overlap - 0.05 * seniority_gap

        results.append(CandidateMatch(
            candidate_id=str(row["id"]),
            cv_id=row["cv_id"] or "",
            distance=round(distance, 4),
            similarity=round(similarity, 4),
            skills_mentioned=row_skills,
            seniority_level=row_sen,
            isco_unit_group=row["isco_unit_group"],
            final_score=round(final_score, 4),
        ))

    results.sort(key=lambda x: x.final_score, reverse=True)
    return results[:10]


def _rerank_job_postings(
    rows: list,
    seniority: int,
) -> list[JobPostingMatch]:
    results: list[JobPostingMatch] = []
    for row in rows:
        distance   = float(row["distance"])
        similarity = max(0.0, 1.0 - distance)
        row_sen    = row["seniority_level"]
        seniority_gap = abs(seniority - row_sen)
        final_score = similarity - 0.05 * seniority_gap

        results.append(JobPostingMatch(
            job_posting_id=str(row["id"]),
            title=row["title"] or "",
            company=row["company"] or "",
            url=row["url"] or "",
            distance=round(distance, 4),
            similarity=round(similarity, 4),
            seniority_level=row_sen,
            isco_unit_group=row["isco_unit_group"],
            final_score=round(final_score, 4),
        ))

    results.sort(key=lambda x: x.final_score, reverse=True)
    return results[:10]


async def _fetch_rows(pool, sql: str, params: list) -> list:
    async with pool.acquire() as conn:
        return await conn.fetch(sql, *params)


_CANDIDATE_SELECT = """
    SELECT id, cv_id, embedding <=> $1 AS distance,
           skills_mentioned, seniority_level, isco_unit_group
    FROM candidates
    WHERE embedding IS NOT NULL
      AND ({where_clause})
    ORDER BY distance
    LIMIT 50
"""

_JOB_SELECT = """
    SELECT id, title, company, url, embedding <=> $1 AS distance,
           seniority_level, isco_unit_group
    FROM job_postings
    WHERE embedding IS NOT NULL
      AND ({where_clause})
    ORDER BY distance
    LIMIT 50
"""


async def match_candidates(
    pool,
    job_embedding: list[float],
    isco_unit: Optional[int],
    isco_minor: Optional[int],
    isco_major: Optional[int],
    seniority: int,
    job_skills: Optional[list[str]] = None,
) -> MatchReport:
    tiers: list[tuple[int, str, str, list]] = []

    if isco_unit is not None:
        tiers.append((
            0, "exact_unit",
            "isco_unit_group = $2 AND seniority_level BETWEEN $3 AND $4",
            [job_embedding, isco_unit, seniority - 1, seniority + 1],
        ))
    if isco_minor is not None:
        tiers.append((
            1, "minor_group",
            "isco_minor_group = $2 AND seniority_level BETWEEN $3 AND $4",
            [job_embedding, isco_minor, seniority - 1, seniority + 1],
        ))
    if isco_major is not None:
        tiers.append((
            2, "major_group",
            "isco_major_group = $2 AND seniority_level BETWEEN $3 AND $4",
            [job_embedding, isco_major, seniority - 1, seniority + 1],
        ))
    tiers.append((3, "unranked", "TRUE", [job_embedding]))

    for tier, label, where_clause, params in tiers:
        sql = _CANDIDATE_SELECT.format(where_clause=where_clause)
        rows = await _fetch_rows(pool, sql, params)
        if rows:
            results = _rerank_candidates(rows, seniority, job_skills or [])
            logger.info("match_candidates: tier=%s label=%s results=%d", tier, label, len(results))
            return MatchReport(results=results, fallback_tier=tier, fallback_label=label)

    return MatchReport(results=[], fallback_tier=3, fallback_label="unranked")


async def match_job_postings(
    pool,
    candidate_embedding: list[float],
    isco_unit: Optional[int],
    isco_minor: Optional[int],
    isco_major: Optional[int],
    seniority: int,
) -> MatchReport:
    tiers: list[tuple[int, str, str, list]] = []

    if isco_unit is not None:
        tiers.append((
            0, "exact_unit",
            "isco_unit_group = $2 AND seniority_level BETWEEN $3 AND $4",
            [candidate_embedding, isco_unit, seniority - 1, seniority + 1],
        ))
    if isco_minor is not None:
        tiers.append((
            1, "minor_group",
            "isco_minor_group = $2 AND seniority_level BETWEEN $3 AND $4",
            [candidate_embedding, isco_minor, seniority - 1, seniority + 1],
        ))
    if isco_major is not None:
        tiers.append((
            2, "major_group",
            "isco_major_group = $2 AND seniority_level BETWEEN $3 AND $4",
            [candidate_embedding, isco_major, seniority - 1, seniority + 1],
        ))
    tiers.append((3, "unranked", "TRUE", [candidate_embedding]))

    for tier, label, where_clause, params in tiers:
        sql = _JOB_SELECT.format(where_clause=where_clause)
        rows = await _fetch_rows(pool, sql, params)
        if rows:
            results = _rerank_job_postings(rows, seniority)
            logger.info("match_job_postings: tier=%s label=%s results=%d", tier, label, len(results))
            return MatchReport(results=results, fallback_tier=tier, fallback_label=label)

    return MatchReport(results=[], fallback_tier=3, fallback_label="unranked")
