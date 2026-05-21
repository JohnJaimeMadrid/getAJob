import asyncio
import logging
import os
import tempfile
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from dataclasses import asdict

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.templating import Jinja2Templates

from backend import db
from matching.run import run_pipeline

logging.basicConfig(level=logging.INFO)


@asynccontextmanager
async def lifespan(app: FastAPI):
    await db.connect()
    yield
    await db.disconnect()


app = FastAPI(title="getAJob", lifespan=lifespan)

_FRONTEND_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "frontend")
templates = Jinja2Templates(directory=_FRONTEND_DIR)

# In-memory job store and thread pool for blocking pipeline work.
# max_workers=2: allows a second request to begin non-LLM stages (ingest,
# ESCO, fetch) while the first is in Ollama. Ollama serialises internally.
_jobs: dict[str, dict] = {}
_executor = ThreadPoolExecutor(max_workers=2)


def _run_and_store(job_id: str, original_name: str, suffix: str, content: bytes) -> None:
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
            tmp_path = tmp.name
            tmp.write(content)
        result = run_pipeline(cv_id=original_name, path=tmp_path)
        _jobs[job_id] = {"status": "done", "result": asdict(result)}
    except ValueError as e:
        _jobs[job_id] = {"status": "error", "detail": str(e)}
    except Exception as e:
        logging.exception("Pipeline error for %s", original_name)
        _jobs[job_id] = {"status": "error", "detail": str(e)}
    finally:
        if tmp_path and os.path.exists(tmp_path):
            os.unlink(tmp_path)


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    return templates.TemplateResponse(request, "index.html")


@app.post("/match")
async def match_cv(file: UploadFile = File(...)):
    job_id = str(uuid.uuid4())
    original_name = file.filename or "upload.txt"
    suffix = os.path.splitext(original_name)[-1] or ".txt"
    content = await file.read()

    _jobs[job_id] = {"status": "processing"}
    loop = asyncio.get_event_loop()
    loop.run_in_executor(_executor, _run_and_store, job_id, original_name, suffix, content)

    return JSONResponse(content={"job_id": job_id, "status": "processing"})


@app.get("/results/{job_id}")
async def get_results(job_id: str):
    job = _jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return job
