# pipeline/match.py
# ---------------------------------------------------------
# Stage 1 — Occupation filter
#   Narrow the listing pool to titles that match the candidate's
#   ESCO occupation labels. If no labels exist (e.g. cv_b has no
#   formal titles), skip the filter and score the entire pool.
#
# Stage 2 — Skill overlap scoring
#   For each listing in the pool, count how many of the candidate's
#   skills appear in the listing text. ESCO-matched skills score 1.0
#   each; fallback (keyword) skills score 0.5 each. The raw score is
#   divided by total candidate skills to produce a 0.0–1.0 float.
#
# Seniority penalty
#   Listings whose title contains a term that conflicts with the
#   candidate's inferred seniority have their score multiplied by 0.3.
#   This adjusts rank — it does not remove listings from the results.
# ---------------------------------------------------------

import json
import os
import time

import httpx

from pipeline.models import Listing, MatchResult, NormalizedProfile

# ── Constants ─────────────────────────────────────────────

ESCO_BASE      = "https://ec.europa.eu/esco/api"
REQUEST_DELAY  = 0.2   # seconds between ESCO calls
SENIORITY_PENALTY_FACTOR = 0.3

# Terms in a listing title that conflict with the candidate's seniority.
# Matched listings are not removed — their score is multiplied by
# SENIORITY_PENALTY_FACTOR so they rank lower but remain visible.
SENIORITY_PENALTY_TERMS: dict[str, list[str]] = {
    "junior": ["senior", "lead", "principal", "staff", "director"],
    "senior": ["junior", "entry", "graduate", "intern", "trainee"],
}


# ── Loader ────────────────────────────────────────────────

def load_listings(data_dir: str = "data") -> list[Listing]:
    """
    Read all JSON snapshot files from data_dir and return a flat
    list of Listing objects. Each file must contain a list of dicts
    whose keys map 1:1 to the Listing dataclass fields.
    """
    listings: list[Listing] = []

    for filename in sorted(os.listdir(data_dir)):
        if not filename.endswith(".json"):
            continue
        filepath = os.path.join(data_dir, filename)
        with open(filepath) as f:
            raw: list[dict] = json.load(f)
        for item in raw:
            listings.append(Listing(**item))

    return listings


# ── ESCO URI resolver ─────────────────────────────────────

def _resolve_esco_label(uri: str) -> str:
    """
    Convert an ESCO skill URI into its English label.
    Called once per URI at the start of match(); results are held in
    memory for the duration of the run — no caching needed at MVP scale.

    Returns an empty string on any HTTP or parse error so the caller
    can skip this URI without crashing the pipeline.
    """
    try:
        response = httpx.get(
            f"{ESCO_BASE}/resource/skill",
            params={"uri": uri, "language": "en"},
            timeout=10,
        )
        response.raise_for_status()
        return response.json().get("title", "")
    except Exception as e:
        print(f"  WARN: could not resolve ESCO URI {uri}: {e}")
        return ""


# ── Scoring ───────────────────────────────────────────────

def _score_listing(
    listing: Listing,
    skill_labels: list[str],
    fallback_skills: list[str],
) -> tuple[float, list[str]]:
    """
    Score a single listing against the candidate's skill sets.

    skill_labels    — ESCO-normalized terms (weight 1.0 each)
    fallback_skills — raw terms that had no ESCO match (weight 0.5 each)

    Returns (normalized_score, matched_skill_names).
    normalized_score is raw_score / total_candidate_skills, so it
    reflects the proportion of the candidate's skills the listing covers.
    """
    total = len(skill_labels) + len(fallback_skills)
    if total == 0:
        return 0.0, []

    # Build a single lowercase search string from all listing text fields
    haystack = " ".join([
        listing.title,
        listing.description,
        *listing.tags,
    ]).lower()

    raw_score = 0.0
    matched:  list[str] = []

    for label in skill_labels:
        if label.lower() in haystack:
            raw_score += 1.0
            matched.append(label)

    for skill in fallback_skills:
        if skill.lower() in haystack:
            raw_score += 0.5    # lower weight: keyword match, not taxonomy match
            matched.append(skill)

    normalized = round(raw_score / total, 3)
    return normalized, matched


# ── Main entry point ──────────────────────────────────────

def match(profile: NormalizedProfile, listings: list[Listing]) -> list[MatchResult]:
    """
    Match a normalized candidate profile against a list of job listings.
    Returns the top 5 results sorted by score descending.

    Steps:
      1. Resolve ESCO skill URIs → human-readable labels (ESCO API calls).
      2. Filter listings by occupation label (Stage 1).
         If profile has no occupation labels (cv_b case), skip the filter.
      3. Score each listing in the pool (Stage 2).
      4. Apply seniority penalty to conflicting titles.
      5. Sort descending and return top 5 as MatchResult objects.
    """

    # ── 1. Resolve skill URIs to labels ───────────────────
    skill_labels: list[str] = []
    for uri in profile.esco_skill_uris:
        label = _resolve_esco_label(uri)
        if label:
            skill_labels.append(label)
        time.sleep(REQUEST_DELAY)

    print(f"  Resolved {len(skill_labels)}/{len(profile.esco_skill_uris)} ESCO skill URIs")

    # ── 2. Stage 1: occupation filter ─────────────────────
    occ_terms = [label.lower() for label in profile.occupation_labels]

    if occ_terms:
        pool = [
            listing for listing in listings
            if any(term in listing.title.lower() for term in occ_terms)
        ]
        print(f"  Occupation filter: {len(listings)} → {len(pool)} listings")
    else:
        # No formal occupation signal (expected for cv_b).
        # Score the entire listing pool — skills and project context carry the match.
        pool = listings
        print(f"  No occupation labels — scoring full pool ({len(pool)} listings)")

    # ── 3 & 4. Stage 2: score + seniority penalty ─────────
    penalty_terms = SENIORITY_PENALTY_TERMS.get(profile.inferred_seniority, [])
    scored: list[tuple[float, list[str], Listing]] = []

    for listing in pool:
        score, matched = _score_listing(listing, skill_labels, profile.fallback_skills)

        if score == 0.0:
            continue    # listing shares no skills with candidate — skip entirely

        if any(term in listing.title.lower() for term in penalty_terms):
            score = round(score * SENIORITY_PENALTY_FACTOR, 3)

        scored.append((score, matched, listing))

    # ── 5. Sort and return top 5 ──────────────────────────
    scored.sort(key=lambda item: item[0], reverse=True)

    return [
        MatchResult(
            rank=i + 1,
            listing=listing,
            score=score,
            matched_skills=matched,
        )
        for i, (score, matched, listing) in enumerate(scored[:5])
    ]