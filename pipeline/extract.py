import json
import os
import google.generativeai as genai
from pipeline.models import RawCV, ExtractedProfile
from dotenv import load_dotenv

load_dotenv()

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
  "inferred_seniority": "junior" | "mid" | "senior" | "unclear"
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

No preamble. No explanation. No markdown. Return only the JSON object.
""".strip()

model = genai.GenerativeModel("gemini-3-flash-preview")

genai.configure(api_key=os.environ["GEMINI_API_KEY"])

def extract(cv: RawCV) -> ExtractedProfile:
    response = model.generate_content(SYSTEM_PROMPT + "\n\n" + cv.raw_text)
    
    try:
        data = json.loads(response.text.strip())
    except json.JSONDecodeError as e:
        raise ValueError(
            f"Gemini returned invalid JSON for {cv.source_path}: {e}\n{response.text.strip()}"
        )

    return ExtractedProfile(
        candidate_name=data.get("candidate_name"),
        raw_titles=data.get("raw_titles", []),
        years_of_experience=data.get("years_of_experience"),
        skills_mentioned=data.get("skills_mentioned", []),
        project_descriptions=data.get("project_descriptions", []),
        education=data.get("education", []),
        inferred_seniority=data.get("inferred_seniority", "unclear")
    )