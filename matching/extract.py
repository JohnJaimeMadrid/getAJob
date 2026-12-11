import json
import os

import httpx

from matching.models import RawCV, ExtractedProfile

OLLAMA_HOST  = os.getenv("OLLAMA_HOST",  "http://ollama:11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5:3b")

# Leave 120s of headroom for normalize/fetch/match after extraction completes.
# Minimum 300s to avoid cutting off slow hardware on short CVs.
_PIPELINE_TIMEOUT = int(os.getenv("PIPELINE_TIMEOUT_SECONDS", "900"))
_EXTRACT_TIMEOUT  = max(_PIPELINE_TIMEOUT - 120, 300)

SYSTEM_PROMPT = """
You are a CV parser. Extract structured data from the raw CV text provided.
The CV may use informal language, non-standard sections, or unconventional titles.

Return ONLY a valid JSON object with exactly these fields:

{
  "candidate_name": string | null,
  "raw_titles": [string],
  "years_of_experience": number | null,
  "skills_mentioned": [string],
  "project_descriptions": [string],
  "education": [string],
  "inferred_seniority": "junior" | "mid" | "senior" | "unclear",
  "suggested_job_roles": [string]
}

Field rules:
- skills_mentioned: extract every technical skill, tool, methodology, or domain, even
  if stated informally. Normalize to canonical form: "used React a lot" → "React".
  Do not include soft skills.
- project_descriptions: include any described project, freelance engagement, side project,
  or portfolio item. Preserve meaning verbatim. Do not summarize.
- inferred_seniority: infer from years of experience, title language, and complexity of
  described work. Return "unclear" only if genuinely ambiguous.
- raw_titles: include all job titles exactly as written. Do not normalize.
- suggested_job_roles: return 2–3 short job-board search strings that would find roles
  matching this candidate's skills and experience level. Use plain English that a
  recruiter would type: e.g. "Python backend developer", "data analyst", "junior React
  engineer". Do not use ESCO taxonomy language.

No preamble. No explanation. No markdown. Return only the JSON object.
""".strip()


def extract(cv: RawCV) -> ExtractedProfile:
    # Use streaming so Ollama detects client disconnect (subprocess kill) after each
    # token and stops inference immediately, freeing memory on the VPS. With
    # stream=False Ollama generates the entire response before writing to the socket,
    # so killing the subprocess leaves Ollama running at full load until it finishes.
    #
    # Timeout breakdown: connect/write are short ops; read is per-chunk (each token
    # must arrive within 60s — generous for even very slow CPU inference). The
    # subprocess-level kill enforces the overall wall-clock limit.
    parts: list[str] = []
    with httpx.stream(
        "POST",
        f"{OLLAMA_HOST}/api/chat",
        json={
            "model":   OLLAMA_MODEL,
            "format":  "json",
            "stream":  True,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user",   "content": cv.raw_text},
            ],
        },
<<<<<<< HEAD
        timeout=400,
    )
    response.raise_for_status()
    text = response.json()["message"]["content"].strip()
=======
        timeout=httpx.Timeout(connect=30.0, read=60.0, write=30.0, pool=30.0),
    ) as response:
        response.raise_for_status()
        for line in response.iter_lines():
            if not line:
                continue
            chunk = json.loads(line)
            parts.append(chunk.get("message", {}).get("content", ""))
            if chunk.get("done"):
                break

    text = "".join(parts).strip()
>>>>>>> 89f18816b5f0dbebc17e5a8745b262f5ce47cfaf

    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise ValueError(
            f"Ollama returned invalid JSON for {cv.source_path}: {e}\n{text}"
        )

    return ExtractedProfile(
        candidate_name=data.get("candidate_name"),
        raw_titles=data.get("raw_titles", []),
        years_of_experience=data.get("years_of_experience"),
        skills_mentioned=data.get("skills_mentioned", []),
        project_descriptions=data.get("project_descriptions", []),
        education=data.get("education", []),
        inferred_seniority=data.get("inferred_seniority", "unclear"),
        suggested_job_roles=data.get("suggested_job_roles", [])
    )
