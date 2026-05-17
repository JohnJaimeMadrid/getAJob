import os
import httpx
from pipeline.models import Listing

ADZUNA_COUNTRY = os.getenv("ADZUNA_COUNTRY", "gb")


def _normalize_listing(raw: dict, source: str) -> Listing:
    if source == "remoteok":
        return Listing(
            title=raw.get("position", ""),
            company=raw.get("company", ""),
            description=(raw.get("description", "") or "")[:500],
            tags=raw.get("tags", []),
            source="remoteok",
            url=raw.get("url", ""),
        )
    if source == "adzuna":
        return Listing(
            title=raw.get("title", ""),
            company=raw.get("company", {}).get("display_name", ""),
            description=(raw.get("description", "") or "")[:500],
            tags=[],
            source="adzuna",
            url=raw.get("redirect_url", ""),
        )
    raise ValueError(f"Unknown source: {source}")


def fetch_remoteok() -> list[Listing]:
    response = httpx.get(
        "https://remoteok.com/api",
        headers={"User-Agent": "getajob/1.0"},
        timeout=15,
    )
    response.raise_for_status()
    raw_listings = [
        item for item in response.json()
        if isinstance(item, dict) and "position" in item
    ]
    return [_normalize_listing(item, "remoteok") for item in raw_listings]


def fetch_adzuna(search_terms: list[str]) -> list[Listing]:
    app_id  = os.environ["ADZUNA_APP_ID"]
    app_key = os.environ["ADZUNA_APP_KEY"]
    listings: list[Listing] = []

    for term in search_terms:
        response = httpx.get(
            f"https://api.adzuna.com/v1/api/jobs/{ADZUNA_COUNTRY}/search/1",
            params={
                "app_id":           app_id,
                "app_key":          app_key,
                "what":             term,
                "results_per_page": 20,
                "content-type":     "application/json",
            },
            timeout=15,
        )
        response.raise_for_status()
        raw_results = response.json().get("results", [])
        listings.extend(_normalize_listing(item, "adzuna") for item in raw_results)

    return listings


def fetch_all(search_terms: list[str]) -> list[Listing]:
    """Fetch from RemoteOK and Adzuna, deduplicate by URL."""
    all_listings = fetch_remoteok() + fetch_adzuna(search_terms)
    seen: set[str] = set()
    out: list[Listing] = []
    for listing in all_listings:
        if listing.url not in seen:
            seen.add(listing.url)
            out.append(listing)
    return out
