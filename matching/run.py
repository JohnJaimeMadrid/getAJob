import logging

from dotenv import load_dotenv

from matching.embed     import build_prose_summary, embed
from matching.extract   import extract
from matching.fetch     import fetch_all
from matching.ingest    import ingest
from matching.match     import match_legacy
from matching.models    import CVResult
from matching.normalize import normalize

load_dotenv()

logger = logging.getLogger(__name__)


def run_pipeline(cv_id: str, path: str) -> tuple[CVResult, list[float]]:
    logger.info("Processing: %s", cv_id)

    raw = ingest(path)
    logger.info("[1/5] Ingested — %d chars", len(raw.raw_text))

    profile = extract(raw)
    logger.info("[2/5] Extracted — %d skills, seniority=%s, suggested_roles=%s",
                len(profile.skills_mentioned), profile.inferred_seniority,
                profile.suggested_job_roles)

    norm = normalize(profile)
    logger.info("[3/5] Normalized — ISCO=%s skills=%d/%d",
                norm.isco_unit_group, len(norm.esco_skill_uris), len(profile.skills_mentioned))

    prose = build_prose_summary(norm)
    embedding = embed(prose)
    logger.info("[4/5] Embedded — %d dims", len(embedding))

    search_terms = norm.occupation_labels or norm.suggested_job_roles
    listings = fetch_all(search_terms)
    logger.info("[5/5] Fetched %d listings, running legacy keyword match", len(listings))

    results = match_legacy(norm, listings)

    return CVResult(
        cv_id=cv_id,
        profile=norm,
        top_skills=profile.skills_mentioned[:5],
        matches=results,
    ), embedding
