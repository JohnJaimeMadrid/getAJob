# Benchmark: keyword matching vs. vector search

Which method finds better jobs for the same person? Both get the same extracted profile and the same stored listings from `data/`, so only the ranking differs.

- `cvs/`: 16 fictional CVs, short on purpose so that a 3B model can process them on a small server
- `expected.json`: skills and seniority that the model should extract
- `labels.csv`: hand-made judgements, created by `label`
- `reports/`: results, created by `score`

## Run it

Stop the app first, so that its background jobs do not compete for memory:

```bash
docker compose stop app
docker compose run --rm -v "${PWD}:/app" app python scripts/benchmark.py run
```

This needs the `.env` file and the network from the main README. A stopped run continues where it left off. It uses a separate database, `getajob_eval`.

Judge the results, then calculate the scores. These two commands only need Python 3.11 or newer:

```bash
python3 scripts/benchmark.py label
python3 scripts/benchmark.py score
```

To compare another model, give the run a name:

```bash
docker compose run --rm -e OLLAMA_MODEL=llama3.2:3b -v "${PWD}:/app" app python scripts/benchmark.py run --name llama3.2-3b
```

Download that model first with `docker compose exec ollama ollama pull llama3.2:3b`.

## How to judge

Answer one question: would you recommend this job to this person? Say yes when the field and the level both fit. A missing secondary skill is fine. The method that found a listing is hidden, so that it cannot influence the answer.

## Limits

- 16 CVs are few, so the report gives an interval and not only an average.
- One person judges, and only listings that a method returned. Recall is therefore unknown.
- The model's answers vary between runs. Repeat with another `--name` before trusting a small difference.

## Tests

```bash
pip install -r requirements-dev.txt
pytest
```
