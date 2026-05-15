import json
from dataclasses import asdict
from pipeline.ingest import ingest
from pipeline.extract import extract
from pipeline.normalize import normalize
from pipeline.match import match, load_listings
from pipeline.models import CVResult

CV_PATHS = {
    "cv_a": "cvs/cv_a.txt",
    "cv_b": "cvs/cv_b.txt",
    "cv_c": "cvs/cv_c.txt"
}

def run_pipeline(cv_id: str, path: str, listings) -> CVResult:
    print(f"\n{'='*50}\nProcessing: {cv_id}\n{'='*50}")

    raw = ingest(path)
    print(f"  [1/4] Ingested — {len(raw.raw_text)} chars")

    profile = extract(raw)
    print(f"  [2/4] Extracted — {len(profile.skills_mentioned)} skills, "
          f"seniority={profile.inferred_seniority}")

    norm = normalize(profile)
    print(f"  [3/4] Normalized — {len(norm.esco_skill_uris)} ESCO matches, "
          f"{len(norm.fallback_skills)} fallback")

    results = match(norm, listings)
    print(f"  [4/4] Matched — {len(results)} results")

    return CVResult(
        cv_id=cv_id,
        profile=norm,
        top_skills=profile.skills_mentioned[:5],
        matches=results
    )

def print_summary(result: CVResult):
    occ = ", ".join(result.profile.occupation_labels) or "No occupation label (skills-only)"
    seniority = result.profile.inferred_seniority.upper()
    print(f"\n{result.cv_id.upper()} — {occ} | {seniority}")
    print("─" * 60)
    if not result.matches:
        print("  !! NO MATCHES — log in gap_log")
        return
    for m in result.matches:
        bar = "█" * int(m.score * 20)
        print(f"  {m.rank}. {m.listing.title:<35} {m.score:.2f}  [{m.listing.source}]")
        print(f"     {bar}")
        print(f"     Matched: {', '.join(m.matched_skills[:4])}")
    if result.profile.fallback_skills:
        print(f"\n  Fallback (no ESCO match): {', '.join(result.profile.fallback_skills)}")

def save_result(result: CVResult):
    path = f"output/results_{result.cv_id}.json"
    with open(path, "w") as f:
        json.dump(asdict(result), f, indent=2)
    print(f"  Saved → {path}")

if __name__ == "__main__":
    listings = load_listings("data")
    print(f"Loaded {len(listings)} listings")

    for cv_id, path in CV_PATHS.items():
        result = run_pipeline(cv_id, path, listings)
        print_summary(result)
        save_result(result)