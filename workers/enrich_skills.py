import asyncio
import logging
import os
import time

import httpx
import asyncpg
from tenacity import retry, stop_after_attempt, wait_exponential

logger = logging.getLogger(__name__)

ESCO_BASE             = os.getenv("ESCO_BASE_URL", "https://ec.europa.eu/esco/api")
SKILL_SCORE_THRESHOLD = float(os.getenv("ESCO_SKILL_SCORE_THRESHOLD", "3.0"))
REQUEST_DELAY         = float(os.getenv("ESCO_REQUEST_DELAY", "0.2"))
BATCH_SIZE            = 20


@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=1, max=5))
def _esco_search_skill(text: str) -> list[dict]:
    r = httpx.get(
        f"{ESCO_BASE}/search",
        params={"language": "en", "type": "skill", "text": text, "limit": 3},
        timeout=10,
    )
    r.raise_for_status()
    return r.json().get("_embedded", {}).get("results", [])


async def enrich_batch(pool: asyncpg.Pool) -> None:
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT id, skills_mentioned
            FROM candidates
            WHERE esco_skill_uris = '{}'
               OR esco_skill_uris IS NULL
            LIMIT $1
            """,
            BATCH_SIZE,
        )

    if not rows:
        return

    logger.info("enrich_batch: processing %d candidates", len(rows))
    loop = asyncio.get_running_loop()

    for row in rows:
        candidate_id = row["id"]
        skills = list(row["skills_mentioned"] or [])
        uris: list[str] = []

        for skill in skills:
            time.sleep(REQUEST_DELAY)
            try:
                results = await loop.run_in_executor(None, _esco_search_skill, skill)
                if results and results[0].get("score", 0) >= SKILL_SCORE_THRESHOLD:
                    uris.append(results[0]["uri"])
            except Exception as e:
                logger.warning("ESCO skill lookup failed for '%s': %s", skill, e)

        async with pool.acquire() as conn:
            await conn.execute(
                "UPDATE candidates SET esco_skill_uris = $1 WHERE id = $2",
                list(dict.fromkeys(uris)),
                candidate_id,
            )

    logger.info("enrich_batch: done — %d candidates enriched", len(rows))
