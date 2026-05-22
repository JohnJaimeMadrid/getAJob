import asyncio
import collections
import logging
import os
import tempfile
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from dataclasses import asdict
from datetime import datetime, timedelta, timezone

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

from backend import db
from matching.embed     import build_prose_summary, build_prose_summary_job, embed
from matching.match     import match_candidates, match_job_postings
from matching.models    import Listing, NormalizedProfile
from matching.run       import run_pipeline
from workers.enrich_skills   import enrich_batch
from workers.ingest_listings import ingest_listings

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# --- Phase 9: in-memory metrics counters ---
_metrics: dict[str, collections.Counter | int | list[float]] = {
    "isco_fallback": collections.Counter(),
    "top1_distances": [],
    "enrichment_lag": 0,
    "esco_errors": collections.Counter(),
}

_scheduler = AsyncIOScheduler()


@asynccontextmanager
async def lifespan(app: FastAPI):
    await db.connect()

    now = datetime.now(timezone.utc)
    # Phase 5: enrich candidate skills every 5 minutes.
    # Delay first run by 10 min so the server is fully up before ESCO calls begin.
    _scheduler.add_job(
        enrich_batch, "interval", minutes=5,
        args=[db.get_pool()], id="enrich_skills",
        next_run_time=now + timedelta(minutes=10),
    )
    # Phase 7: ingest job listings hourly.
    # APScheduler interval jobs fire IMMEDIATELY without next_run_time — on a
    # constrained VPS that causes hundreds of Ollama embedding calls at boot.
    # Delay first run by 1 hour so startup completes cleanly.
    _scheduler.add_job(
        ingest_listings, "interval", hours=1,
        args=[db.get_pool()], id="ingest_listings",
        next_run_time=now + timedelta(hours=1),
    )
    _scheduler.start()
    logger.info("Scheduler started — enrich_skills(10min delay), ingest_listings(1h delay)")

    yield

    _scheduler.shutdown(wait=False)
    await db.disconnect()


app = FastAPI(title="getAJob", lifespan=lifespan)

_FRONTEND_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "frontend")
_templates    = Jinja2Templates(directory=_FRONTEND_DIR)

# max_workers=1: serialise pipeline work — Ollama runs one request at a time
# anyway, and concurrent threads compete for the same constrained memory.
_executor = ThreadPoolExecutor(max_workers=1)
_PIPELINE_TIMEOUT = int(os.getenv("PIPELINE_TIMEOUT_SECONDS", "600"))


# --- Background embed + DB insert (runs after user receives results) ---

async def _embed_and_insert_background(
    job_id: str,
    cv_id: str,
    norm: NormalizedProfile,
) -> None:
    try:
        prose = build_prose_summary(norm)
        loop = asyncio.get_running_loop()
        embedding = await loop.run_in_executor(_executor, embed, prose)
        candidate_id = await db.insert_candidate(db.get_pool(), cv_id, norm, embedding)
        if job_id in _jobs:
            _jobs[job_id]["candidate_id"] = candidate_id
        logger.info("Background embed+insert done: candidate_id=%s", candidate_id)
    except Exception as e:
        logger.error("Background embed+insert failed for cv_id=%s: %s", cv_id, e)


# --- Hot-path pipeline helper ---

async def _run_pipeline_and_store(
    job_id: str,
    original_name: str,
    suffix: str,
    content: bytes,
) -> None:
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
            tmp_path = tmp.name
            tmp.write(content)

        loop = asyncio.get_running_loop()
        try:
            result = await asyncio.wait_for(
                loop.run_in_executor(_executor, run_pipeline, original_name, tmp_path),
                timeout=_PIPELINE_TIMEOUT,
            )
        except asyncio.TimeoutError:
            logger.error("Pipeline timeout after %ds for %s", _PIPELINE_TIMEOUT, original_name)
            _jobs[job_id] = {"status": "error", "detail": f"Pipeline timed out after {_PIPELINE_TIMEOUT}s"}
            return

        # Surface results to the user immediately — no waiting for embed.
        _jobs[job_id] = {"status": "done", "result": asdict(result), "candidate_id": None}

        # Embed + DB insert runs in the background; updates candidate_id when done.
        asyncio.create_task(
            _embed_and_insert_background(job_id, original_name, result.profile)
        )

    except ValueError as e:
        _jobs[job_id] = {"status": "error", "detail": str(e)}
    except Exception as e:
        logger.exception("Pipeline error for %s", original_name)
        _jobs[job_id] = {"status": "error", "detail": str(e)}
    finally:
        if tmp_path and os.path.exists(tmp_path):
            os.unlink(tmp_path)


# In-memory job store (both legacy /match and new /candidates share it)
_jobs: dict[str, dict] = {}


