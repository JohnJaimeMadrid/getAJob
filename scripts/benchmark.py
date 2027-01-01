"""Compare keyword matching and vector search on the same CVs and listings.

    run    extract every CV once, then rank the fixed listings with both methods
    label  judge the pooled results by hand, without seeing which method found them
    score  extraction quality, precision@5 and latency

Both methods get the same extracted profile and the same listings, so the only
difference left is the ranking. See eval/README.md for the commands.
"""
import argparse
import asyncio
import csv
import json
import os
import random
import re
import subprocess
import sys
import time
from dataclasses import asdict
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

CVS = ROOT / "eval" / "cvs"
EXPECTED = ROOT / "eval" / "expected.json"
RUNS = ROOT / "eval" / "runs"
REPORTS = ROOT / "eval" / "reports"
LABELS = ROOT / "eval" / "labels.csv"
METHODS = ("keyword", "vector")
K = 5


# --- Files ---

def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_json(path, data, indent=2):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=indent, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def load_listings() -> list[dict]:
    """The stored listing snapshots in data/, deduplicated by URL."""
    by_url = {}
    for path in sorted((ROOT / "data").glob("listings_*.json")):
        for item in read_json(path):
            if item.get("url"):
                by_url.setdefault(item["url"], item)
    return list(by_url.values())


def load_labels() -> dict[tuple[str, str], int]:
    if not LABELS.exists():
        return {}
    with LABELS.open(newline="", encoding="utf-8") as f:
        return {(r["cv_id"], r["url"]): int(r["label"]) for r in csv.DictReader(f)}


def save_labels(labels) -> None:
    with LABELS.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["cv_id", "url", "label"])
        for (cv_id, url), label in sorted(labels.items()):
            writer.writerow([cv_id, url, label])


# --- Metrics ---

def precision_at_k(urls, relevant, k=K) -> float:
    """Empty slots count as misses: returning two listings is not a perfect top 5."""
    return sum(url in relevant for url in urls[:k]) / k


def _key(skill: str) -> str:
    return re.sub(r"[^a-z0-9+#]", "", skill.lower())


def skill_scores(found, expected) -> tuple[float, float]:
    """(precision, recall) of extracted skills, ignoring case and punctuation."""
    f, e = {_key(s) for s in found}, {_key(s) for s in expected}
    hits = len(f & e)
    return (hits / len(f) if f else 0.0), (hits / len(e) if e else 0.0)


def bootstrap_ci(diffs, rounds=10_000, seed=0) -> tuple[float, float]:
    """95% interval of the mean paired difference, resampling CVs."""
    rng = random.Random(seed)
    means = sorted(sum(rng.choices(diffs, k=len(diffs))) / len(diffs) for _ in range(rounds))
    return means[int(0.025 * rounds)], means[int(0.975 * rounds) - 1]


def mean(values):
    values = list(values)
    return sum(values) / len(values) if values else 0.0


# --- run ---

def eval_database_url(url: str) -> str:
    """Same server, separate database, so production data is never touched."""
    parts = urlsplit(url.replace("postgresql+asyncpg://", "postgresql://"))
    name = parts.path.lstrip("/")
    return urlunsplit(parts._replace(path=f"/{name.removesuffix('_eval')}_eval"))


async def prepare_database() -> None:
    import asyncpg

    source = os.environ["DATABASE_URL"].replace("postgresql+asyncpg://", "postgresql://")
    target = eval_database_url(source)
    name = urlsplit(target).path.lstrip("/")
    conn = await asyncpg.connect(source)
    try:
        if not await conn.fetchval("SELECT 1 FROM pg_database WHERE datname = $1", name):
            await conn.execute(f'CREATE DATABASE "{name}"')
    finally:
        await conn.close()
    os.environ["DATABASE_URL"] = target.replace("postgresql://", "postgresql+asyncpg://")
    # The command, not "python -m alembic": our alembic/ folder would hide the library.
    subprocess.run(["alembic", "upgrade", "head"], cwd=ROOT, check=True)


def check_esco() -> None:
    """normalize() treats a failed lookup as 'no match', which would hide an outage."""
    from matching.normalize import _esco_search

    if not _esco_search("Python", "skill"):
        sys.exit("ESCO returned nothing for 'Python'. Try again later.")


def extract_profiles(cv_ids, run_dir) -> None:
    from matching.extract import extract
    from matching.ingest import ingest

    for cv_id in cv_ids:
        path = run_dir / "extracted" / f"{cv_id}.json"
        if path.exists():
            continue
        print(f"extract   {cv_id}", flush=True)
        start = time.perf_counter()
        try:
            profile, error = asdict(extract(ingest(str(CVS / f"{cv_id}.txt")))), None
        except ValueError as exc:  # invalid JSON from the model is a result, not a crash
            profile, error = None, str(exc)[:300]
        write_json(path, {"profile": profile, "error": error,
                          "seconds": round(time.perf_counter() - start, 2)})


