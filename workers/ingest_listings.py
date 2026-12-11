import asyncio
import logging
import os
import time
from typing import Optional

import httpx
import asyncpg
from tenacity import retry, stop_after_attempt, wait_exponential

from matching.embed  import build_prose_summary_job, embed
from matching.fetch  import fetch_all
from matching.models import Listing

logger = logging.getLogger(__name__)

ESCO_BASE       = os.getenv("ESCO_BASE_URL", "https://ec.europa.eu/esco/api")
SCORE_THRESHOLD = float(os.getenv("ESCO_SCORE_THRESHOLD", "5.0"))
REQUEST_DELAY   = float(os.getenv("ESCO_REQUEST_DELAY", "0.2"))

SENIORITY_TERMS = {
    1: ["junior", "entry", "graduate", "intern", "trainee"],
    3: ["senior", "lead", "principal", "staff", "director"],
}


def _infer_seniority(title: str) -> int:
    t = title.lower()
    for level, terms in SENIORITY_TERMS.items():
        if any(term in t for term in terms):
            return level
    return 2  # default mid


@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=1, max=5))
def _esco_search_occupation(text: str) -> list[dict]:
    r = httpx.get(
        f"{ESCO_BASE}/search",
        params={"language": "en", "type": "occupation", "text": text, "limit": 3},
        timeout=10,
    )
    r.raise_for_status()
    return r.json().get("_embedded", {}).get("results", [])


@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=1, max=5))
def _esco_resource_occupation(uri: str) -> dict:
    r = httpx.get(
        f"{ESCO_BASE}/resource/occupation",
        params={"uri": uri, "language": "en"},
        timeout=10,
    )
    r.raise_for_status()
    return r.json()


def _lookup_isco(title: str) -> tuple[Optional[int], Optional[int], Optional[int]]:
    try:
        time.sleep(REQUEST_DELAY)
        results = _esco_search_occupation(title)
        if not results or results[0].get("score", 0) < SCORE_THRESHOLD:
            return None, None, None
        uri = results[0]["uri"]
        time.sleep(REQUEST_DELAY)
        resource = _esco_resource_occupation(uri)
        isco_uri = resource.get("iscoGroup", {}).get("uri", "")
        if not isco_uri:
            return None, None, None
        segment = isco_uri.rstrip("/").split("/")[-1].lstrip("Cc")
        if not segment.isdigit():
            return None, None, None
        unit = int(segment)
        return unit, unit // 10, unit // 1000
    except Exception as e:
        logger.warning("ISCO lookup failed for '%s': %s", title, e)
        return None, None, None


def _embed_listing(listing: Listing) -> list[float]:
    prose = build_prose_summary_job(listing)
    return embed(prose)


async def ingest_listings(pool: asyncpg.Pool) -> None:
    from backend import db as db_module

    logger.info("ingest_listings: fetching from RemoteOK and Adzuna")
    loop = asyncio.get_event_loop()

    try:
        listings: list[Listing] = await loop.run_in_executor(None, fetch_all, [])
    except Exception as e:
        logger.error("ingest_listings: fetch failed: %s", e)
        return

    logger.info("ingest_listings: processing %d listings", len(listings))
    inserted = 0

    for listing in listings:
        try:
            isco_unit, isco_minor, isco_major = await loop.run_in_executor(
                None, _lookup_isco, listing.title
            )
            seniority = _infer_seniority(listing.title)
            embedding = await loop.run_in_executor(None, _embed_listing, listing)

            await db_module.insert_job_posting(
                pool, listing, isco_unit, isco_minor, isco_major, seniority, embedding
            )
            inserted += 1
        except Exception as e:
            logger.warning("ingest_listings: skipped '%s': %s", listing.title, e)

    logger.info("ingest_listings: done — %d/%d inserted/updated", inserted, len(listings))