# --- Pydantic model for job posting ---

class JobPostingRequest(BaseModel):
    title: str
    company: str = ""
    description: str = ""
    tags: list[str] = []
    url: str = ""
    source: str = "manual"


# --- Routes ---

@app.get("/health")
async def health():
    return {"status": "ok"}


@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    return _templates.TemplateResponse(request, "index.html")


# Legacy endpoint — kept for existing frontend compatibility
@app.post("/match")
async def match_cv(file: UploadFile = File(...)):
    job_id       = str(uuid.uuid4())
    original_name = file.filename or "upload.txt"
    suffix       = os.path.splitext(original_name)[-1] or ".txt"
    content      = await file.read()

    _jobs[job_id] = {"status": "processing"}
    asyncio.create_task(_run_pipeline_and_store(job_id, original_name, suffix, content))

    return JSONResponse(content={"job_id": job_id, "status": "processing"})


@app.get("/results/{job_id}")
async def get_results(job_id: str):
    job = _jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return job


# Phase 6: candidate upload (new canonical route)
@app.post("/candidates", status_code=202)
async def upload_candidate(file: UploadFile = File(...)):
    job_id        = str(uuid.uuid4())
    original_name = file.filename or "upload.txt"
    suffix        = os.path.splitext(original_name)[-1] or ".txt"
    content       = await file.read()

    _jobs[job_id] = {"status": "processing"}
    asyncio.create_task(_run_pipeline_and_store(job_id, original_name, suffix, content))

    return {"job_id": job_id, "status": "processing"}


# Phase 6: employer posts a job → returns matched candidates
@app.post("/job_postings")
async def post_job(payload: JobPostingRequest):
    listing = Listing(
        title=payload.title,
        company=payload.company,
        description=payload.description,
        tags=payload.tags,
        source=payload.source,
        url=payload.url,
    )

    loop = asyncio.get_running_loop()

    # Blocking: embed + ISCO lookup
    embedding, isco_unit, isco_minor, isco_major, seniority = await loop.run_in_executor(
        _executor, _prepare_job_posting, listing
    )

    job_id = await db.insert_job_posting(
        db.get_pool(), listing, isco_unit, isco_minor, isco_major, seniority, embedding
    )

    report = await match_candidates(
        db.get_pool(), embedding, isco_unit, isco_minor, isco_major, seniority,
        job_skills=payload.tags,
    )

    _metrics["isco_fallback"][report.fallback_label] += 1
    if report.results:
        _metrics["top1_distances"].append(report.results[0].distance)

    return {
        "job_posting_id": job_id,
        "fallback_tier": report.fallback_tier,
        "fallback_label": report.fallback_label,
        "matches": [asdict(r) for r in report.results],
    }


# Phase 6: candidate-side — given a candidate, find matching jobs
@app.get("/candidates/{candidate_id}/matches")
async def candidate_matches(candidate_id: str):
    candidate = await db.get_candidate(db.get_pool(), candidate_id)
    if candidate is None:
        raise HTTPException(status_code=404, detail="Candidate not found")

    report = await match_job_postings(
        db.get_pool(),
        candidate["embedding"],
        candidate["isco_unit_group"],
        candidate["isco_minor_group"],
        candidate["isco_major_group"],
        candidate["seniority_level"],
    )

    _metrics["isco_fallback"][report.fallback_label] += 1
    if report.results:
        _metrics["top1_distances"].append(report.results[0].distance)

    return {
        "candidate_id": candidate_id,
        "fallback_tier": report.fallback_tier,
        "fallback_label": report.fallback_label,
        "matches": [asdict(r) for r in report.results],
    }


# Phase 9: metrics endpoint
@app.get("/metrics")
async def get_metrics():
    distances = _metrics["top1_distances"]
    avg_distance = round(sum(distances) / len(distances), 4) if distances else None

    async with db.get_pool().acquire() as conn:
        lag = await conn.fetchval(
            "SELECT COUNT(*) FROM candidates WHERE esco_skill_uris = '{}' OR esco_skill_uris IS NULL"
        )

    return {
        "isco_fallback_distribution": dict(_metrics["isco_fallback"]),
        "avg_top1_vector_distance": avg_distance,
        "enrichment_lag_rows": lag,
        "top1_distance_samples": len(distances),
    }


# --- Sync helper for blocking job-posting pre-processing ---

def _prepare_job_posting(listing: Listing):
    from workers.ingest_listings import _lookup_isco, _infer_seniority
    isco_unit, isco_minor, isco_major = _lookup_isco(listing.title)
    seniority = _infer_seniority(listing.title)
    embedding = embed(build_prose_summary_job(listing))
    return embedding, isco_unit, isco_minor, isco_major, seniority
