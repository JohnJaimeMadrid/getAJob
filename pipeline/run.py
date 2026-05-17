from dotenv import load_dotenv

from pipeline.ingest    import ingest
from pipeline.extract   import extract
from pipeline.normalize import normalize
from pipeline.match     import match
from pipeline.fetch     import fetch_all
from pipeline.models    import CVResult

load_dotenv()


def run_pipeline(cv_id: str, path: str) -> CVResult:
    print(f"\n{'='*50}\nProcessing: {cv_id}\n{'='*50}")

    raw = ingest(path)
    print(f"  [1/5] Ingested — {len(raw.raw_text)} chars")

    profile = extract(raw)
    print(f"  [2/5] Extracted — {len(profile.skills_mentioned)} skills, "
          f"seniority={profile.inferred_seniority}, "
          f"suggested_roles={profile.suggested_job_roles}")

    norm = normalize(profile)
    print(f"  [3/5] Normalized — {len(norm.esco_skill_uris)} ESCO matches, "
          f"{len(norm.fallback_skills)} fallback")

    search_terms = norm.occupation_labels or profile.suggested_job_roles
    print(f"  [4/5] Fetching listings for: {search_terms}")
    listings = fetch_all(search_terms)
    print(f"        Fetched {len(listings)} listings")

    results = match(norm, listings)
    print(f"  [5/5] Matched — {len(results)} results")

    return CVResult(
        cv_id=cv_id,
        profile=norm,
        top_skills=profile.skills_mentioned[:5],
        matches=results,
    )
