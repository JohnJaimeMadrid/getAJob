# fetch_listings.py
# ---------------------------------------------------------
# One-time script. Run before the demo to populate data/.
# Pulls from RemoteOK (no auth) and Adzuna (API key required).
# Output: data/listings_remoteok.json
#         data/listings_adzuna_{label}.json  (one file per label)
# ---------------------------------------------------------

import json
import os

import httpx
from dotenv import load_dotenv

load_dotenv()

# ── Config ────────────────────────────────────────────────
# Populate these after running Steps 1–3 on the three CVs
# and collecting all unique occupation_labels from NormalizedProfile.
OCCUPATION_LABELS: list[str] = [
    "Software developer",
    "Web developer",
    "Data analyst",
    # add more as needed
]

ADZUNA_COUNTRY = "gb"          # iso2 country code: gb | us | au | de | ...
DATA_DIR       = "data"


# ── Helpers ───────────────────────────────────────────────

def _ensure_data_dir() -> None:
    os.makedirs(DATA_DIR, exist_ok=True)


def _normalize_listing(raw: dict, source: str) -> dict:
    """Return a flat dict that maps 1:1 to the Listing dataclass."""
    if source == "remoteok":
        return {
            "title":       raw.get("position", ""),
            "company":     raw.get("company", ""),
            "description": (raw.get("description", "") or "")[:500],
            "tags":        raw.get("tags", []),
            "source":      "remoteok",
            "url":         raw.get("url", ""),
        }
    if source == "adzuna":
        return {
            "title":       raw.get("title", ""),
            "company":     raw.get("company", {}).get("display_name", ""),
            "description": (raw.get("description", "") or "")[:500],
            "tags":        [],           # Adzuna does not return tags
            "source":      "adzuna",
            "url":         raw.get("redirect_url", ""),
        }
    raise ValueError(f"Unknown source: {source}")


# ── Fetchers ──────────────────────────────────────────────

def fetch_remoteok() -> None:
    """
    Pull all current listings from RemoteOK.
    No auth required. Returns a flat JSON array; the first element is
    a metadata object (no "position" key) — filtered out below.
    """
    print("Fetching RemoteOK...")
    output_path = os.path.join(DATA_DIR, "listings_remoteok.json")

    response = httpx.get(
        "https://remoteok.com/api",
        headers={"User-Agent": "mvp-research/1.0"},
        timeout=15,
    )
    response.raise_for_status()

    raw_listings = [
        item for item in response.json()
        if isinstance(item, dict) and "position" in item
    ]

    normalized = [_normalize_listing(item, "remoteok") for item in raw_listings]

    with open(output_path, "w") as f:
        json.dump(normalized, f, indent=2)

    print(f"  ✓ {len(normalized)} listings → {output_path}")


def fetch_adzuna(occupation_labels: list[str], country: str) -> None:
    """
    Pull up to 20 listings per occupation label from Adzuna.
    Writes one JSON file per label to avoid a single oversized file.
    Requires ADZUNA_APP_ID and ADZUNA_APP_KEY in the environment.
    """
    app_id  = os.environ.get("ADZUNA_APP_ID")
    app_key = os.environ.get("ADZUNA_APP_KEY")

    if not app_id or not app_key:
        raise EnvironmentError(
            "ADZUNA_APP_ID and ADZUNA_APP_KEY must be set in the environment or .env file."
        )

    for label in occupation_labels:
        print(f"Fetching Adzuna: '{label}'...")

        response = httpx.get(
            f"https://api.adzuna.com/v1/api/jobs/{country}/search/1",
            params={
                "app_id":           app_id,
                "app_key":          app_key,
                "what":             label,
                "results_per_page": 20,
                "content-type":     "application/json",
            },
            timeout=15,
        )
        response.raise_for_status()

        raw_results = response.json().get("results", [])
        normalized  = [_normalize_listing(item, "adzuna") for item in raw_results]

        safe_label  = label.lower().replace(" ", "_")
        output_path = os.path.join(DATA_DIR, f"listings_adzuna_{safe_label}.json")

        with open(output_path, "w") as f:
            json.dump(normalized, f, indent=2)

        print(f"  ✓ {len(normalized)} listings → {output_path}")


# ── Entry point ───────────────────────────────────────────

if __name__ == "__main__":
    _ensure_data_dir()
    fetch_remoteok()
    fetch_adzuna(OCCUPATION_LABELS, ADZUNA_COUNTRY)
    print("\nDone. All listing snapshots saved to data/")