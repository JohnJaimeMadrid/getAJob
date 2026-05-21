from dataclasses import dataclass, field
from typing import Optional

@dataclass
class RawCV:
    source_path: str
    raw_text: str                    # full extracted text, whitespace-normalized

@dataclass
class ExtractedProfile:
    candidate_name: Optional[str]
    raw_titles: list[str]
    years_of_experience: Optional[float]
    skills_mentioned: list[str]      # Claude-normalized, one term per entry
    project_descriptions: list[str]  # verbatim or near-verbatim, preserved fully
    education: list[str]
    inferred_seniority: str          # "junior" | "mid" | "senior" | "unclear"
    suggested_job_roles: list[str] = field(default_factory=list)

@dataclass
class NormalizedProfile:
    esco_skill_uris: list[str]
    esco_occupation_uris: list[str]
    isco_codes: list[str]
    occupation_labels: list[str]     # human-readable, used for listing search
    fallback_skills: list[str]       # skills with no confident ESCO match
    inferred_seniority: str          # passed through from ExtractedProfile

@dataclass
class Listing:
    title: str
    company: str
    description: str                 # truncated to 500 chars at fetch time
    tags: list[str]
    source: str                      # "remoteok" | "adzuna"
    url: str

@dataclass
class MatchResult:
    rank: int
    listing: Listing
    score: float                     # normalized 0.0–1.0
    matched_skills: list[str]        # which skills triggered the score

@dataclass
class CVResult:
    cv_id: str
    profile: NormalizedProfile
    top_skills: list[str]            # top 5 from skills_mentioned
    matches: list[MatchResult]       # top 5, sorted descending by score
