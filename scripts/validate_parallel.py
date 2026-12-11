"""Phase 8 — parallel-run validation script.

Runs both the legacy keyword pipeline and the new vector pipeline against
the three test CVs and logs a comparison. Run inside the container:

    docker compose exec app python scripts/validate_parallel.py
"""
import asyncio
import json
import logging
import os
import sys

# Ensure project root is on path when run directly
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from dotenv import load_dotenv
load_dotenv()

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
logger = logging.getLogger("validate_parallel")

TEST_CVS = [
    ("cv_a", "cvs/cv_a.txt"),
    ("cv_b", "cvs/cv_b.txt"),
    ("cv_c", "cvs/cv_c.txt"),
]


def _run_legacy(cv_id: str, path: str) -> dict:
    from matching.run import run_pipeline
    result, embedding = run_pipeline(cv_id, path)
    return {
        "isco_unit": result.profile.isco_unit_group,
        "seniority": result.profile.seniority_level,
        "legacy_top5": [
            {"title": m.listing.title, "score": m.score}
            for m in result.matches[:5]
        ],
        "embedding_dims": len(embedding),
    }


async def _run_vector(cv_id: str, path: str, pool) -> dict:
    from matching.run import run_pipeline
    from matching.match import match_job_postings
    from backend import db

    result, embedding = run_pipeline(cv_id, path)
    candidate_id = await db.insert_candidate(pool, cv_id + "_validate", result.profile, embedding)

    report = await match_job_postings(
        pool,
        embedding,
        result.profile.isco_unit_group,
        result.profile.isco_minor_group,
        result.profile.isco_major_group,
        result.profile.seniority_level,
    )

    return {
        "candidate_id": candidate_id,
        "isco_unit": result.profile.isco_unit_group,
        "fallback_tier": report.fallback_tier,
        "fallback_label": report.fallback_label,
        "vector_top5": [
            {"title": r.title, "score": r.final_score, "distance": r.distance}
            for r in report.results[:5]
        ],
    }


async def main():
    from backend import db

    await db.connect()
    pool = db.get_pool()

    for cv_id, path in TEST_CVS:
        if not os.path.exists(path):
            logger.warning("Skipping %s — file not found at %s", cv_id, path)
            continue

        logger.info("=" * 60)
        logger.info("Processing %s (%s)", cv_id, path)

        legacy = _run_legacy(cv_id, path)
        logger.info("[%s] legacy: ISCO=%s seniority=%s top_match=%s",
                    cv_id, legacy["isco_unit"], legacy["seniority"],
                    legacy["legacy_top5"][0] if legacy["legacy_top5"] else "EMPTY")

        vector = await _run_vector(cv_id, path, pool)
        logger.info("[%s] vector: ISCO=%s fallback=%s top_match=%s",
                    cv_id, vector["isco_unit"], vector["fallback_label"],
                    vector["vector_top5"][0] if vector["vector_top5"] else "EMPTY")

        # Pass criteria
        isco_ok = isinstance(legacy["isco_unit"], int) and len(str(abs(legacy["isco_unit"]))) == 4
        logger.info("[%s] ISCO is 4-digit integer: %s", cv_id, "PASS" if isco_ok else "FAIL")

        if cv_id == "cv_a":
            new_nonempty = len(vector["vector_top5"]) > 0
            legacy_empty = len(legacy["legacy_top5"]) == 0
            logger.info("[cv_a] career-switcher test — vector non-empty: %s, legacy empty: %s",
                        "PASS" if new_nonempty else "FAIL",
                        "expected" if legacy_empty else "also has results")

    await db.disconnect()
    logger.info("Validation complete.")


if __name__ == "__main__":
    asyncio.run(main())
