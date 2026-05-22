import logging
import os
import time

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential

from matching.models import ExtractedProfile, NormalizedProfile

logger = logging.getLogger(__name__)

ESCO_BASE       = os.getenv("ESCO_BASE_URL", "https://ec.europa.eu/esco/api")
SCORE_THRESHOLD = float(os.getenv("ESCO_SCORE_THRESHOLD", "5.0"))
REQUEST_DELAY   = float(os.getenv("ESCO_REQUEST_DELAY", "0.2"))

# Module-level cache: avoids re-fetching the same occupation resource across requests.
# ESCO occupation data is stable — safe to cache for the process lifetime.
_occupation_cache: dict[str, dict] = {}

SENIORITY_MAP = {"junior": 1, "mid": 2, "senior": 3, "unclear": 0}


@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=1, max=5))
def _esco_search(text: str, type_: str) -> list[dict]:
    r = httpx.get(
        f"{ESCO_BASE}/search",
        params={"language": "en", "type": type_, "text": text, "limit": 3},
        timeout=10,
    )
    r.raise_for_status()
    return r.json().get("_embedded", {}).get("results", [])


@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=1, max=5))
def _esco_resource_occupation(uri: str) -> dict:
    if uri in _occupation_cache:
        return _occupation_cache[uri]
    r = httpx.get(
        f"{ESCO_BASE}/resource/occupation",
        params={"uri": uri, "language": "en"},
        timeout=10,
    )
    r.raise_for_status()
    data = r.json()
    _occupation_cache[uri] = data
    return data


def normalize(profile: ExtractedProfile) -> NormalizedProfile:
    # --- Skills (unchanged logic) ---
    skill_uris: list[str] = []
    fallback_skills: list[str] = []

    for skill in profile.skills_mentioned:
        time.sleep(REQUEST_DELAY)
        results = _esco_search(skill, "skill")
        if results and results[0].get("score", 0) >= SCORE_THRESHOLD:
            skill_uris.append(results[0]["uri"])
        else:
            score = results[0].get("score", 0) if results else "no results"
            logger.warning("SKILL FALLBACK: '%s' (score=%s)", skill, score)
            fallback_skills.append(skill)

    # --- Occupations (fixed) ---
    # Use suggested_job_roles first — Gemini-inferred terms match ESCO search
    # better than raw job titles copied verbatim from a CV.
    search_inputs = list(profile.suggested_job_roles) + list(profile.raw_titles)
    seen: set[str] = set()
    unique_inputs = [x for x in search_inputs if not (x in seen or seen.add(x))]

    occupation_uris: list[str] = []
    isco_ints: list[int] = []
    occupation_labels: list[str] = []
    alternative_labels: list[str] = []
    essential_skill_uris: list[str] = []

    for term in unique_inputs:
        time.sleep(REQUEST_DELAY)
        results = _esco_search(term, "occupation")
        if not results or results[0].get("score", 0) < SCORE_THRESHOLD:
            score = results[0].get("score", 0) if results else "no results"
            logger.warning("OCC FALLBACK: '%s' (score=%s)", term, score)
            continue

        top = results[0]
        uri = top["uri"]
        occupation_uris.append(uri)
        occupation_labels.append(top["title"])

        time.sleep(REQUEST_DELAY)
        try:
            resource = _esco_resource_occupation(uri)
        except Exception as e:
            logger.warning("Resource fetch failed for %s: %s", uri, e)
            continue

        # Parse ISCO code from iscoGroup.uri
        # Format: "http://data.europa.eu/esco/isco/C2512" → strip prefix+C → int 2512
        isco_uri = resource.get("iscoGroup", {}).get("uri", "")
        if isco_uri:
            segment = isco_uri.rstrip("/").split("/")[-1].lstrip("Cc")
            if segment.isdigit():
                isco_ints.append(int(segment))

        alt = resource.get("alternativeLabel", {}).get("en", [])
        alternative_labels.extend(alt)

        essential = resource.get("hasEssentialSkill", [])
        essential_skill_uris.extend(
            item["uri"] for item in essential if isinstance(item, dict) and "uri" in item
        )

    # Derive ISCO hierarchy from first valid unit group found
    isco_unit  = isco_ints[0] if isco_ints else None
    isco_minor = isco_unit // 10   if isco_unit is not None else None
    isco_major = isco_unit // 1000 if isco_unit is not None else None

    logger.info(
        "Normalized — ISCO=%s skills=%d/%d occ=%d alt_labels=%d",
        isco_unit,
        len(skill_uris),
        len(profile.skills_mentioned),
        len(occupation_uris),
        len(alternative_labels),
    )

    return NormalizedProfile(
        esco_skill_uris=list(dict.fromkeys(skill_uris)),
        esco_occupation_uris=list(dict.fromkeys(occupation_uris)),
        isco_unit_group=isco_unit,
        isco_minor_group=isco_minor,
        isco_major_group=isco_major,
        occupation_labels=list(dict.fromkeys(occupation_labels)),
        alternative_labels=list(dict.fromkeys(alternative_labels)),
        essential_skill_uris=list(dict.fromkeys(essential_skill_uris)),
        fallback_skills=fallback_skills,
        inferred_seniority=profile.inferred_seniority,
        seniority_level=SENIORITY_MAP.get(profile.inferred_seniority, 0),
        skills_mentioned=list(profile.skills_mentioned),
        suggested_job_roles=list(profile.suggested_job_roles),
        raw_titles=list(profile.raw_titles),
        project_descriptions=list(profile.project_descriptions),
    )
