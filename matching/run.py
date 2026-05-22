import logging

from dotenv import load_dotenv

from matching.extract   import extract
from matching.fetch     import fetch_all
from matching.ingest    import ingest
from matching.match     import match_legacy
from matching.models    import CVResult
from matching.normalize import normalize

load_dotenv()

logger = logging.getLogger(__name__)


def run_pipeline(cv_id: str, path: str) -> CVResult:
    """Hot path: ingest → extract → normalize → fetch → match.

    Embed and DB insert are intentionally excluded — on memory-constrained
    hardware, loading nomic-embed-text while qwen2.5 is still active causes
    severe swapping. Embedding is deferred to a background async task in
    backend/main.py so the user gets results as soon as matching is done.
    """
    logger.info("Processing: %s", cv_id)

    raw = ingest(path)
    logger.info("[1/4] Ingested — %d chars", len(raw.raw_text))

    profile = extract(raw)
    logger.info("[2/4] Extracted — %d skills, seniority=%s, suggested_roles=%s",
                len(profile.skills_mentioned), profile.inferred_seniority,
                profile.suggested_job_roles)

    norm = normalize(profile)
    logger.info("[3/4] Normalized — ISCO=%s skills=%d/%d fallback=%d",
                norm.isco_unit_group,
                len(norm.esco_skill_uris),
                len(profile.skills_mentioned),
                len(norm.fallback_skills))

    search_terms = norm.occupation_labels or norm.suggested_job_roles
    listings = fetch_all(search_terms)
    logger.info("[4/4] Fetched %d listings, running legacy match", len(listings))

    results = match_legacy(norm, listings)

    return CVResult(
        cv_id=cv_id,
        profile=norm,
        top_skills=profile.skills_mentioned[:5],
        matches=results,
    )
