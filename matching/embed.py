import os

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential

from matching.models import Listing, NormalizedProfile

OLLAMA_HOST = os.getenv("OLLAMA_HOST", "http://ollama:11434")
EMBED_MODEL = os.getenv("EMBED_MODEL", "nomic-embed-text")


def build_prose_summary(norm: NormalizedProfile) -> str:
    parts = (
        norm.skills_mentioned
        + norm.suggested_job_roles
        + norm.project_descriptions
        + norm.alternative_labels
    )
    return " ".join(p for p in parts if p)


def build_prose_summary_job(listing: Listing) -> str:
    parts = [listing.title] + listing.tags + [listing.description[:300]]
    return " ".join(p for p in parts if p)


@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=1, max=5))
def embed(text: str) -> list[float]:
    r = httpx.post(
        f"{OLLAMA_HOST}/api/embeddings",
        json={"model": EMBED_MODEL, "prompt": text},
        timeout=60,
    )
    r.raise_for_status()
    return r.json()["embedding"]
