import logging
import os
import time

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential

from matching.models import ExtractedProfile, NormalizedProfile

logger = logging.getLogger(__name__)

ESCO_BASE     = os.getenv("ESCO_BASE_URL", "https://ec.europa.eu/esco/api")
REQUEST_DELAY = float(os.getenv("ESCO_REQUEST_DELAY", "0.2"))
# Max occupation search terms — the LLM often emits junk in raw_titles that wastes API calls.
MAX_OCC_INPUTS = int(os.getenv("ESCO_MAX_OCC_INPUTS", "5"))

_SKILL_URI_PREFIX      = "http://data.europa.eu/esco/skill/"
_OCCUPATION_URI_PREFIX = "http://data.europa.eu/esco/occupation/"

# Module-level cache: avoids re-fetching the same occupation resource across requests.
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


def _valid_skill_result(results: list[dict]) -> str | None:
    """Return the top skill URI if ESCO returned a valid skill entry, else None.

    The ESCO API score field is unreliable (frequently returns 0 even for exact
    matches since their backend scoring changed). We validate by URI prefix instead:
    a result whose URI begins with the canonical skill namespace is a genuine match.
    """
    if not results:
        return None
    top = results[0]
    uri = top.get("uri", "")
    if uri.startswith(_SKILL_URI_PREFIX):
        score = top.get("score", "n/a")
        logger.debug("SKILL MATCH: '%s' uri=%s score=%s", top.get("title"), uri, score)
        return uri
    return None


def _valid_occupation_result(results: list[dict]) -> tuple[str, str] | None:
    """Return (uri, title) if ESCO returned a genuine occupation entry, else None."""
    if not results:
        return None
    top = results[0]
    uri = top.get("uri", "")
    if uri.startswith(_OCCUPATION_URI_PREFIX):
        return uri, top.get("title", "")
    return None


def normalize(profile: ExtractedProfile) -> NormalizedProfile:
    # --- Skills ---
    skill_uris: list[str] = []
    fallback_skills: list[str] = []

    for skill in profile.skills_mentioned:
        time.sleep(REQUEST_DELAY)
        try:
            results = _esco_search(skill, "skill")
        except Exception as e:
            logger.warning("ESCO skill search failed for '%s': %s", skill, e)
            fallback_skills.append(skill)
            continue

        uri = _valid_skill_result(results)
        if uri:
            skill_uris.append(uri)
        else:
            score = results[0].get("score", "n/a") if results else "no results"
            logger.warning("SKILL FALLBACK: '%s' (score=%s, uri_prefix_mismatch=%s)",
                           skill, score, results[0].get("uri", "")[:50] if results else "")
            fallback_skills.append(skill)

    # --- Occupations ---
    # Cap to MAX_OCC_INPUTS — raw_titles from the LLM often includes garbage (skills,
    # references, phone numbers) that wastes API calls and adds no ISCO signal.
    search_inputs = list(profile.suggested_job_roles) + list(profile.raw_titles)
    seen: set[str] = set()
    unique_inputs = [x for x in search_inputs if not (x in seen or seen.add(x))]
    unique_inputs = unique_inputs[:MAX_OCC_INPUTS]

    occupation_uris: list[str] = []
    isco_ints: list[int] = []
    occupation_labels: list[str] = []
    alternative_labels: list[str] = []
    essential_skill_uris: list[str] = []

    for term in unique_inputs:
        time.sleep(REQUEST_DELAY)
        try:
            results = _esco_search(term, "occupation")
        except Exception as e:
            logger.warning("ESCO occupation search failed for '%s': %s", term, e)
            continue

        match = _valid_occupation_result(results)
        if not match:
            score = results[0].get("score", "n/a") if results else "no results"
            logger.warning("OCC FALLBACK: '%s' (score=%s, uri=%s)",
                           term, score, results[0].get("uri", "")[:60] if results else "")
            continue

        uri, title = match
        occupation_uris.append(uri)
        occupation_labels.append(title)

        time.sleep(REQUEST_DELAY)
        try:
            resource = _esco_resource_occupation(uri)
        except Exception as e:
            logger.warning("Resource fetch failed for %s: %s", uri, e)
            continue

        # Parse ISCO code: "http://data.europa.eu/esco/isco/C2512" → 2512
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

    isco_unit  = isco_ints[0] if isco_ints else None
    isco_minor = isco_unit // 10   if isco_unit is not None else None
    isco_major = isco_unit // 1000 if isco_unit is not None else None

    logger.info(
        "Normalized — ISCO=%s skills=%d/%d (fallback=%d) occ=%d alt_labels=%d",
        isco_unit,
        len(skill_uris),
        len(profile.skills_mentioned),
        len(fallback_skills),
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
