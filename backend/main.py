import logging
import os
import tempfile
from dataclasses import asdict

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.templating import Jinja2Templates

from matching.run import run_pipeline

logging.basicConfig(level=logging.INFO)

app = FastAPI(title="getAJob")

# frontend/ lives at the project root, one level above this file
_FRONTEND_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "frontend")
templates = Jinja2Templates(directory=_FRONTEND_DIR)


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    return templates.TemplateResponse(request, "index.html")


@app.post("/match")
async def match_cv(file: UploadFile = File(...)):
    original_name = file.filename or "upload.txt"
    suffix = os.path.splitext(original_name)[-1] or ".txt"

    tmp_path = None
    try:
        # delete=False required on Windows: OS holds a lock while the with-block
        # is open, which would prevent ingest() from reopening the same path.
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
            tmp_path = tmp.name
            tmp.write(await file.read())

        result = run_pipeline(cv_id=original_name, path=tmp_path)
        return JSONResponse(content=asdict(result))

    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    except Exception as e:
        logging.exception("Pipeline error for %s", original_name)
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        if tmp_path and os.path.exists(tmp_path):
            os.unlink(tmp_path)
