import logging
import os
import time

import httpx

from matching.models import Listing, MatchResult, NormalizedProfile

logger = logging.getLogger(__name__)

ESCO_BASE      = os.getenv("ESCO_BASE_URL", "https://ec.europa.eu/esco/api")
REQUEST_DELAY  = float(os.getenv("ESCO_REQUEST_DELAY", "0.2"))

SENIORITY_PENALTY_FACTOR = 0.3
SENIORITY_PENALTY_TERMS: dict[str, list[str]] = {
    "junior": ["senior", "lead", "principal", "staff", "director"],
    "senior": ["junior", "entry", "graduate", "intern", "trainee"],
}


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


def match(profile: NormalizedProfile, listings: list[Listing]) -> list[MatchResult]:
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

    penalty_terms = SENIORITY_PENALTY_TERMS.get(profile.inferred_seniority, [])
    scored: list[tuple[float, list[str], Listing]] = []

    for listing in pool:
        score, matched = _score_listing(listing, skill_labels, profile.fallback_skills)
        if score == 0.0:
            continue
        if any(term in listing.title.lower() for term in penalty_terms):
            score = round(score * SENIORITY_PENALTY_FACTOR, 3)
        scored.append((score, matched, listing))

    scored.sort(key=lambda item: item[0], reverse=True)

    return [
        MatchResult(rank=i + 1, listing=listing, score=score, matched_skills=matched)
        for i, (score, matched, listing) in enumerate(scored[:5])
    ]
