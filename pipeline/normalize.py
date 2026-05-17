import logging
import os
import time

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential

from pipeline.models import ExtractedProfile, NormalizedProfile

logger = logging.getLogger(__name__)

ESCO_BASE       = os.getenv("ESCO_BASE_URL", "https://ec.europa.eu/esco/api")
SCORE_THRESHOLD = float(os.getenv("ESCO_SCORE_THRESHOLD", "5.0"))
REQUEST_DELAY   = float(os.getenv("ESCO_REQUEST_DELAY", "0.2"))


@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=1, max=5))
def _esco_search(text: str, type_: str) -> list[dict]:
    r = httpx.get(
        f"{ESCO_BASE}/search",
        params={"language": "en", "type": type_, "text": text, "limit": 3},
        timeout=10
    )
    r.raise_for_status()
    return r.json().get("_embedded", {}).get("results", [])


def normalize(profile: ExtractedProfile) -> NormalizedProfile:
    skill_uris = []
    fallback_skills = []

    for skill in profile.skills_mentioned:
        time.sleep(REQUEST_DELAY)
        results = _esco_search(skill, "skill")
        if results and results[0].get("score", 0) >= SCORE_THRESHOLD:
            skill_uris.append(results[0]["uri"])
        else:
            score = results[0].get("score", 0) if results else "no results"
            logger.warning("FALLBACK: '%s' (score=%s)", skill, score)
            fallback_skills.append(skill)

    occupation_uris = []
    isco_codes = []
    occupation_labels = []

    for title in profile.raw_titles:
        time.sleep(REQUEST_DELAY)
        results = _esco_search(title, "occupation")
        if results:
            top = results[0]
            occupation_uris.append(top["uri"])
            occupation_labels.append(top["title"])
            uri_parts = top["uri"].split("/")
            if uri_parts:
                isco_codes.append(uri_parts[-1].split(".")[0])

    return NormalizedProfile(
        esco_skill_uris=skill_uris,
        esco_occupation_uris=occupation_uris,
        isco_codes=list(dict.fromkeys(isco_codes)),
        occupation_labels=list(dict.fromkeys(occupation_labels)),
        fallback_skills=fallback_skills,
        inferred_seniority=profile.inferred_seniority
    )
