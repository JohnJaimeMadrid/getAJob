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
    skills_mentioned: list[str]      # one canonical term per entry
    project_descriptions: list[str]  # verbatim or near-verbatim, preserved fully
    education: list[str]
    inferred_seniority: str          # "junior" | "mid" | "senior" | "unclear"
    suggested_job_roles: list[str] = field(default_factory=list)

@dataclass
class NormalizedProfile:
    esco_skill_uris: list[str]
    esco_occupation_uris: list[str]
    isco_unit_group: Optional[int]       # 4-digit ISCO-08, e.g. 2512; None when no match
    isco_minor_group: Optional[int]      # 3-digit, e.g. 251
    isco_major_group: Optional[int]      # 1-digit, e.g. 2
    occupation_labels: list[str]         # human-readable, used for listing search
    alternative_labels: list[str]        # synonyms from ESCO /resource/occupation
    essential_skill_uris: list[str]      # from ESCO /resource/occupation hasEssentialSkill
    fallback_skills: list[str]           # skills with no confident ESCO match
    inferred_seniority: str              # passed through from ExtractedProfile
    seniority_level: int                 # 0=unclear 1=junior 2=mid 3=senior
    # Pass-throughs from ExtractedProfile — needed for prose embedding and DB storage
    skills_mentioned: list[str] = field(default_factory=list)
    suggested_job_roles: list[str] = field(default_factory=list)
    raw_titles: list[str] = field(default_factory=list)
    project_descriptions: list[str] = field(default_factory=list)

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
    matches: list[MatchResult]       # top 5, sorted descending by score (legacy)

@dataclass
class CandidateMatch:
    candidate_id: str
    cv_id: str
    distance: float                  # cosine distance (lower = more similar)
    similarity: float                # 1 - distance
    skills_mentioned: list[str]
    seniority_level: int
    isco_unit_group: Optional[int]
    final_score: float               # re-ranked composite score

@dataclass
class JobPostingMatch:
    job_posting_id: str
    title: str
    company: str
    url: str
    distance: float
    similarity: float
    seniority_level: int
    isco_unit_group: Optional[int]
    final_score: float

@dataclass
class MatchReport:
    results: list                    # list[CandidateMatch] or list[JobPostingMatch]
    fallback_tier: int               # 0=exact unit, 1=minor, 2=major, 3=unranked
    fallback_label: str              # human-readable tier name
