# getAJob — CV-to-Job Matching with a Self-Hosted LLM and Vector Search

[![Tests](https://github.com/JohnJaimeMadrid/getAJob/actions/workflows/tests.yml/badge.svg)](https://github.com/JohnJaimeMadrid/getAJob/actions/workflows/tests.yml)

getAJob reads a CV, turns it into a structured profile with a locally hosted LLM, normalizes the skills against the EU **ESCO** taxonomy and returns the five best-matching live job listings. Candidates and job postings are also embedded and stored in **PostgreSQL + pgvector**, so the service can match in both directions: CV → jobs and job posting → candidates.

The whole stack runs on a small VPS (3.8 GB RAM) with Docker Compose and is deployed with Dokploy.

## Architecture

```
 CV upload (PDF / DOCX / TXT)
        │
        ▼
 FastAPI  ──►  async job queue  (POST /match → job_id, GET /results/{job_id})
        │
        ▼
 Pipeline (matching/)
   1. ingest     – pdfplumber / python-docx → raw text
   2. extract    – Ollama (qwen2.5:3b), JSON mode → skills, titles, seniority, suggested roles
   3. normalize  – ESCO REST API → canonical skill & occupation URIs
   4. fetch      – RemoteOK + Adzuna APIs → live listings (deduplicated)
   5. match      – skill overlap + seniority penalty → top 5
        │
        └──► background: embed profile (nomic-embed-text, 768 dims) → pgvector

 Scheduled workers (APScheduler)
   • enrich_skills    every 5 min – resolves missing ESCO skill URIs in batches
   • ingest_listings  every 1 h   – fetches listings, maps them to ISCO groups, embeds them

 Semantic matching (pgvector)
   • HNSW indexes (cosine distance) on candidates and job_postings
   • Tiered search: same ISCO unit group → minor group → major group → unranked,
     filtered to ±1 seniority level
   • Re-ranking: similarity + 0.1 · skill overlap − 0.05 · seniority gap
```

## Tech stack

| Layer | Technology |
|---|---|
| API | Python 3.11, FastAPI, Uvicorn |
| LLM | Ollama with `qwen2.5:3b` (JSON mode, streaming) – earlier versions used Gemini 2.0 Flash |
| Embeddings | `nomic-embed-text` via Ollama |
| Database | PostgreSQL 16 + pgvector (HNSW), asyncpg, Alembic migrations |
| Background jobs | asyncio tasks, APScheduler |
| External data | ESCO API, RemoteOK API, Adzuna API |
| Infrastructure | Docker Compose (Ollama, Postgres, app), health checks, memory limits, Dokploy + Traefik |

## API

| Method | Route | Description |
|---|---|---|
| `GET` | `/health` | Health check |
| `GET` | `/` | Upload page |
| `POST` | `/match` | Upload a CV, returns a `job_id` |
| `GET` | `/results/{job_id}` | Poll status and results |
| `POST` | `/candidates` | Upload a CV and store the candidate |
| `POST` | `/job_postings` | Post a job and get matching candidates |

## Running locally

1. Create a `.env` file in the project root:

   ```env
   POSTGRES_PASSWORD=change-me
   ADZUNA_APP_ID=your-app-id        # free at developer.adzuna.com
   ADZUNA_APP_KEY=your-app-key
   ADZUNA_COUNTRY=de                # optional, default: gb
   ```

2. The compose file attaches the app to Dokploy's external network. Locally, create it once:

   ```bash
   docker network create dokploy-network
   ```

3. Start the stack (the first start pulls the Ollama models and can take a few minutes):

   ```bash
   docker compose up --build
   ```

4. Open <http://localhost:8080>.

Optional variables: `OLLAMA_MODEL`, `EMBED_MODEL`, `PIPELINE_TIMEOUT_SECONDS`, `ESCO_SKILL_SCORE_THRESHOLD`, `ESCO_REQUEST_DELAY`.

## Design decisions

- **Self-hosted LLM instead of a paid API.** Extraction moved from the Anthropic SDK to Gemini 2.0 Flash and then to Ollama, so the service runs without API costs or external data sharing.
- **Built for a 3.8 GB server.** A small model, one pipeline at a time (semaphore), streamed LLM responses so a cancelled job frees memory right away, and memory limits per container.
- **Fast response first, embeddings later.** The user gets results as soon as the classic matching finishes; embedding and storing the profile happen in the background.
- **ESCO as the shared vocabulary.** Skills from CVs and from job postings are mapped to the same taxonomy, so different wordings of the same skill can still be matched.

## Testing

### Unit tests

The `tests/` directory holds 19 pytest tests. They require no database, Ollama or network connection and run in under a second.

```bash
pip install -r requirements-dev.txt
python -m pytest -q
```

### Browser tests (BDD)

Three Gherkin scenarios in `e2e/features/upload_cv.feature` verify the upload flow with Playwright and a mocked backend:

```bash
python -m playwright install chromium
python -m behave e2e/features
```

**What is simulated:** the browser tests intercept `POST /match` and `GET /results/{job_id}` at the network level using `page.route`. No real backend, LLM, database or external API is involved. These tests verify that the interface behaves correctly given specific API responses — they are not full end-to-end tests of the matching pipeline.

Screenshots of failing scenarios are saved to `e2e/reports/`. Both test suites run automatically on every push and pull request via GitHub Actions. The workflow was developed with [Claude Code](https://claude.ai/code).

## Evaluation

`scripts/benchmark.py` compares keyword matching and vector search on 16 short fictional CVs and a fixed set of 159 stored listings. It measures extraction quality, precision@5 and latency.

On this corpus, vector search achieved **Precision@5 = 0.71** versus **0.14** for keyword matching (difference +0.57, 95 % bootstrap CI +0.42 to +0.72). Keyword search returned no results at all for 9 of 16 CVs. A second run with the seniority and ISCO fixes applied produced identical scores, because the ESCO API returned no usable ISCO groups for these listings, so the ISCO filter never activated. Recall is unknown: only the returned listings were judged, by one person, blind to which method produced each result.

## Project structure

```
matching/   pipeline: ingest, extract, normalize, fetch, match, embed
backend/    FastAPI app, job queue, scheduler, database pool
workers/    scheduled ESCO enrichment and listing ingestion
alembic/    schema migrations (tables, pgvector, HNSW indexes)
frontend/   upload page and result cards
scripts/    benchmark for the two matching methods
eval/       test CVs, expected values, hand-made labels and reports
tests/      fast tests without database, Ollama or network
```

## Status

Course project (Universidad de Manizales, 2026), developed individually assisted by Claude Code.

## License

MIT