def normalize_profiles(cv_ids, run_dir) -> None:
    from matching.models import ExtractedProfile
    from matching.normalize import normalize

    for cv_id in cv_ids:
        path = run_dir / "normalized" / f"{cv_id}.json"
        extracted = read_json(run_dir / "extracted" / f"{cv_id}.json")
        if path.exists() or extracted["profile"] is None:
            continue
        print(f"normalize {cv_id}", flush=True)
        write_json(path, asdict(normalize(ExtractedProfile(**extracted["profile"]))))


def index_listings(listings) -> list[dict]:
    """ISCO group, seniority and embedding per listing, as the ingest worker does it."""
    from matching.embed import EMBED_MODEL
    from matching.models import Listing
    from workers.ingest_listings import _embed_listing, _infer_seniority, _lookup_isco

    path = RUNS / f"listings_{re.sub(r'[^a-zA-Z0-9.-]', '_', EMBED_MODEL)}.json"
    index = read_json(path) if path.exists() else {}
    for n, item in enumerate(listings, 1):
        if item["url"] in index:
            continue
        print(f"index     {n}/{len(listings)}", flush=True)
        index[item["url"]] = {
            "isco": _lookup_isco(item["title"]),
            "seniority": _infer_seniority(item["title"]),
            "embedding": _embed_listing(Listing(**item)),
        }
        write_json(path, index, indent=None)
    return [index[item["url"]] for item in listings]


async def rank(cv_ids, listings, index, run_dir) -> dict:
    from backend import db
    from matching.embed import build_prose_summary, embed
    from matching.match import match_job_postings, match_legacy
    from matching.models import Listing, NormalizedProfile

    await db.connect()
    pool = db.get_pool()
    results = {}
    try:
        await pool.execute("TRUNCATE job_postings")
        for item, features in zip(listings, index):
            await db.insert_job_posting(pool, Listing(**item), *features["isco"],
                                        features["seniority"], features["embedding"])
        for cv_id in cv_ids:
            path = run_dir / "normalized" / f"{cv_id}.json"
            if not path.exists():
                results[cv_id] = {m: {"urls": [], "seconds": None} for m in METHODS}
                continue
            print(f"rank      {cv_id}", flush=True)
            norm = NormalizedProfile(**read_json(path))

            start = time.perf_counter()
            keyword = match_legacy(norm, [Listing(**item) for item in listings])
            keyword_s = time.perf_counter() - start

            start = time.perf_counter()
            report = await match_job_postings(
                pool, embed(build_prose_summary(norm)), norm.isco_unit_group,
                norm.isco_minor_group, norm.isco_major_group, norm.seniority_level)
            vector_s = time.perf_counter() - start

            results[cv_id] = {
                "keyword": {"urls": [m.listing.url for m in keyword[:K]],
                            "seconds": round(keyword_s, 2)},
                "vector": {"urls": [m.url for m in report.results[:K]],
                           "seconds": round(vector_s, 2), "tier": report.fallback_label},
            }
    finally:
        await db.disconnect()
    return results


async def run(name: str) -> None:
    from matching.embed import EMBED_MODEL
    from matching.extract import OLLAMA_MODEL

    run_dir = RUNS / name
    meta_path = run_dir / "meta.json"
    if meta_path.exists() and read_json(meta_path)["llm"] != OLLAMA_MODEL:
        sys.exit(f"Run '{name}' used another model. Choose a new --name.")
    cv_ids = sorted(p.stem for p in CVS.glob("*.txt"))
    listings = load_listings()

    check_esco()
    await prepare_database()
    write_json(meta_path, {"llm": OLLAMA_MODEL, "embeddings": EMBED_MODEL,
                           "cvs": len(cv_ids), "listings": len(listings)})
    # One stage at a time: a small server holds only one model in memory.
    extract_profiles(cv_ids, run_dir)
    normalize_profiles(cv_ids, run_dir)
    index = index_listings(listings)
    write_json(run_dir / "results.json", await rank(cv_ids, listings, index, run_dir))
    with_isco = sum(f["isco"][0] is not None for f in index)
    write_json(meta_path, {**read_json(meta_path), "listings_with_isco": with_isco})
    print(f"\nDone. {with_isco}/{len(index)} listings have an ISCO group.")
    print("Next: python3 scripts/benchmark.py label")


# --- label ---

def pooled_pairs() -> list[tuple[str, str]]:
    """Every (CV, listing) pair that any run returned, in a fixed shuffled order."""
    pairs = set()
    for path in RUNS.glob("*/results.json"):
        for cv_id, methods in read_json(path).items():
            for method in METHODS:
                pairs.update((cv_id, url) for url in methods[method]["urls"])
    by_cv = {}
    for cv_id, url in sorted(pairs):
        by_cv.setdefault(cv_id, []).append(url)
    rng = random.Random(0)
    ordered = []
    for cv_id in sorted(by_cv):
        rng.shuffle(by_cv[cv_id])
        ordered += [(cv_id, url) for url in by_cv[cv_id]]
    return ordered


