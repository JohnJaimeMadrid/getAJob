import logging

from dotenv import load_dotenv

from matching.ingest    import ingest
from matching.extract   import extract
from matching.normalize import normalize
from matching.match     import match
from matching.fetch     import fetch_all
from matching.models    import CVResult

load_dotenv()

logger = logging.getLogger(__name__)


def run_pipeline(cv_id: str, path: str) -> CVResult:
    logger.info("Processing: %s", cv_id)

    raw = ingest(path)
    logger.info("[1/5] Ingested — %d chars", len(raw.raw_text))

    profile = extract(raw)
    logger.info("[2/5] Extracted — %d skills, seniority=%s, suggested_roles=%s",
                len(profile.skills_mentioned), profile.inferred_seniority,
                profile.suggested_job_roles)

    norm = normalize(profile)
    logger.info("[3/5] Normalized — %d ESCO matches, %d fallback",
                len(norm.esco_skill_uris), len(norm.fallback_skills))

    search_terms = norm.occupation_labels or profile.suggested_job_roles
    logger.info("[4/5] Fetching listings for: %s", search_terms)
    listings = fetch_all(search_terms)
    logger.info("      Fetched %d listings", len(listings))

    results = match(norm, listings)
    logger.info("[5/5] Matched — %d results", len(results))

    return CVResult(
        cv_id=cv_id,
        profile=norm,
        top_skills=profile.skills_mentioned[:5],
        matches=results,
    )