def label() -> None:
    pairs, labels = pooled_pairs(), load_labels()
    if not pairs:
        sys.exit("No results yet. Use 'run' first.")
    listings = {item["url"]: item for item in load_listings()}
    todo = [p for p in pairs if p not in labels]
    print(f"{len(todo)} pairs to judge. Would you recommend this job to this person?\n"
          "1 = yes, 0 = no, q = save and quit")
    shown = None
    for n, (cv_id, url) in enumerate(todo, 1):
        if cv_id != shown:
            print("\n" + "=" * 70 + f"\n{cv_id}\n\n" + (CVS / f"{cv_id}.txt").read_text(encoding="utf-8"))
            shown = cv_id
        item = listings[url]
        print("-" * 70 + f"\n[{n}/{len(todo)}] {item['title']} | {item['company']}\n{item['description']}")
        answer = ""
        while answer not in ("0", "1", "q"):
            answer = input("1/0/q > ").strip().lower()
        if answer == "q":
            break
        labels[(cv_id, url)] = int(answer)
        save_labels(labels)
    print(f"\n{sum(p in labels for p in pairs)}/{len(pairs)} pairs judged.")


# --- score ---

def build_report(name: str) -> str:
    run_dir = RUNS / name
    if not (run_dir / "results.json").exists():
        sys.exit(f"Run '{name}' has no results yet. Use 'run' first.")
    results, meta = read_json(run_dir / "results.json"), read_json(run_dir / "meta.json")
    labels, expected = load_labels(), read_json(EXPECTED)
    missing = {(cv, url) for cv, ms in results.items() for m in METHODS
               for url in ms[m]["urls"]} - labels.keys()
    if missing:
        sys.exit(f"{len(missing)} results of run '{name}' are not judged yet. Use 'label' first.")

    extracted = {cv: read_json(run_dir / "extracted" / f"{cv}.json") for cv in results}
    skills = [skill_scores((extracted[cv]["profile"] or {}).get("skills_mentioned", []),
                           expected[cv]["skills"]) for cv in results]
    seniority = [(extracted[cv]["profile"] or {}).get("inferred_seniority")
                 == expected[cv]["seniority"] for cv in results]
    relevant = {cv: {url for (c, url), v in labels.items() if c == cv and v} for cv in results}
    p5 = {m: {cv: precision_at_k(results[cv][m]["urls"], relevant[cv]) for cv in results}
          for m in METHODS}
    diffs = [p5["vector"][cv] - p5["keyword"][cv] for cv in results]
    low, high = bootstrap_ci(diffs)

    def row(m):
        times = [r[m]["seconds"] for r in results.values() if r[m]["seconds"] is not None]
        empty = sum(not r[m]["urls"] for r in results.values())
        return f"| {m} | {mean(p5[m].values()):.2f} | {empty} | {mean(times):.1f} s |"

    lines = [
        f"# Benchmark: {name}", "",
        f"{meta['cvs']} fictional CVs, {meta['listings']} fixed listings. "
        f"{meta.get('listings_with_isco', 0)} listings have an ISCO group. LLM: `{meta['llm']}`. Embeddings: `{meta['embeddings']}`.", "",
        "## Extraction", "",
        "| Valid JSON | Skill precision | Skill recall | Correct seniority | Mean time |",
        "|---|---|---|---|---|",
        f"| {sum(e['error'] is None for e in extracted.values())}/{len(results)} "
        f"| {mean(s[0] for s in skills):.2f} | {mean(s[1] for s in skills):.2f} "
        f"| {sum(seniority)}/{len(results)} | {mean(e['seconds'] for e in extracted.values()):.1f} s |",
        "", "## Matching", "",
        f"| Method | Precision@{K} | CVs without results | Mean time |", "|---|---|---|---|",
        *(row(m) for m in METHODS), "",
        f"Vector minus keyword: {mean(diffs):+.2f} (95% bootstrap interval {low:+.2f} to {high:+.2f}). "
        f"Vector is better for {sum(d > 0 for d in diffs)} CVs, equal for {sum(d == 0 for d in diffs)}, "
        f"worse for {sum(d < 0 for d in diffs)}.", "",
        f"| CV | {' | '.join(METHODS)} |", "|---|---|---|",
        *(f"| {cv} | {p5['keyword'][cv]:.1f} | {p5['vector'][cv]:.1f} |" for cv in results), "",
        "One person judged the listings. Only returned listings were judged, so recall is unknown. "
        "Keyword time includes ESCO requests; vector time includes the embedding of the CV.", "",
    ]
    return "\n".join(lines)


def score(name: str) -> None:
    report = build_report(name)
    REPORTS.mkdir(parents=True, exist_ok=True)
    (REPORTS / f"{name}.md").write_text(report, encoding="utf-8")
    print(report)


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("run", "label", "score"))
    parser.add_argument("--name", default="baseline", help="name of the run (default: baseline)")
    args = parser.parse_args(argv)
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", args.name):
        parser.error("--name may only contain letters, digits, '.', '_' and '-'")
    if args.command == "run":
        asyncio.run(run(args.name))
    elif args.command == "label":
        label()
    else:
        score(args.name)


if __name__ == "__main__":
    main()
